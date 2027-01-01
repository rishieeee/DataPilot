"""Query planning, execution and summaries for schema-backed sources."""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from src.cache.session_store import SessionStore
from src.config import get_settings
from src.llm_fallback import (
    AllProvidersExhaustedError,
    get_last_used_model,
    has_any_llm_key,
    is_provider_list_empty,
)
from src.models import AuditEnvelope, GuardrailReport, build_audit_envelope
from src.offline_analyst import (
    answer_schema_metadata,
    explain_rows_offline,
    parse_question_to_sql,
    pick_table_for_question,
    sample_categorical_values,
)
from src.schema import SchemaContext

log = logging.getLogger(__name__)

_SAMPLE_CACHE_LOCK = threading.Lock()
_SAMPLE_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, list[str]]]] = {}
_SAMPLE_CACHE_TTL = 300.0


_FOLLOW_UP_RE = re.compile(
    r"^\s*(?:now\s+|also\s+|and\s+|then\s+|instead\s+|only\s+|just\s+|filter\s+|exclude\s+|except\s+|without\s+|limit\s+|top\s+\d+|sort\s+(?:that|it|them)|order\s+(?:that|it|them)|break\s+(?:that|it)\s+down|group\s+(?:that|it))",
    re.IGNORECASE,
)


def _is_follow_up_question(question: str) -> bool:
    return bool(_FOLLOW_UP_RE.match(question or ""))


def _merge_follow_up(previous_question: str, follow_up: str) -> str:
    prev = previous_question.strip().rstrip("?.!")
    fu = follow_up.strip()
    # Replace prior "top N" if follow-up specifies a new top N / limit N
    new_top = re.search(r"\b(?:top|limit)\s+(\d+)\b", fu, re.IGNORECASE)
    if new_top:
        prev = re.sub(r"\b(?:top|limit)\s+\d+\b", "", prev, flags=re.IGNORECASE).strip()
        return f"top {new_top.group(1)} {prev}".strip()
    fu_clean = re.sub(r"^\s*(?:now|also|and|then|instead|just)\s+", "", fu, flags=re.IGNORECASE)
    fu_clean = re.sub(r"\b(?:that|it|them)\b", "", fu_clean, flags=re.IGNORECASE).strip()
    return f"{prev} {fu_clean}".strip()


def _get_cached_samples(
    *,
    source_name: str,
    table,
    dialect: str,
    exec_fn,
    check_fn,
) -> dict[str, list[str]]:
    if dialect.lower() == "mongodb":
        return {}
    key = (source_name, table.name, dialect.lower())
    now = time.time()
    with _SAMPLE_CACHE_LOCK:
        cached = _SAMPLE_CACHE.get(key)
        if cached and (now - cached[0]) < _SAMPLE_CACHE_TTL:
            return cached[1]
    try:
        vals = sample_categorical_values(table, exec_fn, dialect=dialect, check_fn=check_fn)
    except Exception:  # noqa: BLE001
        vals = {}
    with _SAMPLE_CACHE_LOCK:
        if len(_SAMPLE_CACHE) > 64:
            _SAMPLE_CACHE.clear()
        _SAMPLE_CACHE[key] = (now, vals)
    return vals


class PipelineStage(BaseModel):
    id: str
    label: str
    status: Literal["passed", "hit", "miss", "blocked", "denied", "fallback", "skipped", "error"]
    detail: str | None = None


class WorkbenchAskResponse(BaseModel):
    question: str
    mode: str
    route_taken: str
    sql: str | None = None
    rows: list[dict[str, Any]] | None = None
    row_count: int | None = None
    explanation: str | None = None
    guardrails: GuardrailReport
    retries_used: int = 0
    audit: AuditEnvelope
    intent: dict[str, Any] | None = None
    notes: list[dict[str, Any]] = Field(default_factory=list)
    cache_key: str | None = None
    halt_reason: str | None = None
    error_stage: str | None = None
    error_detail: str | None = None
    stages: list[PipelineStage] = Field(default_factory=list)
    offline_confidence: float | None = None
    offline_warning: str | None = None
    ignored_tokens: list[str] = Field(default_factory=list)
    semantic_backend: str | None = None
    offline_receipt: dict[str, Any] | None = None


