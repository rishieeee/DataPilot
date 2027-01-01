import pytest
from fastapi.testclient import TestClient

from src.api import app
from tests.owner_client import workspace_client


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/cache"), ("GET", "/api/datasets"), ("GET", "/api/databases"),
    ("POST", "/api/mcp"), ("POST", "/api/datasets/upload"), ("POST", "/ask"),
    ("DELETE", "/api/datasets/example"), ("POST", "/api/ask"), ("POST", "/api/sql/run"),
])
def test_denied_before_dispatch(method, path):
    client = TestClient(app)
    for headers in ({}, {"Authorization": "Bearer other-user"}):
        response = client.request(method, path, headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


def test_unconfigured_workspace_is_locked(monkeypatch):
    monkeypatch.setattr("src.access.owner_key", lambda: "")
    assert workspace_client().get("/api/config").status_code == 503


def test_authenticated_owner():
    response = workspace_client().get("/api/config")
    assert response.status_code == 200
    assert "unit-test-owner" not in response.text


@pytest.mark.parametrize("test_only", [True, False])
def test_custom_process_rejected_before_discovery(monkeypatch, test_only):
    monkeypatch.setattr("src.mcp_client_manager._inspect_async", lambda *_: pytest.fail("discovery"))
    response = workspace_client().post("/api/mcp", json={
        "test_only": test_only, "transport": "stdio", "command": "example",
    })
    assert response.status_code == 422


def test_mcp_transport_policy_and_redaction(monkeypatch):
    from types import SimpleNamespace
    from src import mcp_client_manager as m
    url = "https://example.invalid/mcp"
    monkeypatch.setattr(m, "get_settings", lambda: SimpleNamespace(datapilot_mcp_urls=(url,)))
    assert m._build_transport({"transport": "http", "url": url}) == url
    for transport in ["stdio", "http", "sse"]:
        with pytest.raises(m.McpClientError):
            m._build_transport({"transport": transport, "url": "https://other.invalid"})
    cfg = {"server_id": m.BUILTIN_ID, "transport": "stdio", "env": {"token": "private"},
           "command": "private", "args": ["private"], "url": "private"}
    monkeypatch.setattr(m, "_load_all", lambda: {"saved": cfg})
    monkeypatch.setattr(m, "StdioTransport", lambda **kwargs: kwargs)
    assert "private" not in str(m._build_transport(cfg))
    assert "private" not in workspace_client().get("/api/mcp").text


def test_sealed_registry_and_migration(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from cryptography.fernet import Fernet
    from src import db_connectors as db

    path = tmp_path / "connections.json"
    monkeypatch.setattr(db, "CONNECTIONS_PATH", path)
    settings = SimpleNamespace(datapilot_registry_key="")
    monkeypatch.setattr(db, "get_settings", lambda: settings)
    record = {"conn_id": "db", "password": "sensitive", "connection_url": "private-url"}
    with pytest.raises(db.DbConnectionError):
        db._save_all({"db": record})
    assert not path.exists()
    path.write_text(json.dumps({"db": record}))
    settings.datapilot_registry_key = Fernet.generate_key().decode()
    db.migrate_credentials()
    sealed = path.read_text()
    assert "sensitive" not in sealed and "private-url" not in sealed
    assert db.get_connection("db", include_secret=True) == record
    public = workspace_client().get("/api/databases").text
    assert "sensitive" not in public and "private-url" not in public
    assert "encrypted_credentials" not in public
    settings.datapilot_registry_key = Fernet.generate_key().decode()
    with pytest.raises(db.DbConnectionError):
        db.migrate_credentials()
    assert path.read_text() == sealed


@pytest.fixture
def analyst(monkeypatch):
    from src.config import get_settings
    monkeypatch.setattr(get_settings(), "datapilot_analyst_key", "regional")
    monkeypatch.setattr(get_settings(), "datapilot_analyst_region", "AMER")
    return TestClient(app, headers={"Authorization": "Bearer regional"})


def test_analyst_is_restricted(analyst):
    for path in ["/api/cache", "/api/datasets", "/api/databases", "/api/mcp"]:
        assert analyst.get(path).status_code == 403
    for path in ["/api/sql/run", "/api/insights", "/api/mcp/builtin", "/api/datasets/upload"]:
        assert analyst.post(path).status_code == 403
    for extra in [{"mode": "legacy"}, {"ai_mode": "offline"}, {"source_type": "database"},
                  {"on_behalf_of": {"tenant_id": "other", "region": "EMEA"}}]:
        assert analyst.post("/api/ask", json={"question": "customer count", **extra}).status_code == 403


@pytest.mark.parametrize("path", ["/ask", "/api/ask"])
@pytest.mark.parametrize("cached", [True, False])
def test_analyst_gateway_result(path, cached, analyst, monkeypatch):
    class Graph:
        def invoke(self, state):
            assert state["principal"] == {"tenant_id": "workspace-analyst", "region": "AMER"}
            if cached:
                return {"cache_hit": True, "rows": [{"count": 1}], "sql": "cached", "route_taken": "compiled"}
            return {"outcome": "give_up", "halt_reason": "access denied"}

    monkeypatch.setattr("src.api._load_graph", lambda gateway: Graph() if gateway else pytest.fail("legacy"))
    monkeypatch.setattr("src.api_frontend.has_any_llm_key", lambda *_: True)
    response = analyst.post(path, json={"question": "customer count"})
    assert response.status_code == 200
    assert response.json()["guardrails"]["passed"] is cached
    assert response.json()["audit"] is not None


def test_untrusted_dump_is_rejected_before_execution(tmp_path):
    from src.local_datasets import DatasetUploadError, _execute_safe_sql_dump
    for text in ["INVALID SQL (", "CREATE TABLE ok (id INT); DROP TABLE ok;"]:
        target = tmp_path / "test.db"
        with pytest.raises(DatasetUploadError):
            _execute_safe_sql_dump(text, target)
        assert not target.exists()


def test_no_duplicate_execution_on_summary_failure(monkeypatch, schema):
    import time
    from types import SimpleNamespace
    from src import source_analysis as api
    from src.models import GuardrailReport
    calls = []
    def invoke(messages):
        if calls:
            raise RuntimeError("summary unavailable")
        return SimpleNamespace(text="SELECT 1 LIMIT 1")
    monkeypatch.setattr(api, "has_any_llm_key", lambda *_: True)
    monkeypatch.setattr("src.graph._build_llm", lambda *_: SimpleNamespace(invoke=invoke))
    result = api.ask_sql_source(
        question="How many?", schema=schema, dialect="sqlite", route_label="local",
        source_name="demo", ai_mode="auto", check_fn=lambda _: GuardrailReport(passed=True),
        exec_fn=lambda sql: calls.append(sql) or [{"count": 1}], started_at=time.time(), session_id=None,
    )
    assert len(calls) == 1 and result.rows == [{"count": 1}]
    assert "summary unavailable" in result.explanation


def test_missing_provider_in_llm_mode(monkeypatch):
    monkeypatch.setattr("src.api_frontend.has_any_llm_key", lambda *_: False)
    response = workspace_client().post("/api/ask", json={"question": "What is revenue?", "ai_mode": "llm"})
    assert response.status_code == 503


def test_unknown_metric_is_not_a_row_count():
    from src.offline_analyst import parse_question_to_sql
    from src.schema import Column, Table, SchemaContext
    schema = SchemaContext(tables=(Table("local", "ds", "orders", (Column("city", "TEXT"),)),))
    for dialect in ["sqlite", "mongodb"]:
        result = parse_question_to_sql("average margin by city", schema, dialect=dialect)
        assert result["kind"] == "unsupported"


def test_connector_policy():
    from src.db_connectors import check_db_sql
    from src.schema import Column, SchemaContext, Table
    schema = SchemaContext(tables=(Table("db", "main", "sales", (Column("amount", "INT"),)),))
    for sql in ["SELECT missing FROM sales LIMIT 1", "SELECT amount FROM other.sales LIMIT 1",
                "SELECT amount FROM sales LIMIT -1"]:
        assert not check_db_sql(sql, schema, "sqlite").passed
    assert check_db_sql("SELECT SUM(amount) AS total FROM sales ORDER BY total LIMIT 1", schema, "sqlite").passed


def test_bridge_requires_selection(monkeypatch):
    from src import api_frontend as api
    monkeypatch.setattr(api, "get_mcp_server", lambda _: {
        "tools": [{"name": "list_data_sources"}, {"name": "execute_read_only_sql"}]})
    def sources(server, tool, args):
        assert tool == "list_data_sources"
        return {"connected_databases": [{"source_id": "first"}, {"source_id": "second"}]}
    monkeypatch.setattr(api, "call_mcp_tool", sources)
    response = workspace_client().post("/api/ask", json={
        "question": "Count rows", "source_type": "mcp", "source_id": "test",
    })
    assert response.status_code == 422


def test_local_source_respects_explicit_provider_restriction(monkeypatch, isolated_datasets):
    from src.config import get_settings
    client = workspace_client()
    item = client.post("/api/datasets/upload", files={"file": ("a.csv", b"amount\n1\n")}).json()["dataset"]
    ds_id = item["dataset_id"]
    # Explicit empty allowlist blocks LLM execution for this source.
    monkeypatch.setattr(get_settings(), "datapilot_source_providers", {ds_id: []})
    response = client.post("/api/ask", json={"source_type": "dataset", "source_id": ds_id,
                                            "ai_mode": "llm", "question": "total amount"})
    assert response.status_code == 503


def test_concurrent_registration(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from src import db_connectors as db
    monkeypatch.setattr(db, "CONNECTIONS_PATH", tmp_path / "db.json")
    monkeypatch.setattr(db, "introspect_connection", lambda cfg: [])
    with ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(db.create_or_test_connection,
                                [{"db_type": "sqlite", "name": str(n)} for n in range(8)]))
    assert {r["conn_id"] for r in records} == {r["conn_id"] for r in db.list_connections()}


def test_model_change_invalidates_cache(schema):
    from dataclasses import replace
    from src.cache.intent_hash import hash_intent
    from src.semantic.intent import Intent
    from src.semantic.model import load
    model = load(schema_context=schema)
    intent = Intent(measure="user_count")
    assert hash_intent(intent, None, model=model) != hash_intent(
        intent, None, model=replace(model, row_policies=()))


def test_no_implicit_preview(monkeypatch, schema):
    from src import offline_analyst as offline
    monkeypatch.setattr(offline, "match_intent_semantic", lambda *a, **kw: ("preview", 0.99, "stub"))
    assert offline.parse_question_to_sql("compose a sonnet", schema)["kind"] == "unsupported"


def test_bigquery_cost_preflight_fails_closed(monkeypatch, schema):
    from src import api_frontend
    from src.models import GuardrailReport
    monkeypatch.setattr(api_frontend, "check_guardrails", lambda *a: GuardrailReport(passed=True))
    def rejected(sql):
        raise RuntimeError("unavailable")
    monkeypatch.setattr(api_frontend, "check_cost", rejected)
    assert not api_frontend._check_bigquery("test", schema).passed


def test_recovery_after_initialization_failure(monkeypatch):
    from src import api
    from types import SimpleNamespace
    values = iter([None, "ok"])
    def build():
        if next(values) is None:
            raise RuntimeError("temporarily unavailable")
        return "ready"
    api._build_graph.cache_clear()
    try:
        monkeypatch.setattr(api.importlib, "import_module", lambda *_: SimpleNamespace(build_graph=build))
        assert api._load_graph(False) is None
        assert api._load_graph(False) == "ready"
    finally:
        api._build_graph.cache_clear()
