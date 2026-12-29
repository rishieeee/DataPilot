"""Tests for multi-provider LLM fallback (Gemini -> Groq -> NVIDIA -> OpenRouter -> Mistral)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from tests.owner_client import workspace_client

from src.graph import _build_llm
from src.llm_fallback import (
    AllProvidersExhaustedError,
    FallbackLLM,
    get_provider_statuses,
    has_any_llm_key,
    reset_cooldowns,
)


@pytest.fixture(autouse=True)
def _clean_cooldowns():
    reset_cooldowns()
    yield
    reset_cooldowns()


def _settings(**overrides):
    defaults = {
        "llm_provider_order": "gemini,groq,nvidia,openrouter,mistral",
        "google_api_key": "g-key",
        "llm_model": "gemini-3.1-flash-lite",
        "groq_api_key": "gr-key",
        "groq_model": "llama-3.3-70b-versatile",
        "nvidia_api_key": "nv-key",
        "nvidia_model": "meta/llama-3.3-70b-instruct",
        "openrouter_api_key": "or-key",
        "openrouter_model": "openrouter/auto",
        "mistral_api_key": "mi-key",
        "mistral_model": "mistral-small-latest",
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_failover_from_gemini_to_groq_and_cooldown_skips_exhausted(monkeypatch):
    for k in ("GOOGLE_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(k, raising=False)

    calls: list[str] = []

    def fake_invoke(self, spec, api_key, model, messages):
        calls.append(spec.name)
        if spec.name == "gemini":
            raise RuntimeError("429 ResourceExhausted: quota exceeded")
        return f"ok from {spec.name}"

    monkeypatch.setattr(FallbackLLM, "_invoke_provider", fake_invoke)

    llm = _build_llm(_settings())
    r1 = llm.invoke([("system", "sys"), ("human", "hi")])
    assert r1.provider == "groq"
    assert r1.text == "ok from groq"
    assert calls == ["gemini", "groq"]

    # Second call should skip cooled-down Gemini and go straight to Groq
    calls.clear()
    r2 = llm.invoke([("human", "hi again")])
    assert r2.provider == "groq"
    assert calls == ["groq"]

    statuses = {s["provider"]: s for s in get_provider_statuses(_settings())}
    assert statuses["gemini"]["status"] == "cooldown"
    assert statuses["groq"]["status"] == "ready"


def test_multihop_failover_through_mistral(monkeypatch):
    for k in ("GOOGLE_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(k, raising=False)

    calls: list[str] = []

    def fake_invoke(self, spec, api_key, model, messages):
        calls.append(spec.name)
        if spec.name != "mistral":
            raise RuntimeError(f"{spec.name} 402 insufficient credits")
        return "SELECT 1 LIMIT 1"

    monkeypatch.setattr(FallbackLLM, "_invoke_provider", fake_invoke)

    llm = FallbackLLM(_settings())
    resp = llm.invoke([("human", "test")])
    assert resp.provider == "mistral"
    assert resp.model == "mistral-small-latest"
    assert calls == ["gemini", "groq", "nvidia", "openrouter", "mistral"]


def test_all_exhausted_triggers_offline_fallback_in_auto_mode(monkeypatch, isolated_datasets):
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-key")
    monkeypatch.setattr(
        FallbackLLM,
        "_invoke_provider",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("429 quota exhausted")),
    )

    client = workspace_client()
    csv_bytes = b"region,sales\nEast,400\nWest,900\n"
    up = client.post("/api/datasets/upload", files={"file": ("rev.csv", csv_bytes, "text/csv")})
    assert up.status_code == 200
    ds_id = up.json()["dataset"]["dataset_id"]
    from src.config import get_settings
    monkeypatch.setattr(get_settings(), "datapilot_source_providers", {ds_id: ["gemini"]})

    try:
        res = client.post(
            "/api/ask",
            json={
                "question": "Total sales by region",
                "ai_mode": "auto",
                "source_type": "dataset",
                "source_id": ds_id,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert "offline" in body["route_taken"]
        assert body["rows"][0]["region"] == "West"
    finally:
        client.delete(f"/api/datasets/{ds_id}")


def test_has_any_llm_key_works_without_gemini(monkeypatch):
    for k in ("GOOGLE_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(k, raising=False)

    s = _settings(google_api_key="", groq_api_key="", nvidia_api_key="nv-only", openrouter_api_key="", mistral_api_key="")
    assert has_any_llm_key(s) is True

    empty = _settings(google_api_key="", groq_api_key="", nvidia_api_key="", openrouter_api_key="", mistral_api_key="")
    assert has_any_llm_key(empty) is False
    with pytest.raises(AllProvidersExhaustedError):
        FallbackLLM(empty).invoke([("human", "hi")])


def test_provider_budget_and_order(monkeypatch):
    import time
    from src.llm_fallback import _budget, ProviderBudget, get_last_used_model
    calls = []
    def fake(self, spec, *args):
        calls.append(spec.name)
        return "ok"
    monkeypatch.setattr(FallbackLLM, "_invoke_provider", fake)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    budget = ProviderBudget(time.monotonic() + 10, 1, permitted={"groq"})
    token = _budget.set(budget)
    try:
        llm = FallbackLLM(_settings())
        llm.invoke([])
        assert get_last_used_model().startswith("groq:")
        with pytest.raises(AllProvidersExhaustedError):
            llm.invoke([])
        assert calls == ["groq"]
    finally:
        _budget.reset(token)