def ask_sql_source(
    *,
    question: str,
    schema: SchemaContext,
    dialect: str,
    route_label: str,
    source_name: str,
    ai_mode: str,
    check_fn,
    exec_fn,
    started_at: float,
    session_id: str | None,
    source_id: str | None = None,
    previous_question: str | None = None,
    previous_sql: str | None = None,
) -> WorkbenchAskResponse:
    """Shared Q&A runner for uploaded files, connected SQL DBs, and offline BigQuery."""
    settings = get_settings()

    # Pure schema metadata questions (column/table counts, listing columns/tables)
    # are answered directly from the introspected schema so neither Auto nor Offline
    # mode tries to query blocked system catalogs (information_schema, sqlite_master, etc.).
    meta = answer_schema_metadata(question, schema, dialect=dialect)
    if meta is not None:
        report = GuardrailReport(passed=True, checks_run=["metadata_only"])
        envelope = build_audit_envelope(
            {
                "route_taken": f"{route_label}_metadata",
                "explanation": meta["explanation"],
                "sql": None,
                "model_version": "schema-metadata",
            },
            started_at=started_at,
        )
        if session_id:
            try:
                store = SessionStore()
                try:
                    store.append_turn(session_id, question, route_taken=route_label)
                finally:
                    store.close()
            except Exception:
                log.warning("Failed to record analysis turn.")
        stages = [
            PipelineStage(id="schema", label="Schema", status="passed", detail=f"{len(schema.tables)} table(s)"),
            PipelineStage(id="sqlgen", label="Schema Metadata", status="passed", detail=source_name),
            PipelineStage(id="guard", label="AST Guardrails", status="passed", detail="1 check (metadata only)"),
            PipelineStage(id="execute", label=dialect.upper(), status="skipped", detail="Answered from schema metadata"),
            PipelineStage(id="explain", label="Summary", status="passed"),
        ]
        return WorkbenchAskResponse(
            question=question,
            mode="metadata",
            route_taken=f"{route_label} (metadata)",
            sql=None,
            rows=meta["rows"],
            row_count=len(meta["rows"]),
            explanation=meta["explanation"],
            guardrails=report,
            retries_used=0,
            audit=envelope,
            stages=stages,
            offline_confidence=meta.get("confidence"),
        )

    use_llm = ai_mode != "offline" and has_any_llm_key(settings)
    if ai_mode == "llm" and not use_llm:
        raise AllProvidersExhaustedError("No LLM provider configured.")
    used_offline = not use_llm
    fallback_note: str | None = None
    if ai_mode != "offline" and not use_llm:
        fallback_note = (
            "No LLM provider permitted for this source (DATAPILOT_SOURCE_PROVIDERS) — used offline mode."
            if is_provider_list_empty()
            else "No LLM API key configured — used offline mode."
        )

    sql = ""
    rows: list[dict[str, Any]] | None = None
    explanation: str | None = None
    retries_used = 0
    report = GuardrailReport(passed=False, violations=["Not evaluated"])

    if use_llm:
        try:
            from src.graph import _build_llm, _strip_sql_fences

            llm = _build_llm(settings)
            schema_txt = "\n".join(
                f"{t.name}: " + ", ".join(f"{c.name} ({c.type})" for c in t.columns)
                for t in schema.tables[:40]
            )
            if dialect == "mongodb":
                sys_prompt = (
                    "Translate this plain-English analytics question into a read-only MongoDB query JSON object.\n"
                    'Rules:\n- Output ONLY JSON of the form {"collection": "<name>", "pipeline": [...]}.\n'
                    f"- Never use $out or $merge. Always include {{'$limit': {settings.max_rows}}} or smaller.\n"
                    "- Use only collections and fields listed below.\n\n"
                    f"Collections:\n{schema_txt}"
                )
            else:
                limit_rule = (
                    f"Use TOP {settings.max_rows} (TSQL syntax)."
                    if dialect == "tsql"
                    else (
                        f"Use FETCH FIRST {settings.max_rows} ROWS ONLY."
                        if dialect == "oracle"
                        else f"Always include LIMIT <= {settings.max_rows}."
                    )
                )
                sys_prompt = (
                    f"Translate this plain-English analytics question into a single {dialect} SELECT statement.\n"
                    f"Rules:\n- Output ONLY SQL, no markdown fences.\n"
                    f"- Use only tables/columns below, using unqualified table names exactly as listed (do NOT prefix with a database or schema name).\n"
                    f"- Never query system catalogs such as information_schema, pg_catalog, sys, sqlite_master, or PRAGMA.\n"
                    f"- If the requested column or metric does NOT exist in the schema below, do NOT invent a column name and do NOT substitute an unrelated query like SELECT COUNT(*). Instead, reply ONLY with: UNAVAILABLE: <short reason listing the valid columns>.\n"
                    f"- {limit_rule}\n\n"
                    f"Schema:\n{schema_txt}"
                )
            feedback: str | None = None
            human_prompt = question
            if previous_question and previous_sql and _is_follow_up_question(question):
                human_prompt = (
                    f"Previous question: {previous_question}\n"
                    f"Previous query: {previous_sql}\n"
                    f"Follow-up question: {question}"
                )
            for attempt in range(settings.max_retries + 1):
                msgs = [("system", sys_prompt), ("human", human_prompt)]
                if feedback:
                    msgs.append(("human", f"Previous SQL rejected:\n{feedback}\nFix it."))
                sql = _strip_sql_fences(llm.invoke(msgs).text)
                if sql.strip().upper().startswith("UNAVAILABLE:"):
                    reason = sql.strip()[len("UNAVAILABLE:"):].strip()
                    available = "; ".join(
                        f"{t.name} ({', '.join(c.name for c in t.columns)})"
                        for t in schema.tables[:5]
                    )
                    explanation = reason or f"The requested field is not available in this schema. Available: {available}."
                    sql = None
                    rows = None
                    report = GuardrailReport(passed=True, checks_run=["schema_availability"])
                    break
                report = check_fn(sql)
                if not report.passed:
                    feedback = "\n".join(report.violations)
                    if attempt < settings.max_retries:
                        retries_used += 1
                        continue
                    if any("unknown column" in v.lower() for v in report.violations):
                        available = "; ".join(
                            f"{t.name}: {', '.join(c.name for c in t.columns)}"
                            for t in schema.tables[:5]
                        )
                        report = report.model_copy(
                            update={"violations": [*report.violations, f"Available columns -> {available}"]}
                        )
                    break
                try:
                    rows = exec_fn(sql)
                    break
                except Exception as exc:  # noqa: BLE001
                    feedback = "Database execution failed. Check the query against the schema."
                    report = report.model_copy(update={"passed": False, "violations": [feedback]})
                    if attempt < settings.max_retries:
                        retries_used += 1
                        continue
                    break
            if report.passed and rows is not None:
                try:
                    explanation = llm.invoke([
                        ("system", "Answer in 1-3 plain-English sentences using only the given rows."),
                        ("human", f"Question: {question}\nRows: {str(rows[:40])[:12000]}"),
                    ]).text.strip()
                except Exception:
                    explanation = f"Returned {len(rows)} rows. AI summary unavailable."
                    fallback_note = "Query completed. AI summary unavailable."
        except Exception as exc:  # noqa: BLE001
            if ai_mode == "llm":
                raise AllProvidersExhaustedError("LLM unavailable.") from exc
            used_offline = True
            fallback_note = f"Offline fallback used ({type(exc).__name__})"

    offline_confidence: float | None = None
    offline_warning: str | None = None
    ignored_tokens: list[str] = []
    semantic_backend: str | None = None
    offline_receipt: dict[str, Any] | None = None

    if used_offline:
        from src.offline_aliases import get_source_aliases

        sampled_vals: dict[str, list[str]] = {}
        if dialect.lower() != "mongodb" and schema.tables:
            target_tbl = pick_table_for_question(question, schema)
            sampled_vals = _get_cached_samples(
                source_name=source_name,
                table=target_tbl,
                dialect=dialect,
                exec_fn=exec_fn,
                check_fn=check_fn,
            )

        user_aliases = get_source_aliases(source_id) if source_id else {}
        effective_question = (
            _merge_follow_up(previous_question, question)
            if previous_question and _is_follow_up_question(question)
            else question
        )
        parsed = parse_question_to_sql(
            effective_question,
            schema,
            dialect=dialect,
            max_rows=settings.max_rows,
            sample_values=sampled_vals,
            aliases=user_aliases or None,
        )
        offline_confidence = parsed.get("confidence")
        offline_warning = parsed.get("warning")
        ignored_tokens = parsed.get("ignored_tokens") or []
        semantic_backend = parsed.get("semantic_backend")
        offline_receipt = parsed.get("receipt")
        kind = parsed.get("kind")
        if kind == "schema_info":
            sql = None
            rows = parsed.get("rows")
            explanation = parsed.get("explanation")
            report = GuardrailReport(passed=True, checks_run=["metadata_only"])
        elif kind == "clarification":
            sql = None
            rows = None
            explanation = parsed.get("explanation")
            report = GuardrailReport(passed=True, checks_run=["offline_ambiguity_check"])
        elif kind == "unsupported":
            sql = None
            rows = None
            explanation = parsed.get("explanation")
            if fallback_note and explanation:
                explanation = explanation.replace(
                    "Offline Only (No LLM) couldn't confidently map",
                    "Auto mode fell back to offline, which couldn't confidently map",
                )
            report = GuardrailReport(passed=True, checks_run=["offline_intent_check"])
        else:
            sql = parsed["sql"]
            report = check_fn(sql)
            if report.passed:
                try:
                    rows = exec_fn(sql)
                    explanation = explain_rows_offline(question, rows, sql, note=parsed.get("note"))
                except Exception as exc:  # noqa: BLE001
                    report = report.model_copy(update={"passed": False, "violations": [str(exc)]})

    envelope = build_audit_envelope(
        {
            "route_taken": f"{route_label}_{'offline' if used_offline else 'llm'}",
            "explanation": explanation,
            "sql": sql,
            "model_version": "offline-rule-engine" if used_offline else get_last_used_model(settings.llm_model),
        },
        started_at=started_at,
    )
    if session_id:
        try:
            store = SessionStore()
            try:
                store.append_turn(session_id, question, route_taken=route_label)
            finally:
                store.close()
        except Exception:
            log.warning("Failed to record analysis turn.")

    stages = [
        PipelineStage(id="schema", label="Schema", status="passed", detail=f"{len(schema.tables)} table(s)"),
        PipelineStage(
            id="sqlgen",
            label="Offline NL->SQL" if used_offline else f"LLM ({dialect})",
            status="fallback" if fallback_note else "passed",
            detail=fallback_note or source_name,
        ),
        PipelineStage(
            id="guard",
            label="AST Guardrails",
            status="passed" if report.passed else "blocked",
            detail=f"{len(report.checks_run)} checks" if report.passed else "; ".join(report.violations),
        ),
        PipelineStage(
            id="execute",
            label=dialect.upper(),
            status="passed" if rows is not None else "skipped",
            detail=f"{len(rows)} rows" if rows is not None else None,
        ),
        PipelineStage(id="explain", label="Summary", status="passed" if explanation else "skipped"),
    ]
    return WorkbenchAskResponse(
        question=question,
        mode="offline" if used_offline else route_label,
        route_taken=f"{route_label} ({'offline' if used_offline else 'llm'})",
        sql=sql,
        rows=rows,
        row_count=len(rows) if rows is not None else None,
        explanation=explanation,
        guardrails=report,
        retries_used=retries_used,
        audit=envelope,
        halt_reason="; ".join(report.violations) if not report.passed else None,
        error_stage="guard" if not report.passed else None,
        error_detail="; ".join(report.violations) if not report.passed else None,
        stages=stages,
        offline_confidence=offline_confidence,
        offline_warning=offline_warning,
        ignored_tokens=ignored_tokens,
        semantic_backend=semantic_backend,
        offline_receipt=offline_receipt,
    )
