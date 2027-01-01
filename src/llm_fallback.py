"""Multi-provider LLM client with automatic exhaustion & outage failover.

Supports:
  - Gemini        (GOOGLE_API_KEY, langchain-google-genai)
  - Groq          (GROQ_API_KEY, OpenAI-compatible)
  - NVIDIA NIM    (NVIDIA_API_KEY, OpenAI-compatible)
  - OpenRouter    (OPENROUTER_API_KEY, OpenAI-compatible)
  - Mistral       (MISTRAL_API_KEY, OpenAI-compatible)

When a provider hits rate limits (429 / ResourceExhausted), exhausted credits
(402), invalid/revoked credentials (401/403), timeouts, or 5xx outages, it is
placed on a short in-memory cooldown and the request transparently fails over
to the next configured provider in `LLM_PROVIDER_ORDER`.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

_COOLDOWN_LOCK = threading.Lock()
_COOLDOWN_UNTIL: dict[str, float] = {}
_LAST_ERROR: dict[str, str] = {}
_THREAD_STATE = threading.local()

_DEFAULT_ORDER = ("gemini", "groq", "nvidia", "openrouter", "mistral")


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    label: str
    env_key: str
    settings_key_attr: str
    settings_model_attr: str
    default_model: str
    base_url: str | None = None


PROVIDERS: dict[str, ProviderSpec] = {
    "gemini": ProviderSpec(
        name="gemini",
        label="Google Gemini",
        env_key="GOOGLE_API_KEY",
        settings_key_attr="google_api_key",
        settings_model_attr="llm_model",
        default_model="gemini-3.1-flash-lite",
        base_url=None,
    ),
    "groq": ProviderSpec(
        name="groq",
        label="Groq",
        env_key="GROQ_API_KEY",
        settings_key_attr="groq_api_key",
        settings_model_attr="groq_model",
        default_model="llama-3.3-70b-versatile",
        base_url="https://api.groq.com/openai/v1",
    ),
    "nvidia": ProviderSpec(
        name="nvidia",
        label="NVIDIA NIM",
        env_key="NVIDIA_API_KEY",
        settings_key_attr="nvidia_api_key",
        settings_model_attr="nvidia_model",
        default_model="meta/llama-3.3-70b-instruct",
        base_url="https://integrate.api.nvidia.com/v1",
    ),
    "openrouter": ProviderSpec(
        name="openrouter",
        label="OpenRouter",
        env_key="OPENROUTER_API_KEY",
        settings_key_attr="openrouter_api_key",
        settings_model_attr="openrouter_model",
        default_model="openrouter/auto",
        base_url="https://openrouter.ai/api/v1",
    ),
    "mistral": ProviderSpec(
        name="mistral",
        label="Mistral AI",
        env_key="MISTRAL_API_KEY",
        settings_key_attr="mistral_api_key",
        settings_model_attr="mistral_model",
        default_model="mistral-small-latest",
        base_url="https://api.mistral.ai/v1",
    ),
}


@dataclass
class ProviderBudget:
    deadline: float
    attempts: int
    models: list[str] = field(default_factory=list)
    permitted: set[str] | None = None


_budget: ContextVar[ProviderBudget | None] = ContextVar("provider_budget", default=None)


class ProviderBudgetMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        from src.config import get_settings
        settings = get_settings()
        token = _budget.set(ProviderBudget(time.monotonic() + settings.llm_request_seconds,
                                           settings.llm_max_attempts))
        try:
            await self.app(scope, receive, send)
        finally:
            _budget.reset(token)


def restrict_providers(names: list[str]) -> None:
    budget = _budget.get()
    if budget is None:
        raise RuntimeError("Private sources require a request-scoped provider policy.")
    budget.permitted = set(names)


def _timeout() -> float:
    budget = _budget.get()
    return min(45.0, max(0.01, budget.deadline - time.monotonic())) if budget else 45.0


class AllProvidersExhaustedError(RuntimeError):
    """Raised when every configured LLM provider fails or is exhausted."""


@dataclass
class LLMResponse:
    text: str
    content: str
    provider: str
    model: str


def reset_cooldowns() -> None:
    """Clear all provider cooldowns (primarily for tests)."""
    with _COOLDOWN_LOCK:
        _COOLDOWN_UNTIL.clear()
        _LAST_ERROR.clear()


def get_last_used_model(fallback: str = "unknown") -> str:
    budget = _budget.get()
    if budget is not None:
        return ", ".join(dict.fromkeys(budget.models)) or fallback
    return getattr(_THREAD_STATE, "last_model_tag", None) or fallback


def _resolve_api_key(spec: ProviderSpec, settings: Any) -> str:
    if spec.env_key in os.environ:
        return (os.environ.get(spec.env_key) or "").strip()
    return (getattr(settings, spec.settings_key_attr, "") or "").strip()


def _resolve_model(spec: ProviderSpec, settings: Any) -> str:
    return (getattr(settings, spec.settings_model_attr, "") or spec.default_model).strip()


def _resolve_order(settings: Any) -> list[str]:
    raw = getattr(settings, "llm_provider_order", "") or ",".join(_DEFAULT_ORDER)
    seen: list[str] = []
    for part in raw.split(","):
        name = part.strip().lower()
        if name in PROVIDERS and name not in seen:
            seen.append(name)
    budget = _budget.get()
    if budget is not None and budget.permitted is not None:
        return [name for name in seen if name in budget.permitted]
    return seen


def has_any_llm_key(settings: Any) -> bool:
    return any(bool(_resolve_api_key(PROVIDERS[p], settings)) for p in _resolve_order(settings))


def is_provider_list_empty() -> bool:
    budget = _budget.get()
    return budget is not None and budget.permitted is not None and len(budget.permitted) == 0


def get_provider_statuses(settings: Any) -> list[dict[str, Any]]:
    now = time.time()
    out: list[dict[str, Any]] = []
    with _COOLDOWN_LOCK:
        cooldowns = dict(_COOLDOWN_UNTIL)
        errors = dict(_LAST_ERROR)

    for name in _resolve_order(settings):
        spec = PROVIDERS[name]
        key = _resolve_api_key(spec, settings)
        model = _resolve_model(spec, settings)
        cd_rem = max(0, round(cooldowns.get(name, 0) - now))
        if not key:
            status = "unconfigured"
        elif cd_rem > 0:
            status = "cooldown"
        else:
            status = "ready"
        out.append({
            "provider": name,
            "label": spec.label,
            "model": model,
            "configured": bool(key),
            "status": status,
            "cooldown_remaining_seconds": cd_rem,
            "last_error": errors.get(name),
        })
    return out


def _cooldown_seconds_for(exc: Exception) -> int:
    status = getattr(exc, "status_code", None)
    msg = str(exc).lower()
    if status in (401, 402, 403) or any(
        k in msg for k in ("insufficient_quota", "credit", "billing", "payment", "invalid api key", "unauthorized", "permission")
    ):
        return 300
    if status == 429 or any(
        k in msg for k in ("429", "rate limit", "rate_limit", "resource_exhausted", "resourceexhausted", "quota", "too many requests")
    ):
        return 60
    return 30


def _extract_text(resp: Any) -> str:
    txt = getattr(resp, "text", None)
    if isinstance(txt, str) and txt.strip():
        return txt
    content = getattr(resp, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            p.get("text", "") if isinstance(p, dict) else getattr(p, "text", str(p))
            for p in content
        ]
        return "".join(parts)
    return str(content or "")


def _to_openai_messages(messages: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in messages:
        if isinstance(m, tuple) and len(m) >= 2:
            role_raw, text = str(m[0]).lower(), str(m[1])
            role = "user" if role_raw in ("human", "user") else ("assistant" if role_raw in ("ai", "assistant") else "system")
            out.append({"role": role, "content": text})
        elif isinstance(m, dict):
            role_raw = str(m.get("role", "user")).lower()
            role = "user" if role_raw in ("human", "user") else ("assistant" if role_raw in ("ai", "assistant") else "system")
            out.append({"role": role, "content": str(m.get("content", ""))})
        else:
            mtype = str(getattr(m, "type", "user")).lower()
            role = "user" if mtype in ("human", "user") else ("assistant" if mtype in ("ai", "assistant") else "system")
            out.append({"role": role, "content": str(getattr(m, "content", ""))})
    return out


class FallbackLLM:
    """Drop-in replacement for ChatGoogleGenerativeAI with automatic multi-provider failover."""

    def __init__(self, settings: Any, temperature: float = 0) -> None:
        self._settings = settings
        self._temperature = temperature
        self.last_provider: str | None = None
        self.last_model: str | None = None

    def _invoke_provider(self, spec: ProviderSpec, api_key: str, model: str, messages: Any) -> str:
        if spec.name == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            client = ChatGoogleGenerativeAI(
                model=model,
                google_api_key=api_key,
                timeout=_timeout(),
                max_retries=1,
                temperature=self._temperature,
            )
            resp = client.invoke(messages)
            return _extract_text(resp)

        from openai import OpenAI

        extra_headers = {}
        if spec.name == "openrouter":
            extra_headers["HTTP-Referer"] = "http://localhost:8000"
            extra_headers["X-Title"] = "Data Analyst Query Studio"

        client = OpenAI(
            api_key=api_key,
            base_url=spec.base_url,
            timeout=_timeout(),
            max_retries=0,
            default_headers=extra_headers or None,
        )
        completion = client.chat.completions.create(
            model=model,
            messages=_to_openai_messages(messages),
            temperature=self._temperature,
        )
        msg = completion.choices[0].message
        return (msg.content or "").strip()

    def invoke(self, messages: Any) -> LLMResponse:
        order = _resolve_order(self._settings)
        configured: list[tuple[ProviderSpec, str, str]] = []
        for name in order:
            spec = PROVIDERS[name]
            key = _resolve_api_key(spec, self._settings)
            if key:
                configured.append((spec, key, _resolve_model(spec, self._settings)))

        if not configured:
            raise AllProvidersExhaustedError(
                "No LLM API keys configured (checked Gemini, Groq, NVIDIA NIM, OpenRouter, Mistral)."
            )

        now = time.time()
        with _COOLDOWN_LOCK:
            ready = [c for c in configured if _COOLDOWN_UNTIL.get(c[0].name, 0) <= now]
        if not ready:
            raise AllProvidersExhaustedError("Configured providers are cooling down.")
        errors: list[str] = []
        budget = _budget.get()
        for spec, api_key, model in ready:
            if budget is not None:
                if budget.attempts <= 0 or time.monotonic() >= budget.deadline:
                    raise AllProvidersExhaustedError("Request provider budget exhausted.")
                budget.attempts -= 1
            try:
                text = self._invoke_provider(spec, api_key, model, messages)
                with _COOLDOWN_LOCK:
                    _COOLDOWN_UNTIL.pop(spec.name, None)
                    _LAST_ERROR.pop(spec.name, None)
                if budget is not None:
                    budget.models.append(f"{spec.name}:{model}")
                self.last_provider = spec.name
                self.last_model = model
                _THREAD_STATE.last_model_tag = f"{spec.name}:{model}"
                return LLMResponse(text=text, content=text, provider=spec.name, model=model)
            except Exception as exc:  # noqa: BLE001 - failover across heterogeneous SDK errors
                cd = _cooldown_seconds_for(exc)
                err_short = type(exc).__name__
                with _COOLDOWN_LOCK:
                    _COOLDOWN_UNTIL[spec.name] = time.time() + cd
                    _LAST_ERROR[spec.name] = err_short
                log.warning(
                    "LLM provider '%s' (%s) failed, failing over (cooldown %ds): %s",
                    spec.name,
                    model,
                    cd,
                    err_short,
                )
                errors.append(f"{spec.name}: {err_short}")

        raise AllProvidersExhaustedError(
            "All configured LLM providers failed or are exhausted -> " + " | ".join(errors)
        )


def build_fallback_llm(settings: Any, temperature: float = 0) -> FallbackLLM:
    return FallbackLLM(settings, temperature=temperature)
