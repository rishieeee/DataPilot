"""Tests for local dataset upload (CSV, XLSX, SQL dump, SQLite DB) and guardrailed querying."""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import pandas as pd
from tests.owner_client import workspace_client


client = workspace_client()


def test_upload_csv_preview_query_guardrails_and_delete(isolated_datasets):
    csv_bytes = b"region,revenue,units\nNorth,1200.5,10\nSouth,850.0,7\n"
    up = client.post(
        "/api/datasets/upload",
        files={"file": ("sales_2026.csv", csv_bytes, "text/csv")},
        data={"name": "Sales 2026"},
    )
    assert up.status_code == 200
    ds = up.json()["dataset"]
    ds_id = ds["dataset_id"]
    try:
        assert ds["name"] == "Sales 2026"
        assert ds["total_rows"] == 2
        assert ds["tables"][0]["name"] == "sales_2026"

        prev = client.get(f"/api/datasets/{ds_id}/preview?table=sales_2026")
        assert prev.status_code == 200
        assert len(prev.json()["rows"]) == 2

        # Legitimate query passes
        ok = client.post(
            f"/api/datasets/{ds_id}/query",
            json={"sql": "SELECT region, SUM(revenue) AS rev FROM sales_2026 GROUP BY region LIMIT 10"},
        )
        assert ok.status_code == 200
        assert ok.json()["passed"] is True
        assert len(ok.json()["rows"]) == 2

        # Stacked DROP blocked
        bad_drop = client.post(
            f"/api/datasets/{ds_id}/query",
            json={"sql": "SELECT 1 LIMIT 1; DROP TABLE sales_2026"},
        )
        assert bad_drop.status_code == 200
        assert bad_drop.json()["passed"] is False

        # Missing LIMIT blocked
        bad_limit = client.post(
            f"/api/datasets/{ds_id}/query",
            json={"sql": "SELECT * FROM sales_2026"},
        )
        assert bad_limit.status_code == 200
        assert bad_limit.json()["passed"] is False

        # Unknown column blocked
        bad_col = client.post(
            f"/api/datasets/{ds_id}/query",
            json={"sql": "SELECT nonexistent_col FROM sales_2026 LIMIT 5"},
        )
        assert bad_col.status_code == 200
        assert bad_col.json()["passed"] is False
    finally:
        d = client.delete(f"/api/datasets/{ds_id}")
        assert d.status_code == 200


def test_upload_xlsx_multisheet_and_sql_dump_and_sqlite_db(tmp_path: Path, isolated_datasets):
    # 1. Multi-sheet XLSX
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame({"id": [1, 2], "product": ["A", "B"]}).to_excel(writer, sheet_name="Products", index=False)
        pd.DataFrame({"order_id": [10], "amount": [99.5]}).to_excel(writer, sheet_name="Orders", index=False)

    up_xlsx = client.post(
        "/api/datasets/upload",
        files={"file": ("workbook.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert up_xlsx.status_code == 200
    ds_xlsx = up_xlsx.json()["dataset"]
    try:
        names = {t["name"] for t in ds_xlsx["tables"]}
        assert names == {"products", "orders"}
    finally:
        client.delete(f"/api/datasets/{ds_xlsx['dataset_id']}")

    # 2. .sql dump
    sql_dump = (
        "CREATE TABLE customers (id INTEGER PRIMARY KEY, city TEXT);\n"
        "INSERT INTO customers VALUES (1, 'Tokyo'), (2, 'Berlin');\n"
    ).encode("utf-8")
    up_sql = client.post(
        "/api/datasets/upload",
        files={"file": ("seed.sql", sql_dump, "application/sql")},
    )
    assert up_sql.status_code == 200
    ds_sql = up_sql.json()["dataset"]
    try:
        assert ds_sql["tables"][0]["name"] == "customers"
        assert ds_sql["total_rows"] == 2
    finally:
        client.delete(f"/api/datasets/{ds_sql['dataset_id']}")

    # 3. .db SQLite file
    db_file = tmp_path / "sample.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE metrics (k TEXT, v REAL)")
    conn.execute("INSERT INTO metrics VALUES ('ctr', 0.12)")
    conn.commit()
    conn.close()

    up_db = client.post(
        "/api/datasets/upload",
        files={"file": ("sample.db", db_file.read_bytes(), "application/octet-stream")},
    )
    assert up_db.status_code == 200
    ds_db = up_db.json()["dataset"]
    try:
        assert ds_db["tables"][0]["name"] == "metrics"
        q = client.post(
            f"/api/datasets/{ds_db['dataset_id']}/query",
            json={"sql": "SELECT k, v FROM metrics LIMIT 5"},
        )
        assert q.json()["rows"] == [{"k": "ctr", "v": 0.12}]
    finally:
        client.delete(f"/api/datasets/{ds_db['dataset_id']}")
