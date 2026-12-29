"""Tests for zero-LLM offline Q&A, push-down insights, external DB connector, and MCP data bridge."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from tests.owner_client import workspace_client

from src.offline_analyst import parse_question_to_sql
from src.schema import Column, SchemaContext, Table

client = workspace_client()


@pytest.fixture(autouse=True)
def isolated_bridge(tmp_path, monkeypatch):
    from src import db_connectors, mcp_client_manager
    from mcp_server.data_mcp import data_mcp

    monkeypatch.setattr(db_connectors, "CONNECTIONS_PATH", tmp_path / "db.json")
    monkeypatch.setattr(mcp_client_manager, "MCP_SERVERS_PATH", tmp_path / "servers.json")
    # In-memory FastMCP transport shares the isolated registries with the API.
    monkeypatch.setattr(mcp_client_manager, "_build_transport", lambda cfg: data_mcp)


def test_offline_nl_to_sql_tsql_and_sqlite_dialects():
    schema = SchemaContext(
        tables=(
            Table(
                project="local",
                dataset="ds1",
                name="orders",
                columns=(
                    Column("order_id", "INTEGER"),
                    Column("region", "TEXT"),
                    Column("revenue", "REAL"),
                ),
            ),
        )
    )
    res_sqlite = parse_question_to_sql("Top 5 revenue by region", schema, dialect="sqlite")
    assert "SUM" in res_sqlite["sql"]
    assert "GROUP BY" in res_sqlite["sql"]
    assert "LIMIT 5" in res_sqlite["sql"]

    res_tsql = parse_question_to_sql("Top 5 revenue by region", schema, dialect="tsql")
    assert "SELECT TOP 5" in res_tsql["sql"]
    assert "LIMIT" not in res_tsql["sql"]


def test_offline_ask_and_insights_on_uploaded_csv_without_llm(monkeypatch, isolated_datasets):
    # Ensure no LLM key is used
    monkeypatch.setenv("GOOGLE_API_KEY", "")

    csv_bytes = b"category,sales,qty\nShoes,500,5\nShoes,300,3\nHats,200,4\n"
    up = client.post(
        "/api/datasets/upload",
        files={"file": ("store.csv", csv_bytes, "text/csv")},
    )
    assert up.status_code == 200
    ds_id = up.json()["dataset"]["dataset_id"]

    try:
        # 1. Offline NL question (zero LLM)
        ask_res = client.post(
            "/api/ask",
            json={
                "question": "Total sales by category",
                "ai_mode": "offline",
                "source_type": "dataset",
                "source_id": ds_id,
            },
        )
        assert ask_res.status_code == 200
        data = ask_res.json()
        assert "offline" in data["route_taken"]
        assert data["guardrails"]["passed"] is True
        assert data["rows"][0]["category"] == "Shoes"
        assert data["rows"][0]["sum_sales"] == 800.0
        assert "Shoes" in data["explanation"]

        # 2. Push-down insights (zero LLM)
        ins_res = client.post(
            "/api/insights",
            json={"source_type": "dataset", "source_id": ds_id, "table_name": "store"},
        )
        assert ins_res.status_code == 200
        ins = ins_res.json()
        assert ins["row_count"] == 3
        assert len(ins["insights"]) >= 2
        assert len(ins["suggested_questions"]) >= 1
    finally:
        client.delete(f"/api/datasets/{ds_id}")


def test_external_db_connector_and_direct_sql_and_mcp_bridge(tmp_path: Path):
    db_path = tmp_path / "massive_sim.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE transactions (id INTEGER, dept TEXT, amount REAL)")
    conn.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?)",
        [(1, "Cloud", 1200.0), (2, "Cloud", 800.0), (3, "Retail", 450.0)],
    )
    conn.commit()
    conn.close()

    # Connect external SQLite DB via /api/databases
    c_res = client.post(
        "/api/databases",
        json={"name": "Warehouse Sim", "db_type": "sqlite", "database": str(db_path)},
    )
    assert c_res.status_code == 200
    conn_id = c_res.json()["connection"]["conn_id"]

    try:
        # Offline question on connected DB
        q_res = client.post(
            "/api/ask",
            json={
                "question": "Total amount by dept",
                "ai_mode": "offline",
                "source_type": "database",
                "source_id": conn_id,
            },
        )
        assert q_res.status_code == 200
        assert q_res.json()["rows"][0]["dept"] == "Cloud"
        assert q_res.json()["rows"][0]["sum_amount"] == 2000.0

        # Direct SQL guardrails block DROP
        bad_sql = client.post(
            "/api/sql/run",
            json={"source_type": "database", "source_id": conn_id, "sql": "DROP TABLE transactions"},
        )
        assert bad_sql.status_code == 200
        assert bad_sql.json()["passed"] is False

        # Register built-in MCP bridge and query via MCP wire protocol
        mcp_res = client.post("/api/mcp/builtin")
        assert mcp_res.status_code == 200
        srv = mcp_res.json()["server"]
        assert any(t["name"] == "execute_read_only_sql" for t in srv["tools"])

        call_res = client.post(
            f"/api/mcp/{srv['server_id']}/call",
            json={
                "tool_name": "execute_read_only_sql",
                "arguments": {
                    "source_type": "database",
                    "source_id": conn_id,
                    "sql": "SELECT dept, SUM(amount) AS total FROM transactions GROUP BY dept ORDER BY total DESC LIMIT 5",
                },
            },
        )
        assert call_res.status_code == 200
        assert call_res.json()["result"]["row_count"] == 2
        client.delete(f"/api/mcp/{srv['server_id']}")
    finally:
        client.delete(f"/api/databases/{conn_id}")


def test_mongodb_guardrails_offline_pipeline_and_duckdb_oracle(tmp_path: Path):
    import json
    import duckdb
    from src.db_connectors import check_mongo_query

    mongo_schema = SchemaContext(
        tables=(
            Table(
                project="mongo1",
                dataset="shop",
                name="orders",
                columns=(
                    Column("_id", "TEXT"),
                    Column("category", "TEXT"),
                    Column("total", "FLOAT"),
                ),
            ),
        )
    )

    # Offline NL -> MongoDB aggregation pipeline
    mongo_q = parse_question_to_sql("Top 5 total by category", mongo_schema, dialect="mongodb")
    spec = json.loads(mongo_q["sql"])
    assert spec["collection"] == "orders"
    assert any("$group" in st for st in spec["pipeline"])
    assert check_mongo_query(mongo_q["sql"], mongo_schema).passed is True

    # Write stage ($out / $merge) must be blocked
    bad_mongo = json.dumps({"collection": "orders", "pipeline": [{"$out": "stolen"}]})
    assert check_mongo_query(bad_mongo, mongo_schema).passed is False

    # Oracle dialect uses FETCH FIRST N ROWS ONLY
    ora_q = parse_question_to_sql("Total total by category", mongo_schema, dialect="oracle")
    assert "FETCH FIRST" in ora_q["sql"]

    # Live DuckDB connection via /api/databases + offline query
    ddb_path = tmp_path / "warehouse.duckdb"
    dconn = duckdb.connect(str(ddb_path))
    dconn.execute("CREATE TABLE sales (region VARCHAR, revenue DOUBLE)")
    dconn.execute("INSERT INTO sales VALUES ('EMEA', 900.0), ('APAC', 1500.0)")
    dconn.close()

    res = client.post(
        "/api/databases",
        json={"name": "Local DuckDB", "db_type": "duckdb", "database": str(ddb_path)},
    )
    assert res.status_code == 200
    cid = res.json()["connection"]["conn_id"]
    try:
        q = client.post(
            "/api/ask",
            json={
                "question": "Total revenue by region",
                "ai_mode": "offline",
                "source_type": "database",
                "source_id": cid,
            },
        )
        assert q.status_code == 200
        assert q.json()["rows"][0]["region"] == "APAC"
    finally:
        client.delete(f"/api/databases/{cid}")
