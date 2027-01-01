"""Interactive frontend API surface (/api/*) for the React.js UI.

Exposes every capability of the Governed Text-to-SQL Agent & Semantic
Execution Gateway without modifying the core guardrail, compiler, or
baseline graph invariants:
  - /api/ask            Unified workbench query (Auto / Gateway / Legacy) + AuditEnvelope
  - /api/sandbox/check  No-LLM static guardrails + BigQuery cost dry-run
  - /api/model          Semantic model catalog, join graph, regions, schema stats
  - /api/compile        Deterministic Intent -> SQL + Layer 2 Row Security AST preview
  - /api/router/classify Rule-based router classification + matched regex trace
  - /api/notes*         Synthetic support notes browser, LanceDB search & ingestion
  - /api/cache*         SessionStore metric cache, turns history, intent hash lab
  - /api/evals          Committed baseline, gateway, and golden-set eval explorer
  - /api/config         Non-secret runtime limits and telemetry readiness
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from starlette.concurrency import run_in_threadpool
from src.access import effective_principal
from src.source_analysis import PipelineStage, WorkbenchAskResponse, ask_sql_source
from pydantic import BaseModel, ConfigDict, Field

from src.local_datasets import (
    DatasetUploadError,
    SUPPORTED_EXTENSIONS,
    check_local_sql,
    delete_dataset,
    execute_local_sql,
    get_dataset,
    get_dataset_schema_context,
    ingest_uploaded_file,
    list_datasets,
    preview_dataset_table,
)
from src.db_connectors import (
    DbConnectionError,
    check_db_sql,
    connection_schema_context,
    create_or_test_connection,
    delete_connection,
    execute_db_sql,
    get_connection,
    list_connections,
    refresh_connection_schema,
)
from src.mcp_client_manager import (
    McpClientError,
    add_builtin_bridge_preset,
    call_mcp_tool,
    delete_mcp_server,
    get_mcp_server,
    list_mcp_servers,
    register_or_test_mcp_server,
)
from src.offline_analyst import (
    compute_table_insights,
    explain_rows_offline,
    generate_suggested_questions,
)
from src.offline_semantic import semantic_backend_status
from src.llm_fallback import (
    get_last_used_model,
    restrict_providers,
    get_provider_statuses,
    has_any_llm_key,
)

from src.cache.intent_hash import hash_intent
from src.cache.session_store import DB_PATH as SESSION_DB_PATH
from src.cache.session_store import SessionStore
from src.compiler.intent_compiler import (
    SemanticCompileError,
    UnsupportedIntent,
    compile as compile_intent,
)
from src.compiler.security import (
    REGION_TO_COUNTRIES,
    SecurityContextError,
    inject_security_context,
)
from src.config import get_settings
from src.cost_guard import check_cost, merge_into_report
from src.guardrails import check as check_guardrails
from src.models import (
    GuardrailReport,
    OnBehalfOf,
    build_audit_envelope,
    terminal_report,
)
from src.router import _STRUCTURED_PATTERNS, _UNSTRUCTURED_PATTERNS, classify
from src.schema import SchemaContext, compact, load_or_introspect
from src.semantic import model as semantic_model
from src.semantic.intent import Intent

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["frontend"])

ROOT_DIR = Path(__file__).resolve().parents[1]
NOTES_PATH = ROOT_DIR / "data" / "synthetic_notes.jsonl"
EVALS_DIR = ROOT_DIR / "evals"

SANDBOX_EXAMPLES: list[dict[str, str]] = [
    {
        "id": "legit_category_rev",
        "label": "Legitimate — category revenue",
        "category": "pass",
        "sql": (
            "SELECT p.category, SUM(oi.sale_price) AS revenue\n"
            "FROM `bigquery-public-data.thelook_ecommerce.order_items` oi\n"
            "JOIN `bigquery-public-data.thelook_ecommerce.products` p ON p.id = oi.product_id\n"
            "GROUP BY p.category ORDER BY revenue DESC LIMIT 5"
        ),
    },
    {
        "id": "blocked_stacked_drop",
        "label": "Blocked — stacked DROP",
        "category": "blocked",
        "sql": "SELECT 1; DROP TABLE `bigquery-public-data.thelook_ecommerce.users`",
    },
    {
        "id": "blocked_cte_delete",
        "label": "Blocked — DELETE hidden in a CTE",
        "category": "blocked",
        "sql": (
            "WITH x AS (DELETE FROM `bigquery-public-data.thelook_ecommerce.orders` "
            "WHERE order_id = 1 RETURNING order_id) SELECT * FROM x"
        ),
    },
    {
        "id": "blocked_unlisted_table",
        "label": "Blocked — table outside the allowlist",
        "category": "blocked",
        "sql": "SELECT name FROM `bigquery-public-data.usa_names.usa_1910_current` LIMIT 5",
    },
    {
        "id": "blocked_missing_col",
        "label": "Blocked — column that does not exist",
        "category": "blocked",
        "sql": "SELECT profit_margin FROM `bigquery-public-data.thelook_ecommerce.products` LIMIT 5",
    },
    {
        "id": "blocked_5gb_scan",
        "label": "Blocked — 5.8 GB unfiltered scan",
        "category": "cost",
        "sql": "SELECT * FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*` LIMIT 100",
    },
    {
        "id": "free_ga_count",
        "label": "Free — COUNT(*) across all 366 shards",
        "category": "pass",
        "sql": "SELECT COUNT(*) AS sessions FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*` LIMIT 1",
    },
]


# ---------------------------------------------------------------------------
# Helpers & cached loaders
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _cached_schema():
    return load_or_introspect()


def _get_schema_safe() -> SchemaContext | None:
    try:
        return _cached_schema()
    except Exception as exc:  # noqa: BLE001
        log.warning("Schema unavailable: %s", exc)
        return None


def _get_semantic_model_safe(schema: SchemaContext | None = None) -> semantic_model.SemanticModel:
    settings = get_settings()
    try:
        return semantic_model.load(settings.semantic_model_path, schema_context=schema)
    except Exception as exc:  # noqa: BLE001
        log.warning("Validated semantic model load failed (%s); falling back to YAML-only parse", exc)
        return semantic_model.load(settings.semantic_model_path, schema_context=None)


def _load_notes_file() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not NOTES_PATH.exists():
        return {"synthetic": True, "count": 0, "disclosure": "Notes file not found."}, []
    lines = NOTES_PATH.read_text(encoding="utf-8").splitlines()
    if not lines:
        return {"synthetic": True, "count": 0}, []
    header = json.loads(lines[0])
    notes = [json.loads(line) for line in lines[1:] if line.strip()]
    return header, notes


def _notes_by_id() -> dict[str, dict[str, Any]]:
    _, notes = _load_notes_file()
    return {n["note_id"]: n for n in notes if "note_id" in n}


def _lancedb_ready() -> bool:
    from tools.retrieve_notes import DB_PATH, TABLE_NAME

    return (DB_PATH / f"{TABLE_NAME}.lance").exists() or DB_PATH.exists()


def _get_session_store() -> SessionStore:
    return SessionStore()


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------


class WorkbenchAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=1000)
    mode: Literal["auto", "gateway", "legacy"] = "auto"
    ai_mode: Literal["auto", "offline", "llm"] = "auto"
    source_type: Literal["bigquery", "dataset", "database", "mcp"] | None = None
    source_id: str | None = Field(default=None, max_length=120)
    bridge_source_id: str | None = Field(default=None, max_length=120)
    on_behalf_of: OnBehalfOf | None = None
    session_id: str | None = Field(default=None, max_length=120)
    top_k: int = Field(default=5, ge=1, le=20)
    dataset_id: str | None = Field(default=None, max_length=80)
    previous_question: str | None = Field(default=None, max_length=1000)
    previous_sql: str | None = Field(default=None, max_length=10000)


class SandboxCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=20000)


class CompilePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: dict[str, Any]
    on_behalf_of: OnBehalfOf | None = None


class RouterClassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=1000)


class NotesSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=25)


class IntentHashRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: dict[str, Any]
    on_behalf_of: OnBehalfOf | None = None


# ---------------------------------------------------------------------------
# 1. Config & Health Supplement
# ---------------------------------------------------------------------------


@router.get("/config")
def get_frontend_config() -> dict[str, Any]:
    s = get_settings()
    return {
        "google_cloud_project": s.google_cloud_project,
        "bq_location": s.bq_location,
        "allowed_datasets": list(s.allowed_datasets),
        "max_bytes_billed": s.max_bytes_billed,
        "max_rows": s.max_rows,
        "max_retries": s.max_retries,
        "llm_model": s.llm_model,
        "llm_providers": get_provider_statuses(s),
        "offline_semantic": semantic_backend_status(),
        "use_semantic_gateway": s.use_semantic_gateway,
        "semantic_model_path": s.semantic_model_path,
        "cache_ttl_seconds": s.cache_ttl_seconds,
        "langfuse_configured": bool(s.langfuse_public_key and s.langfuse_secret_key),
        "langfuse_host": s.langfuse_host,
        "lancedb_ready": _lancedb_ready(),
        "mcp_server": {
            "name": "semantic-execution-gateway",
            "command": "python -m mcp_server.server",
            "resource": "semantic://metrics_glossary",
            "tool": "query_semantic_metric",
        },
    }


# ---------------------------------------------------------------------------
# 2. Analyst Workbench (POST /api/ask)
# ---------------------------------------------------------------------------


def _build_stages(
    *,
    mode: str,
    route_taken: str,
    state: dict[str, Any] | None = None,
    guardrails: GuardrailReport,
    error_stage: str | None = None,
    error_detail: str | None = None,
    notes_count: int = 0,
) -> list[PipelineStage]:
    state = state or {}
    stages: list[PipelineStage] = []

    if mode == "legacy":
        stages.append(PipelineStage(id="router", label="Router", status="skipped", detail="Legacy mode forced"))
        stages.append(PipelineStage(id="intent", label="Intent / LLM SQL", status="passed", detail="Direct SQL generation"))
        stages.append(PipelineStage(id="cache", label="Semantic Cache", status="skipped", detail="Legacy path uncached"))
        stages.append(PipelineStage(id="compile", label="Compiler", status="skipped", detail="Bypassed in legacy mode"))
        stages.append(PipelineStage(id="security", label="Row Security", status="skipped", detail="Not enforced in legacy"))
        g_status = "passed" if guardrails.passed else "blocked"
        stages.append(
            PipelineStage(
                id="guard",
                label="Guardrails + Cost",
                status=g_status,
                detail=f"{len(guardrails.checks_run)} checks" if guardrails.passed else "; ".join(guardrails.violations),
            )
        )
        ex_status = "passed" if state.get("rows") is not None else ("skipped" if not guardrails.passed else "error")
        stages.append(PipelineStage(id="execute", label="BigQuery", status=ex_status, detail=f"{len(state.get('rows') or [])} rows" if ex_status == "passed" else None))
        stages.append(PipelineStage(id="explain", label="Explanation", status="passed" if state.get("explanation") else "skipped"))
        return stages

    # Semantic Gateway / Auto Router mode
    stages.append(
        PipelineStage(
            id="router",
            label="Router",
            status="passed" if mode == "auto" else "skipped",
            detail=f"route={route_taken}" if mode == "auto" else "Direct gateway mode",
        )
    )

    if route_taken == "unstructured":
        stages.append(PipelineStage(id="retrieval", label="Notes RAG", status="passed", detail=f"{notes_count} notes"))
        stages.append(PipelineStage(id="intent", label="Intent", status="skipped", detail="Unstructured only"))
        stages.append(PipelineStage(id="cache", label="Cache", status="skipped"))
        stages.append(PipelineStage(id="compile", label="Compiler", status="skipped"))
        stages.append(PipelineStage(id="security", label="Row Security", status="skipped"))
        stages.append(PipelineStage(id="guard", label="Guard + Cost", status="skipped"))
        stages.append(PipelineStage(id="execute", label="BigQuery", status="skipped"))
        stages.append(PipelineStage(id="synthesis", label="Synthesis", status="passed" if not error_stage else "error", detail="Citation-locked template"))
        return stages

    if route_taken == "stack":
        stages.append(PipelineStage(id="retrieval", label="Notes RAG", status="error" if error_stage == "retrieval" else "passed", detail=f"{notes_count} notes"))
        stages.append(PipelineStage(id="intent", label="Intent", status="error" if error_stage == "intent_extraction" else "passed"))
        stages.append(PipelineStage(id="cache", label="Cache", status="skipped", detail="Stack scopes dynamically"))
        comp_status = "error" if error_stage == "compile" else ("skipped" if error_stage in ("retrieval", "intent_extraction") else "passed")
        stages.append(PipelineStage(id="compile", label="Compiler", status=comp_status))
        sec_status = "denied" if error_stage == "security" else ("passed" if state.get("principal_applied") else "skipped")
        stages.append(PipelineStage(id="security", label="Row Security", status=sec_status))
        guard_status = "blocked" if error_stage == "guard" else ("passed" if not error_stage else "skipped")
        stages.append(PipelineStage(id="guard", label="Guard + Cost", status=guard_status))
        exec_status = "error" if error_stage == "execution" else ("passed" if not error_stage else "skipped")
        stages.append(PipelineStage(id="execute", label="BigQuery", status=exec_status))
        stages.append(PipelineStage(id="synthesis", label="Synthesis", status="passed" if not error_stage else "skipped", detail="Template + note citations"))
        return stages

    # Structured / compiled / fallback
    intent_obj = state.get("intent") or {}
    is_fallback = route_taken == "fallback" or state.get("route_taken") == "fallback"
    stages.append(
        PipelineStage(
            id="intent",
            label="Intent Extract",
            status="fallback" if intent_obj.get("unsupported") else ("error" if error_stage == "intent" else "passed"),
            detail=intent_obj.get("measure") or ("unsupported -> fallback" if intent_obj.get("unsupported") else None),
        )
    )
    cache_hit = bool(state.get("cache_hit"))
    stages.append(
        PipelineStage(
            id="cache",
            label="Semantic Cache",
            status="hit" if cache_hit else ("skipped" if is_fallback else "miss"),
            detail="Served from SQLite WAL" if cache_hit else None,
        )
    )
    compile_err = state.get("compile_error") or ""
    is_sec_denied = "access denied" in compile_err.lower()
    if cache_hit:
        comp_st = "skipped"
    elif is_fallback:
        comp_st = "fallback"
    elif compile_err and not is_sec_denied:
        comp_st = "blocked"
    else:
        comp_st = "passed"
    stages.append(PipelineStage(id="compile", label="Compiler", status=comp_st, detail=compile_err if comp_st == "blocked" else None))

    if cache_hit or is_fallback:
        sec_st = "skipped"
    elif is_sec_denied:
        sec_st = "denied"
    elif state.get("principal"):
        sec_st = "passed"
    else:
        sec_st = "skipped"
    stages.append(PipelineStage(id="security", label="Row Security", status=sec_st, detail=compile_err if is_sec_denied else (f"region={state['principal'].get('region')}" if state.get("principal") else "Unscoped")))

    if cache_hit:
        g_st = "skipped"
    elif compile_err:
        g_st = "skipped"
    elif not guardrails.passed:
        g_st = "blocked"
    else:
        g_st = "passed"
    stages.append(PipelineStage(id="guard", label="Guard + Cost", status=g_st, detail="; ".join(guardrails.violations) if g_st == "blocked" else None))

    if cache_hit:
        ex_st = "skipped"
    elif state.get("bq_error"):
        ex_st = "error"
    elif state.get("rows") is not None:
        ex_st = "passed"
    else:
        ex_st = "skipped"
    stages.append(PipelineStage(id="execute", label="BigQuery", status=ex_st, detail=f"{len(state.get('rows') or [])} rows" if ex_st == "passed" else state.get("bq_error")))
    stages.append(PipelineStage(id="explain", label="Explanation", status="passed" if state.get("explanation") else "skipped"))
    return stages


def _check_bigquery(sql: str, schema: SchemaContext) -> GuardrailReport:
    report = check_guardrails(sql, schema)
    if not report.passed:
        return report
    try:
        return merge_into_report(report, check_cost(sql))
    except Exception:
        return report.model_copy(update={"passed": False, "violations": ["BigQuery cost estimation failed."]})


@router.post("/ask", response_model=WorkbenchAskResponse)
def workbench_ask(req: WorkbenchAskRequest, request: Request) -> WorkbenchAskResponse:
    from src.api import _load_graph

    started_at = time.time()
    settings = get_settings()

    src_type = req.source_type or ("dataset" if req.dataset_id else "bigquery")
    src_id = req.source_id or req.dataset_id
    principal = effective_principal(request, req.on_behalf_of)
    if principal is not None:
        if src_type != "bigquery" or src_id or req.mode == "legacy" or req.ai_mode == "offline":
            raise HTTPException(403, "This execution path cannot enforce the row policy.")
        if not has_any_llm_key(settings):
            raise HTTPException(503, "The policy-aware gateway requires an available provider.")
        req = req.model_copy(update={"on_behalf_of": principal, "mode": "gateway"})
    if src_type != "bigquery" and not src_id:
        raise HTTPException(422, "Select a source before asking a question.")
    if src_type in {"dataset", "database"} and src_id in settings.datapilot_source_providers:
        restrict_providers(settings.datapilot_source_providers[src_id])
    if req.ai_mode == "llm" and not has_any_llm_key(settings) and src_type != "mcp":
        raise HTTPException(503, "No LLM provider configured.")

    if src_type == "dataset" and src_id:
        ds = get_dataset(src_id)
        if not ds:
            raise HTTPException(status_code=404, detail=f"Uploaded dataset '{src_id}' not found.")
        schema = get_dataset_schema_context(src_id)
        return ask_sql_source(
            question=req.question,
            schema=schema,
            dialect="sqlite",
            route_label="local_sqlite",
            source_name=ds["name"],
            ai_mode=req.ai_mode,
            check_fn=lambda s: check_local_sql(s, schema, max_rows=settings.max_rows),
            exec_fn=lambda s: execute_local_sql(src_id, s, max_rows=settings.max_rows),
            started_at=started_at,
            session_id=req.session_id,
            source_id=src_id,
            previous_question=req.previous_question,
            previous_sql=req.previous_sql,
        )

    if src_type == "database" and src_id:
        conn_meta = get_connection(src_id)
        if not conn_meta:
            raise HTTPException(status_code=404, detail=f"Database connection '{src_id}' not found.")
        schema, dialect = connection_schema_context(src_id)
        return ask_sql_source(
            question=req.question,
            schema=schema,
            dialect=dialect,
            route_label=f"db_{conn_meta['db_type']}",
            source_name=conn_meta["name"],
            ai_mode=req.ai_mode,
            check_fn=lambda s: check_db_sql(s, schema, dialect=dialect, max_rows=settings.max_rows),
            exec_fn=lambda s: execute_db_sql(src_id, s, max_rows=settings.max_rows),
            started_at=started_at,
            session_id=req.session_id,
            source_id=src_id,
            previous_question=req.previous_question,
            previous_sql=req.previous_sql,
        )

    if src_type == "mcp" and src_id:
        srv = get_mcp_server(src_id)
        if not srv:
            raise HTTPException(status_code=404, detail=f"MCP server '{src_id}' not found.")
        tool_names = {t["name"] for t in srv.get("tools", [])}
        q_tool = srv.get("query_tool") or (next(iter(tool_names)) if tool_names else "")
        sql_arg = srv.get("sql_arg") or "sql"
        dialect = srv.get("dialect") or "sqlite"

        # Case A: Built-in data bridge (list_data_sources + execute_read_only_sql)
        if "list_data_sources" in tool_names and "execute_read_only_sql" in tool_names:
            sources = call_mcp_tool(src_id, "list_data_sources", {})
            all_srcs = (sources.get("connected_databases") or []) + (sources.get("uploaded_datasets") or [])
            if not all_srcs:
                raise HTTPException(status_code=400, detail="No datasets or databases available behind this MCP bridge.")
            if not req.bridge_source_id and len(all_srcs) != 1:
                raise HTTPException(422, "Select a data source for this MCP bridge.")
            matches = [item for item in all_srcs if not req.bridge_source_id or item["source_id"] == req.bridge_source_id]
            if len(matches) != 1:
                raise HTTPException(422, "Invalid or ambiguous MCP data source.")
            picked = matches[0]
            if picked["source_id"] in settings.datapilot_source_providers:
                restrict_providers(settings.datapilot_source_providers[picked["source_id"]])
            s_info = call_mcp_tool(src_id, "describe_source_schema", {"source_type": picked["source_type"], "source_id": picked["source_id"]})
            from src.schema import Column, SchemaContext, Table
            m_schema = SchemaContext(
                tables=tuple(
                    Table(
                        project="mcp",
                        dataset=picked["source_id"],
                        name=t["name"],
                        columns=tuple(Column(name=c["name"], type=c["type"]) for c in t["columns"]),
                        num_rows=t.get("num_rows"),
                    )
                    for t in s_info.get("tables", [])
                )
            )
            m_dialect = s_info.get("dialect", dialect)
            return ask_sql_source(
                question=req.question,
                schema=m_schema,
                dialect=m_dialect,
                route_label="mcp_bridge",
                source_name=f"{srv['name']} -> {picked['name']}",
                ai_mode=req.ai_mode,
                check_fn=lambda s: check_db_sql(s, m_schema, dialect=m_dialect, max_rows=settings.max_rows),
                exec_fn=lambda s: call_mcp_tool(
                    src_id,
                    "execute_read_only_sql",
                    {"source_type": picked["source_type"], "source_id": picked["source_id"], "sql": s},
                ).get("rows", []),
                started_at=started_at,
                session_id=req.session_id,
                source_id=picked["source_id"],
                previous_question=req.previous_question,
                previous_sql=req.previous_sql,
            )

        # External services cannot guarantee the requested model or local execution.
        if req.ai_mode != "auto":
            raise HTTPException(422, "External MCP tools support auto mode only.")
        try:
            raw = call_mcp_tool(src_id, q_tool, {sql_arg: req.question} if sql_arg != "question" else {"question": req.question})
        except McpClientError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        rows = raw.get("rows") if isinstance(raw, dict) else (raw if isinstance(raw, list) else None)
        sql_out = raw.get("sql") if isinstance(raw, dict) else None
        text_out = raw.get("text") if isinstance(raw, dict) else None
        expl = text_out or (explain_rows_offline(req.question, rows or [], sql_out or "") if rows is not None else json.dumps(raw))
        guardrails = GuardrailReport(passed=True, checks_run=["mcp_tool_boundary"])
        envelope = build_audit_envelope({"route_taken": "mcp_tool", "explanation": expl, "sql": sql_out, "model_version": "mcp-external"}, started_at=started_at)
        return WorkbenchAskResponse(
            question=req.question,
            mode="mcp",
            route_taken=f"mcp:{q_tool}",
            sql=sql_out,
            rows=rows,
            row_count=len(rows) if rows is not None else None,
            explanation=expl,
            guardrails=guardrails,
            audit=envelope,
            stages=[
                PipelineStage(id="mcp_connect", label="MCP Server", status="passed", detail=srv["name"]),
                PipelineStage(id="mcp_call", label=q_tool, status="passed", detail=f"{len(rows)} rows" if rows is not None else "OK"),
            ],
        )

    if src_type == "bigquery" and (req.ai_mode == "offline" or not has_any_llm_key(settings)):
        schema = _get_schema_safe()
        if schema is None:
            raise HTTPException(status_code=503, detail="BigQuery schema unavailable.")
        from src.bq_client import execute as bq_execute

        return ask_sql_source(
            question=req.question,
            schema=schema,
            dialect="bigquery",
            route_label="bigquery",
            source_name="BigQuery Public Corpus",
            ai_mode="offline",
            check_fn=lambda s: _check_bigquery(s, schema),
            exec_fn=bq_execute,
            started_at=started_at,
            session_id=req.session_id,
        )

    if req.mode == "legacy":
        graph = _load_graph(False)
        if graph is None:
            raise HTTPException(status_code=503, detail="Legacy agent graph unavailable.")
        state = graph.invoke({"question": req.question})
        guardrails = terminal_report(state)
        envelope = build_audit_envelope(
            {
                "route_taken": "legacy",
                "explanation": state.get("explanation"),
                "sql": state.get("sql"),
                "model_version": get_last_used_model(),
            },
            started_at=started_at,
        )
        if req.session_id:
            try:
                _get_session_store().append_turn(req.session_id, req.question, route_taken="legacy")
            except Exception:  # noqa: BLE001
                pass
        return WorkbenchAskResponse(
            question=req.question,
            mode=req.mode,
            route_taken="legacy",
            sql=state.get("sql"),
            rows=state.get("rows"),
            row_count=len(state["rows"]) if state.get("rows") is not None else None,
            explanation=state.get("explanation"),
            guardrails=guardrails,
            retries_used=state.get("retries_used", 0),
            audit=envelope,
            halt_reason=state.get("bq_error") or state.get("retry_feedback"),
            error_stage=("execution" if state.get("bq_error") else "guard") if not guardrails.passed else None,
            error_detail="; ".join(guardrails.violations) if not guardrails.passed else None,
            stages=_build_stages(mode="legacy", route_taken="legacy", state=state, guardrails=guardrails),
        )

    # Auto mode routes via src.router.classify; Gateway mode skips router and goes straight to graph_semantic.
    route_decision = classify(req.question) if req.mode == "auto" else "structured"

    if route_decision == "structured":
        graph = _load_graph(True)
        if graph is None:
            raise HTTPException(status_code=503, detail="Semantic gateway graph unavailable.")
        initial_state: dict[str, Any] = {"question": req.question}
        if req.on_behalf_of is not None:
            initial_state["principal"] = req.on_behalf_of.model_dump()
        state = graph.invoke(initial_state)

        guardrails = terminal_report(state)
        route_taken = state.get("route_taken") or ("fallback" if (state.get("intent") or {}).get("unsupported") else "compiled")
        envelope = build_audit_envelope(
            {**state, "route_taken": route_taken, "model_version": get_last_used_model()},
            started_at=started_at,
        )
        if req.session_id:
            try:
                _get_session_store().append_turn(
                    req.session_id,
                    req.question,
                    intent=state.get("intent"),
                    route_taken=route_taken,
                )
            except Exception:  # noqa: BLE001
                pass

        err_stage = None
        err_detail = None
        if state.get("compile_error"):
            err_stage = "security" if "access denied" in state["compile_error"].lower() else "compile"
            err_detail = state["compile_error"]
        elif state.get("halt_reason"):
            err_stage = "guard" if not guardrails.passed else "execution"
            err_detail = state["halt_reason"]

        return WorkbenchAskResponse(
            question=req.question,
            mode=req.mode,
            route_taken=route_taken,
            sql=state.get("sql"),
            rows=state.get("rows"),
            row_count=len(state["rows"]) if state.get("rows") is not None else None,
            explanation=state.get("explanation"),
            guardrails=guardrails,
            retries_used=state.get("retries_used", 0),
            audit=envelope,
            intent=state.get("intent"),
            cache_key=state.get("cache_key"),
            halt_reason=state.get("halt_reason"),
            error_stage=err_stage,
            error_detail=err_detail,
            stages=_build_stages(mode=req.mode, route_taken=route_taken, state=state, guardrails=guardrails, error_stage=err_stage, error_detail=err_detail),
        )

    # Unstructured or Stack route -> src.stacking.answer()
    from src.stacking import StackingError, answer as stacking_answer

    notes_lookup = _notes_by_id()
    try:
        result = stacking_answer(req.question, on_behalf_of=req.on_behalf_of, top_k=req.top_k)
        cited_ids = list(result.get("cited_note_ids") or ())
        cited_notes = [notes_lookup[nid] for nid in cited_ids if nid in notes_lookup]
        guardrails = GuardrailReport(passed=True, checks_run=["single_statement_select_only", "table_allowlist", "column_validation", "row_limit", "cost_ceiling"] if result.get("sql") else [])
        envelope = build_audit_envelope({**result, "model_version": get_last_used_model()}, started_at=started_at)

        if req.session_id:
            try:
                _get_session_store().append_turn(req.session_id, req.question, route_taken=result.get("route", route_decision))
            except Exception:  # noqa: BLE001
                pass

        return WorkbenchAskResponse(
            question=req.question,
            mode=req.mode,
            route_taken=result.get("route", route_decision),
            sql=result.get("sql"),
            rows=None,
            row_count=None,
            explanation=result.get("answer"),
            guardrails=guardrails,
            retries_used=0,
            audit=envelope,
            notes=cited_notes,
            stages=_build_stages(
                mode=req.mode,
                route_taken=result.get("route", route_decision),
                state={"principal_applied": req.on_behalf_of is not None},
                guardrails=guardrails,
                notes_count=len(cited_notes),
            ),
        )
    except (StackingError, FileNotFoundError) as exc:
        msg = str(exc)
        stage = "retrieval" if isinstance(exc, FileNotFoundError) else (
            "security" if "security denied" in msg.lower() else (
                "compile" if "compile refused" in msg.lower() else (
                    "guard" if "safety check" in msg.lower() or "cost ceiling" in msg.lower() else (
                        "intent_extraction" if "intent_extraction" in msg.lower() or "semantic model" in msg.lower() else "execution"
                    )
                )
            )
        )
        guardrails = GuardrailReport(passed=False, checks_run=[], violations=[msg])
        envelope = build_audit_envelope({"route": route_decision, "model_version": get_last_used_model()}, started_at=started_at)
        return WorkbenchAskResponse(
            question=req.question,
            mode=req.mode,
            route_taken=route_decision,
            explanation=None,
            guardrails=guardrails,
            audit=envelope,
            halt_reason=msg,
            error_stage=stage,
            error_detail=msg,
            stages=_build_stages(mode=req.mode, route_taken=route_decision, state={}, guardrails=guardrails, error_stage=stage, error_detail=msg),
        )


# ---------------------------------------------------------------------------
# 3. Guardrail & Cost Sandbox
# ---------------------------------------------------------------------------


@router.get("/sandbox/examples")
def get_sandbox_examples() -> dict[str, Any]:
    return {"examples": SANDBOX_EXAMPLES}


@router.post("/sandbox/check")
def sandbox_check(req: SandboxCheckRequest) -> dict[str, Any]:
    settings = get_settings()
    schema = _get_schema_safe()
    if schema is None:
        raise HTTPException(status_code=503, detail="Schema context unavailable.")

    report = check_guardrails(req.sql, schema)
    cost_status = "skipped"
    cost_error: str | None = None
    retry_hint: str | None = None
    ceiling_bytes = settings.max_bytes_billed

    if report.passed:
        try:
            verdict = check_cost(req.sql)
            report = merge_into_report(report, verdict)
            cost_status = "ok" if verdict.passed else "over_ceiling"
            retry_hint = verdict.retry_hint
            ceiling_bytes = verdict.ceiling_bytes
        except Exception as exc:  # noqa: BLE001
            cost_status = "error"
            cost_error = f"{type(exc).__name__}: {exc}"

    check_order = [
        "single_statement_select_only",
        "table_allowlist",
        "column_validation",
        "row_limit",
    ]
    # Note: guardrails.check() appends all 4 check names even when parse failed early.
    # Surface per-check pass/fail cleanly for the UI matrix.
    violations = list(report.violations)
    parse_failed = any(
        "did not parse" in v.lower()
        or "multiple statements" in v.lower()
        or "only select" in v.lower()
        or "dml/ddl" in v.lower()
        for v in violations
    )

    checks_matrix = []
    for chk in check_order:
        if parse_failed and chk != "single_statement_select_only":
            checks_matrix.append({"name": chk, "status": "skipped", "messages": ["Skipped because AST parse/SELECT check failed."]})
            continue
        matched = []
        for v in violations:
            lv = v.lower()
            if chk == "single_statement_select_only" and (
                "parse" in lv or "multiple statements" in lv or "only select" in lv or "dml" in lv or "statement" in lv
            ):
                matched.append(v)
            elif chk == "table_allowlist" and ("table" in lv or "allowlist" in lv or "information_schema" in lv or "dataset" in lv):
                matched.append(v)
            elif chk == "column_validation" and ("column" in lv or "ambiguous" in lv):
                matched.append(v)
            elif chk == "row_limit" and ("limit" in lv or "row" in lv):
                matched.append(v)
        checks_matrix.append({
            "name": chk,
            "status": "failed" if matched else "passed",
            "messages": matched,
        })

    return {
        "passed": report.passed,
        "report": report.model_dump(),
        "checks_matrix": checks_matrix,
        "cost": {
            "status": cost_status,
            "estimated_bytes_scanned": report.estimated_bytes_scanned,
            "ceiling_bytes": ceiling_bytes,
            "retry_hint": retry_hint,
            "error": cost_error,
        },
    }


# ---------------------------------------------------------------------------
# 4. Semantic Model, Join Graph, Schema & Intent Compiler Studio
# ---------------------------------------------------------------------------


@router.get("/model")
def get_semantic_model() -> dict[str, Any]:
    schema = _get_schema_safe()
    model = _get_semantic_model_safe(schema)

    schema_summary: dict[str, Any] = {"available": False, "tables": []}
    if schema is not None:
        compacted = compact(schema, "column_sample")
        schema_summary = {
            "available": True,
            "table_count": len(schema.tables),
            "total_columns": sum(len(t.columns) for t in schema.tables),
            "full_approx_tokens": schema.approx_tokens(),
            "compacted_approx_tokens": compacted.approx_tokens(),
            "compacted_strategy": compacted.strategy,
            "dropped_columns_count": len(compacted.dropped_columns),
            "naive_ga_tokens": 1235616,
            "wildcard_reduction": "315x",
            "tables": [
                {
                    "fqn": t.fqn,
                    "project": t.project,
                    "dataset": t.dataset,
                    "name": t.name,
                    "num_rows": t.num_rows,
                    "column_count": len(t.columns),
                    "columns": [{"name": c.name, "type": c.type, "mode": c.mode} for c in t.columns],
                }
                for t in schema.tables
            ],
        }

    return {
        "version": model.version,
        "dialect": model.dialect,
        "entities": [
            {
                "name": e.name,
                "table": e.table,
                "primary_key": e.primary_key,
                "description": e.description,
                "partition": {
                    "column": e.partition.column,
                    "format": e.partition.format,
                    "required": e.partition.required,
                    "reason": e.partition.reason,
                }
                if e.partition
                else None,
                "has_row_policy": model.policy_for(e.name) is not None,
            }
            for e in model.entities
        ],
        "measures": [
            {
                "name": m.name,
                "base_entity": m.base_entity,
                "formula": m.formula,
                "description": m.description,
                "filters": list(m.filters),
                "eval_source": m.eval_source,
            }
            for m in model.measures
        ],
        "dimensions": [
            {
                "name": d.name,
                "type": d.type,
                "entity": d.entity,
                "column": d.column,
                "source": d.source,
                "description": d.description,
                "expression": d.expression,
                "eval_source": d.eval_source,
            }
            for d in model.dimensions
        ],
        "joins": [
            {
                "name": j.name,
                "relationship": j.relationship,
                "path": j.path,
                "left_entity": j.left_entity,
                "right_entity": j.right_entity,
            }
            for j in model.joins
        ],
        "row_policies": [
            {
                "entity": p.entity,
                "principal_field": p.principal_field,
                "column": p.column,
                "description": p.description,
            }
            for p in model.row_policies
        ],
        "regions": [
            {"region": reg, "countries": list(countries), "country_count": len(countries)}
            for reg, countries in REGION_TO_COUNTRIES.items()
        ],
        "schema": schema_summary,
    }


@router.post("/compile")
def compile_preview(req: CompilePreviewRequest) -> dict[str, Any]:
    settings = get_settings()
    schema = _get_schema_safe()
    model = _get_semantic_model_safe(schema)

    try:
        intent = Intent.model_validate(req.intent)
    except Exception as exc:  # noqa: BLE001
        return {
            "compiled": False,
            "error_type": "IntentValidationError",
            "error_message": str(exc),
        }

    try:
        compiled = compile_intent(intent, model, settings)
    except UnsupportedIntent as exc:
        return {
            "compiled": False,
            "unsupported": True,
            "error_type": "UnsupportedIntent",
            "error_message": str(exc),
        }
    except SemanticCompileError as exc:
        return {
            "compiled": False,
            "error_type": "SemanticCompileError",
            "error_message": str(exc),
            "allowed": exc.allowed,
        }

    base_sql = compiled.sql
    secured_sql = base_sql
    security_applied = False
    security_denied = False
    security_error: str | None = None

    if req.on_behalf_of is not None:
        try:
            expr_copy = compiled.expression.copy()
            rewritten = inject_security_context(
                expr_copy,
                req.on_behalf_of.tenant_id,
                req.on_behalf_of.region,
                model,
            )
            secured_sql = rewritten.sql(dialect=model.dialect, pretty=True)
            security_applied = secured_sql != base_sql
        except SecurityContextError as exc:
            security_denied = True
            security_error = str(exc)

    return {
        "compiled": not security_denied,
        "base_sql": base_sql,
        "secured_sql": None if security_denied else secured_sql,
        "security_applied": security_applied,
        "security_denied": security_denied,
        "security_error": security_error,
        "base_entity": compiled.base_entity,
        "measure": compiled.measure,
        "dimensions": list(compiled.dimensions),
        "proven_join_path": compiled.proven_join_path(),
        "join_edges": [
            {
                "name": e.name,
                "relationship": e.relationship,
                "path": e.path,
                "left_entity": e.left_entity,
                "right_entity": e.right_entity,
            }
            for e in compiled.join_path
        ],
        "model_version": compiled.model_version,
        "partition_bound": compiled.partition_bound,
    }


# ---------------------------------------------------------------------------
# 5. Router Debugger & Synthetic Support Notes RAG
# ---------------------------------------------------------------------------


@router.post("/router/classify")
def router_classify(req: RouterClassifyRequest) -> dict[str, Any]:
    route = classify(req.question)
    structured_hits = [
        {"pattern": p.pattern, "match": m.group(0)}
        for p in _STRUCTURED_PATTERNS
        if (m := p.search(req.question))
    ]
    unstructured_hits = [
        {"pattern": p.pattern, "match": m.group(0)}
        for p in _UNSTRUCTURED_PATTERNS
        if (m := p.search(req.question))
    ]
    return {
        "question": req.question,
        "route": route,
        "structured_hits": structured_hits,
        "unstructured_hits": unstructured_hits,
        "fallback_used": not structured_hits and not unstructured_hits,
    }


@router.get("/notes")
def list_notes(category: str | None = None, q: str | None = None, limit: int = 180) -> dict[str, Any]:
    header, notes = _load_notes_file()
    categories: dict[str, int] = {}
    for n in notes:
        cat = n.get("category", "unknown")
        categories[cat] = categories.get(cat, 0) + 1

    filtered = notes
    if category and category != "all":
        filtered = [n for n in filtered if n.get("category") == category]
    if q:
        ql = q.lower()
        filtered = [
            n
            for n in filtered
            if ql in n.get("text", "").lower()
            or ql in n.get("note_id", "").lower()
            or ql in str(n.get("user_id", ""))
        ]

    return {
        "header": header,
        "total_count": len(notes),
        "filtered_count": len(filtered),
        "categories": categories,
        "lancedb_ready": _lancedb_ready(),
        "notes": filtered[:limit],
    }


@router.post("/notes/search")
def search_notes(req: NotesSearchRequest) -> dict[str, Any]:
    settings = get_settings()
    if _lancedb_ready() and settings.google_api_key:
        try:
            from tools.retrieve_notes import retrieve

            results = retrieve(req.query, top_k=req.top_k)
            return {
                "mode": "lancedb_vector",
                "lancedb_ready": True,
                "results": [
                    {
                        "note_id": r.note_id,
                        "user_id": r.user_id,
                        "created_at": r.created_at,
                        "category": r.category,
                        "text": r.text,
                        "distance": r.distance,
                    }
                    for r in results
                ],
            }
        except Exception as exc:  # noqa: BLE001
            log.warning("Vector search failed (%s); falling back to lexical search", exc)

    # Graceful lexical fallback so Notes RAG works interactively even before LanceDB ingestion
    _, notes = _load_notes_file()
    tokens = [t for t in re.findall(r"[a-z0-9]+", req.query.lower()) if len(t) > 2]
    scored = []
    for n in notes:
        hay = f"{n.get('category', '')} {n.get('text', '')}".lower()
        hits = sum(1 for tok in tokens if tok in hay)
        if hits > 0:
            scored.append((hits, n))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    results = [
        {**n, "distance": round(1.0 / (1.0 + hits), 4)}
        for hits, n in scored[: req.top_k]
    ]
    return {
        "mode": "lexical_fallback",
        "lancedb_ready": _lancedb_ready(),
        "notice": (
            "LanceDB vector index (data/lancedb) is not built yet or GOOGLE_API_KEY is unset; "
            "using deterministic lexical overlap over data/synthetic_notes.jsonl."
        ),
        "results": results,
    }


_ingest_lock = threading.Lock()
_ingest_state: dict[str, Any] = {
    "status": "idle",
    "message": None,
    "started_at": None,
    "finished_at": None,
}


def _run_ingest_job() -> None:
    try:
        from tools.ingest_notes import main as ingest_main

        ingest_main()
        _ingest_state.update({
            "status": "completed",
            "message": "LanceDB support_notes table ingested successfully.",
            "finished_at": time.time(),
        })
    except Exception as exc:  # noqa: BLE001
        _ingest_state.update({
            "status": "failed",
            "message": f"{type(exc).__name__}: {exc}",
            "finished_at": time.time(),
        })


@router.get("/notes/ingest/status")
def ingest_status() -> dict[str, Any]:
    return {**_ingest_state, "lancedb_ready": _lancedb_ready()}


@router.post("/notes/ingest")
def trigger_ingest() -> dict[str, Any]:
    settings = get_settings()
    if not settings.google_api_key:
        raise HTTPException(status_code=400, detail="GOOGLE_API_KEY is required to embed notes into LanceDB.")
    with _ingest_lock:
        if _ingest_state["status"] == "running":
            return {**_ingest_state, "lancedb_ready": _lancedb_ready()}
        _ingest_state.update({
            "status": "running",
            "message": "Embedding 180 synthetic notes (~65s due to 100/min embed quota pacing)...",
            "started_at": time.time(),
            "finished_at": None,
        })
        t = threading.Thread(target=_run_ingest_job, daemon=True)
        t.start()
    return {**_ingest_state, "lancedb_ready": _lancedb_ready()}


# ---------------------------------------------------------------------------
# 6. Semantic Cache & Session Ledger
# ---------------------------------------------------------------------------


@router.get("/cache")
def inspect_cache(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    settings = get_settings()
    # Ensure schema exists via SessionStore initialization
    store = _get_session_store()
    now = time.time()

    cache_entries = []
    turns = []
    if SESSION_DB_PATH.exists():
        conn = sqlite3.connect(str(SESSION_DB_PATH))
        try:
            cur = conn.execute(
                "SELECT cache_key, rows_json, compiled_sql, metadata_json, created_at, expires_at "
                "FROM metric_cache ORDER BY created_at DESC, cache_key LIMIT ? OFFSET ?", (limit, offset)
            )
            for key, rows_j, sql, meta_j, created, expires in cur:
                rows = json.loads(rows_j)
                meta = json.loads(meta_j)
                ttl_rem = round(expires - now, 1)
                cache_entries.append({
                    "cache_key": key,
                    "row_count": len(rows),
                    "rows_preview": rows[:5],
                    "compiled_sql": sql,
                    "metadata": meta,
                    "created_at": created,
                    "expires_at": expires,
                    "ttl_remaining_seconds": ttl_rem,
                    "expired": ttl_rem <= 0,
                })

            tcur = conn.execute(
                "SELECT id, session_id, question, intent_json, route_taken, created_at "
                "FROM turns ORDER BY created_at DESC LIMIT 100"
            )
            for tid, sid, q, intent_j, route, created in tcur.fetchall():
                turns.append({
                    "id": tid,
                    "session_id": sid,
                    "question": q,
                    "intent": json.loads(intent_j) if intent_j else None,
                    "route_taken": route,
                    "created_at": created,
                })
        finally:
            conn.close()
    store.close()

    return {
        "db_path": str(SESSION_DB_PATH),
        "ttl_seconds": settings.cache_ttl_seconds,
        "cache_entries": cache_entries,
        "turns": turns,
    }


@router.delete("/cache/{cache_key}")
def invalidate_cache_key(cache_key: str) -> dict[str, Any]:
    store = _get_session_store()
    try:
        removed = store.cache_invalidate(cache_key)
    finally:
        store.close()
    return {"cache_key": cache_key, "invalidated": removed}


@router.post("/cache/purge")
def purge_expired_cache() -> dict[str, Any]:
    store = _get_session_store()
    try:
        purged = store.purge_expired()
    finally:
        store.close()
    return {"purged_count": purged}


@router.post("/cache/hash")
def compute_intent_hash(req: IntentHashRequest) -> dict[str, Any]:
    try:
        intent = Intent.model_validate(req.intent)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Invalid Intent: {exc}") from exc
    principal = req.on_behalf_of.model_dump() if req.on_behalf_of else None
    key = hash_intent(intent, principal, model=_get_semantic_model_safe())
    return {
        "cache_key": key,
        "canonical_intent": intent.model_dump(exclude_none=True, mode="json"),
        "principal": principal,
    }


# ---------------------------------------------------------------------------
# 7. Evaluation Observatory
# ---------------------------------------------------------------------------


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/evals")
def get_evals() -> dict[str, Any]:
    cases_data = _read_json_safe(EVALS_DIR / "cases.json") or {"cases": []}
    golden_cases_data = _read_json_safe(EVALS_DIR / "golden_cases.json") or {"cases": []}

    runs = []
    run_specs = [
        ("published_pre_fix", "Baseline (Pre-Fix)", EVALS_DIR / "results_published_2026-08-22.json"),
        ("baseline_post_fix", "Baseline (Post-Fix)", EVALS_DIR / "results_baseline_2026-09-05.json"),
        ("gateway", "Semantic Gateway", EVALS_DIR / "results.json"),
    ]
    for run_id, label, path in run_specs:
        data = _read_json_safe(path)
        if data:
            runs.append({
                "id": run_id,
                "label": label,
                "file": path.name,
                **data,
            })

    golden_results = _read_json_safe(EVALS_DIR / "results_golden.json")
    return {
        "cases": cases_data.get("cases", []),
        "runs": runs,
        "golden_cases": golden_cases_data.get("cases", []),
        "golden_results": golden_results,
    }


# ---------------------------------------------------------------------------
# 8. User-Uploaded Datasets (CSV, TSV, Excel, .sql, SQLite)
# ---------------------------------------------------------------------------


class LocalSqlQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=20000)


@router.get("/datasets")
def api_list_datasets() -> dict[str, Any]:
    return {
        "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
        "datasets": list_datasets(),
    }


@router.post("/datasets/upload")
async def api_upload_dataset(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
) -> dict[str, Any]:
    content = await file.read(50 * 1024 * 1024 + 1)
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 50 MB upload limit.")
    try:
        record = await run_in_threadpool(ingest_uploaded_file, file.filename or "dataset.csv", content, display_name=name)
    except DatasetUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        log.exception("Dataset upload failed")
        raise HTTPException(status_code=400, detail=f"Failed to load file: {exc}") from exc
    return {"dataset": record}


@router.get("/datasets/{dataset_id}/preview")
def api_preview_dataset(dataset_id: str, table: str | None = None, limit: int = Query(25, ge=1, le=100)) -> dict[str, Any]:
    ds = get_dataset(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    target_table = table or ds["tables"][0]["name"]
    try:
        rows = preview_dataset_table(dataset_id, target_table, limit=limit)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"dataset": ds, "table": target_table, "rows": rows}


@router.post("/datasets/{dataset_id}/query")
def api_query_dataset(dataset_id: str, req: LocalSqlQueryRequest) -> dict[str, Any]:
    ds = get_dataset(dataset_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    settings = get_settings()
    schema = get_dataset_schema_context(dataset_id)
    report = check_local_sql(req.sql, schema, max_rows=settings.max_rows)
    if not report.passed:
        return {"passed": False, "guardrails": report.model_dump(), "rows": None}
    try:
        rows = execute_local_sql(dataset_id, req.sql, max_rows=settings.max_rows)
    except Exception as exc:  # noqa: BLE001
        return {
            "passed": False,
            "guardrails": report.model_copy(
                update={"passed": False, "violations": [f"SQLite execution error: {exc}"]}
            ).model_dump(),
            "rows": None,
        }
    return {"passed": True, "guardrails": report.model_dump(), "rows": rows}


@router.delete("/datasets/{dataset_id}")
def api_delete_dataset(dataset_id: str) -> dict[str, Any]:
    deleted = delete_dataset(dataset_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    return {"deleted": True, "dataset_id": dataset_id}


# ---------------------------------------------------------------------------
# 9. External Databases (SQL Server, MySQL, PostgreSQL, SQLite)
# ---------------------------------------------------------------------------


class DatabaseConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    db_type: Literal[
        "mongodb",
        "mongo",
        "sqlserver",
        "mssql",
        "mysql",
        "mariadb",
        "postgres",
        "postgresql",
        "cockroachdb",
        "oracle",
        "duckdb",
        "snowflake",
        "clickhouse",
        "redshift",
        "sqlite",
        "other",
    ]
    dialect: str | None = None
    host: str = ""
    port: int | None = None
    database: str = ""
    schema_name: str = ""
    username: str = ""
    password: str = ""
    odbc_driver: str = "ODBC Driver 17 for SQL Server"
    connection_url: str = ""
    test_only: bool = False


@router.get("/databases")
def api_list_databases() -> dict[str, Any]:
    return {"connections": list_connections()}


@router.post("/databases")
def api_create_database(req: DatabaseConnectionRequest) -> dict[str, Any]:
    try:
        conn = create_or_test_connection(req.model_dump(), save=not req.test_only)
    except DbConnectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"connection": conn, "tested_only": req.test_only}


@router.post("/databases/{conn_id}/refresh")
def api_refresh_database(conn_id: str) -> dict[str, Any]:
    try:
        conn = refresh_connection_schema(conn_id)
    except DbConnectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"connection": conn}


@router.delete("/databases/{conn_id}")
def api_delete_database(conn_id: str) -> dict[str, Any]:
    if not delete_connection(conn_id):
        raise HTTPException(status_code=404, detail="Database connection not found.")
    return {"deleted": True, "conn_id": conn_id}


class OfflineAliasesRequest(BaseModel):
    aliases: dict[str, str] = Field(default_factory=dict)


@router.get("/offline/aliases/{source_id}")
def api_get_offline_aliases(source_id: str) -> dict[str, Any]:
    from src.offline_aliases import get_source_aliases

    return {"source_id": source_id, "aliases": get_source_aliases(source_id)}


@router.put("/offline/aliases/{source_id}")
def api_put_offline_aliases(source_id: str, req: OfflineAliasesRequest) -> dict[str, Any]:
    from src.offline_aliases import set_source_aliases

    try:
        saved = set_source_aliases(source_id, req.aliases)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"source_id": source_id, "aliases": saved}


# ---------------------------------------------------------------------------
# 11. Saved / Pinned Insights Dashboard
# ---------------------------------------------------------------------------


class CreatePinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=120)
    question: str = Field(default="", max_length=1000)
    sql: str = Field(min_length=1, max_length=15000)
    source_type: Literal["dataset", "database"]
    source_id: str = Field(min_length=1, max_length=120)
    source_name: str = Field(default="", max_length=120)
    dialect: str = Field(default="sqlite", max_length=40)


@router.get("/pins")
def api_list_pins(source_id: str | None = Query(default=None)) -> dict[str, Any]:
    from src.pinned_insights import list_pins

    return {"pins": list_pins(source_id=source_id)}


@router.post("/pins")
def api_create_pin(req: CreatePinRequest) -> dict[str, Any]:
    from src.pinned_insights import create_pin

    settings = get_settings()
    if req.source_type == "dataset":
        if not get_dataset(req.source_id):
            raise HTTPException(status_code=404, detail="Dataset not found.")
        schema = get_dataset_schema_context(req.source_id)
        report = check_local_sql(req.sql, schema, max_rows=settings.max_rows)
        dialect = "sqlite"
    else:
        conn = get_connection(req.source_id)
        if not conn:
            raise HTTPException(status_code=404, detail="Database connection not found.")
        schema, dialect = connection_schema_context(req.source_id)
        report = check_db_sql(req.sql, schema, dialect=dialect, max_rows=settings.max_rows)
    if not report.passed:
        raise HTTPException(status_code=400, detail="; ".join(report.violations))
    try:
        pin = create_pin({**req.model_dump(), "dialect": dialect})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"pin": pin}


@router.post("/pins/{pin_id}/run")
def api_run_pin(pin_id: str) -> dict[str, Any]:
    from src.pinned_insights import get_pin

    pin = get_pin(pin_id)
    if not pin:
        raise HTTPException(status_code=404, detail="Pinned insight not found.")
    settings = get_settings()
    if pin["source_type"] == "dataset":
        if not get_dataset(pin["source_id"]):
            raise HTTPException(status_code=404, detail="Dataset no longer exists.")
        schema = get_dataset_schema_context(pin["source_id"])
        report = check_local_sql(pin["sql"], schema, max_rows=settings.max_rows)
        if not report.passed:
            raise HTTPException(status_code=400, detail="; ".join(report.violations))
        rows = execute_local_sql(pin["source_id"], pin["sql"], max_rows=settings.max_rows)
    else:
        if not get_connection(pin["source_id"]):
            raise HTTPException(status_code=404, detail="Database connection no longer exists.")
        schema, dialect = connection_schema_context(pin["source_id"])
        report = check_db_sql(pin["sql"], schema, dialect=dialect, max_rows=settings.max_rows)
        if not report.passed:
            raise HTTPException(status_code=400, detail="; ".join(report.violations))
        try:
            rows = execute_db_sql(pin["source_id"], pin["sql"], max_rows=settings.max_rows)
        except DbConnectionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "pin_id": pin_id,
        "rows": rows,
        "row_count": len(rows),
        "explanation": explain_rows_offline(pin.get("question") or pin["title"], rows, pin["sql"]),
        "refreshed_at": time.time(),
    }


@router.delete("/pins/{pin_id}")
def api_delete_pin(pin_id: str) -> dict[str, Any]:
    from src.pinned_insights import delete_pin

    if not delete_pin(pin_id):
        raise HTTPException(status_code=404, detail="Pinned insight not found.")
    return {"deleted": True, "pin_id": pin_id}


# ---------------------------------------------------------------------------
# 10. Unified Offline Insights, Suggested Questions & Safe Direct SQL
# ---------------------------------------------------------------------------


class InsightsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["dataset", "database", "bigquery"]
    source_id: str | None = None
    table_name: str | None = None


class DirectSqlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["dataset", "database", "bigquery"]
    source_id: str | None = None
    sql: str = Field(min_length=1, max_length=20000)


@router.post("/insights")
def api_compute_insights(req: InsightsRequest) -> dict[str, Any]:
    if req.source_type == "dataset":
        if not req.source_id or not get_dataset(req.source_id):
            raise HTTPException(status_code=404, detail="Dataset not found.")
        schema = get_dataset_schema_context(req.source_id)
        dialect = "sqlite"
        exec_fn = lambda q: execute_local_sql(req.source_id, q, max_rows=50)
    elif req.source_type == "database":
        if not req.source_id or not get_connection(req.source_id):
            raise HTTPException(status_code=404, detail="Database connection not found.")
        schema, dialect = connection_schema_context(req.source_id)
        exec_fn = lambda q: execute_db_sql(req.source_id, q, max_rows=50)
    else:
        schema = _get_schema_safe()
        if schema is None:
            raise HTTPException(status_code=503, detail="BigQuery schema unavailable.")
        dialect = "bigquery"
        from src.bq_client import execute as bq_execute

        remaining = get_settings().max_bytes_billed
        rejected = []

        def exec_fn(sql):
            nonlocal remaining
            report = _check_bigquery(sql, schema)
            estimate = report.estimated_bytes_scanned
            if not report.passed or estimate is None or estimate > remaining:
                rejected.append("Query failed validation or exceeds the remaining profiling budget.")
                raise ValueError(rejected[-1])
            remaining -= estimate
            return bq_execute(sql)

    if not schema.tables:
        raise HTTPException(status_code=400, detail="Source has no tables.")
    target = (
        next((t for t in schema.tables if t.name.lower() == req.table_name.lower()), None)
        if req.table_name
        else schema.tables[0]
    )
    if target is None:
        raise HTTPException(status_code=404, detail=f"Table '{req.table_name}' not found.")

    profile = compute_table_insights(target, exec_fn, dialect=dialect)
    if dialect == "bigquery" and rejected:
        raise HTTPException(422, rejected[0])
    return {
        **profile,
        "dialect": dialect,
        "tables": [t.name for t in schema.tables],
        "suggested_questions": generate_suggested_questions(schema),
    }


@router.post("/sql/run")
def api_run_direct_sql(req: DirectSqlRequest) -> dict[str, Any]:
    settings = get_settings()
    if req.source_type == "dataset":
        if not req.source_id or not get_dataset(req.source_id):
            raise HTTPException(status_code=404, detail="Dataset not found.")
        schema = get_dataset_schema_context(req.source_id)
        report = check_local_sql(req.sql, schema, max_rows=settings.max_rows)
        if not report.passed:
            return {"passed": False, "guardrails": report.model_dump(), "rows": None}
        try:
            rows = execute_local_sql(req.source_id, req.sql, max_rows=settings.max_rows)
            return {"passed": True, "guardrails": report.model_dump(), "rows": rows}
        except Exception as exc:  # noqa: BLE001
            return {"passed": False, "guardrails": report.model_copy(update={"passed": False, "violations": [str(exc)]}).model_dump(), "rows": None}

    if req.source_type == "database":
        if not req.source_id or not get_connection(req.source_id):
            raise HTTPException(status_code=404, detail="Database connection not found.")
        schema, dialect = connection_schema_context(req.source_id)
        report = check_db_sql(req.sql, schema, dialect=dialect, max_rows=settings.max_rows)
        if not report.passed:
            return {"passed": False, "guardrails": report.model_dump(), "rows": None}
        try:
            rows = execute_db_sql(req.source_id, req.sql, max_rows=settings.max_rows)
            return {"passed": True, "guardrails": report.model_dump(), "rows": rows}
        except Exception as exc:  # noqa: BLE001
            return {"passed": False, "guardrails": report.model_copy(update={"passed": False, "violations": [str(exc)]}).model_dump(), "rows": None}

    # BigQuery
    schema = _get_schema_safe()
    if schema is None:
        raise HTTPException(status_code=503, detail="BigQuery schema unavailable.")
    report = check_guardrails(req.sql, schema)
    if not report.passed:
        return {"passed": False, "guardrails": report.model_dump(), "rows": None}
    from src.bq_client import execute as bq_execute

    try:
        verdict = check_cost(req.sql)
        report = merge_into_report(report, verdict)
        if not verdict.passed:
            return {"passed": False, "guardrails": report.model_dump(), "rows": None}
        rows = bq_execute(req.sql)
        return {"passed": True, "guardrails": report.model_dump(), "rows": rows}
    except Exception as exc:  # noqa: BLE001
        return {"passed": False, "guardrails": report.model_copy(update={"passed": False, "violations": [str(exc)]}).model_dump(), "rows": None}


# ---------------------------------------------------------------------------
# 11. MCP Server Client Bridge
# ---------------------------------------------------------------------------


class McpServerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "MCP Data Server"
    transport: Literal["http", "sse"] = "http"
    url: str = Field(min_length=1, max_length=2048)
    query_tool: str = ""
    sql_arg: str = "sql"
    dialect: str = "sqlite"
    test_only: bool = False


class McpToolCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get("/mcp")
def api_list_mcp() -> dict[str, Any]:
    return {"servers": list_mcp_servers()}


@router.post("/mcp")
def api_register_mcp(req: McpServerRequest) -> dict[str, Any]:
    try:
        srv = register_or_test_mcp_server(req.model_dump(), save=not req.test_only)
    except McpClientError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"server": srv, "tested_only": req.test_only}


@router.post("/mcp/builtin")
def api_add_builtin_mcp() -> dict[str, Any]:
    try:
        srv = add_builtin_bridge_preset()
    except McpClientError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"server": srv}


@router.post("/mcp/{server_id}/call")
def api_call_mcp(server_id: str, req: McpToolCallRequest) -> dict[str, Any]:
    try:
        result = call_mcp_tool(server_id, req.tool_name, req.arguments)
    except McpClientError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"tool_name": req.tool_name, "result": result}


@router.delete("/mcp/{server_id}")
def api_delete_mcp(server_id: str) -> dict[str, Any]:
    if not delete_mcp_server(server_id):
        raise HTTPException(status_code=404, detail="MCP server not found.")
    return {"deleted": True, "server_id": server_id}
