"""Unit tests for the interactive frontend FastAPI endpoints (/api/*)."""

from __future__ import annotations

from tests.owner_client import workspace_client


client = workspace_client()


def test_config_endpoint():
    res = client.get("/api/config")
    assert res.status_code == 200
    data = res.json()
    assert "max_bytes_billed" in data
    assert "llm_model" in data
    assert "mcp_server" in data


def test_model_endpoint():
    res = client.get("/api/model")
    assert res.status_code == 200
    data = res.json()
    assert data["dialect"] == "bigquery"
    assert len(data["entities"]) == 6
    assert len(data["measures"]) >= 10
    assert len(data["dimensions"]) >= 10
    assert len(data["joins"]) == 5
    assert any(r["region"] == "APAC" for r in data["regions"])


def test_compile_preview_and_security_injection():
    # Valid intent + APAC principal injects geo/country filter on users
    res = client.post(
        "/api/compile",
        json={
            "intent": {
                "measure": "total_revenue",
                "dimensions": ["user_country"],
                "limit": 10,
            },
            "on_behalf_of": {"tenant_id": "t-apac", "region": "APAC"},
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["compiled"] is True
    assert data["security_applied"] is True
    assert "Japan" in data["secured_sql"]
    assert "Japan" not in data["base_sql"]
    assert data["proven_join_path"] == ["order_items.user_id = users.id"]


def test_compile_preview_denies_unknown_region():
    res = client.post(
        "/api/compile",
        json={
            "intent": {
                "measure": "user_count",
                "dimensions": ["user_country"],
            },
            "on_behalf_of": {"tenant_id": "t-bad", "region": "MARS"},
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["compiled"] is False
    assert data["security_denied"] is True
    assert "MARS" in data["security_error"]


def test_sandbox_check_blocks_stacked_drop():
    res = client.post(
        "/api/sandbox/check",
        json={"sql": "SELECT 1; DROP TABLE `bigquery-public-data.thelook_ecommerce.users`"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["passed"] is False
    assert data["checks_matrix"][0]["status"] == "failed"


def test_router_classify_patterns():
    res = client.post(
        "/api/router/classify",
        json={"question": "Why are customers complaining about latency and what is their total revenue?"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["route"] == "stack"
    assert len(data["structured_hits"]) >= 1
    assert len(data["unstructured_hits"]) >= 1


def test_notes_and_evals_and_cache_endpoints(tmp_path, monkeypatch):
    from src import api_frontend
    path = tmp_path / "sessions.db"
    monkeypatch.setattr(api_frontend, "SESSION_DB_PATH", path)
    monkeypatch.setattr(api_frontend, "_get_session_store", lambda: api_frontend.SessionStore(path))
    notes_res = client.get("/api/notes?limit=10")
    assert notes_res.status_code == 200
    assert notes_res.json()["total_count"] == 180

    evals_res = client.get("/api/evals")
    assert evals_res.status_code == 200
    ev = evals_res.json()
    assert len(ev["cases"]) == 30
    assert len(ev["runs"]) >= 2

    hash_res = client.post(
        "/api/cache/hash",
        json={"intent": {"measure": "total_revenue", "dimensions": ["product_category"]}},
    )
    assert hash_res.status_code == 200
    assert len(hash_res.json()["cache_key"]) >= 16

    cache_res = client.get("/api/cache")
    assert cache_res.status_code == 200
    assert "cache_entries" in cache_res.json()


def test_spa_index_and_404_api_guard():
    res = client.get("/")
    assert res.status_code == 200
    assert "DataPilot" in res.text

    not_found = client.get("/api/does_not_exist")
    assert not_found.status_code == 404
