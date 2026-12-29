"""Deterministic evaluation runner for DataPilot Offline Only (No LLM) mode.

Measures intent classification accuracy, SQL generation correctness,
value-aware linking, typo tolerance, semantic matching, and honest refusal
rate on unsupported questions — completely offline in <1 second.

Usage:
    python -m evals.run_offline_evals
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from src.offline_analyst import parse_question_to_sql
from src.offline_semantic import semantic_backend_status
from src.schema import Column, SchemaContext, Table

CASES_PATH = Path(__file__).with_name("offline_cases.json")


def _demo_schema() -> SchemaContext:
    return SchemaContext(
        tables=(
            Table(
                project="local",
                dataset="eval",
                name="products",
                num_rows=100,
                columns=(
                    Column("index", "INTEGER"),
                    Column("name", "TEXT"),
                    Column("brand", "TEXT"),
                    Column("category", "TEXT"),
                    Column("price", "INTEGER"),
                    Column("stock", "INTEGER"),
                    Column("color", "TEXT"),
                    Column("availability", "TEXT"),
                ),
            ),
            Table(
                project="local",
                dataset="eval",
                name="orders",
                num_rows=500,
                columns=(
                    Column("id", "INTEGER"),
                    Column("customer_id", "INTEGER"),
                    Column("product_id", "INTEGER"),
                    Column("price", "REAL"),
                    Column("created_at", "TIMESTAMP"),
                ),
            ),
            Table(
                project="local",
                dataset="eval",
                name="customers",
                num_rows=200,
                columns=(
                    Column("id", "INTEGER"),
                    Column("country", "TEXT"),
                    Column("segment", "TEXT"),
                ),
            ),
        )
    )


def main() -> int:
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    schema = _demo_schema()
    sample_values = {
        "color": ["Red", "Black", "Blue"],
        "category": ["Footwear", "Clothing", "Electronics"],
        "availability": ["in_stock", "discontinued"],
    }

    # Check business values independently of SQL formatting and aliases.
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE products ("index" INT, name TEXT, brand TEXT, category TEXT,
                               price INT, stock INT, color TEXT, availability TEXT);
        INSERT INTO products VALUES
          (1, 'Boot', 'A', 'Footwear', 160, 2, 'Black', 'in_stock'),
          (2, 'Shirt', 'B', 'Clothing', 40, 7, 'Red', 'in_stock'),
          (3, 'Shoe', 'A', 'Footwear', 80, 3, 'Blue', 'in_stock'),
          (4, 'Hat', 'A', 'Clothing', 20, 1, 'Blue', 'in_stock');
        CREATE TABLE orders (id INT, customer_id INT, product_id INT, price REAL, created_at TEXT);
        INSERT INTO orders VALUES (1, 1, 1, 160, '2025-01-01'), (2, 1, 2, 40, '2025-02-17');
        CREATE TABLE customers (id INT, country TEXT, segment TEXT);
        INSERT INTO customers VALUES (1, 'Canada', 'Retail');
        PRAGMA query_only = ON;
    """)
    expected = {
        "off09": [("Footwear", 2, 50.0), ("Clothing", 2, 50.0)],
        "off10": [("A", 3, 86.67), ("B", 1, 40.0)],
        "off11": [("Footwear", 120.0), ("Clothing", 30.0)],
        "off12": [("A", 260.0), ("B", 40.0)],
        "off20": [("2025-01", 1), ("2025-02", 1)],
        "off21": [(200.0,)],
    }
    passed = 0
    failed_cases: list[str] = []

    for c in data["cases"]:
        res = parse_question_to_sql(
            c["question"],
            schema,
            dialect="sqlite",
            sample_values=sample_values,
        )
        ok_kind = res.get("kind") == c["expect_kind"]
        sql_text = res.get("sql") or ""
        ok_sql = all(tok.lower() in sql_text.lower() for tok in c.get("expect_sql_contains", []))
        if sql_text:
            try:
                rows = db.execute(sql_text).fetchall()
                if c["id"] in expected and sorted(rows) != sorted(expected[c["id"]]):
                    failed_cases.append(f"  Incorrect values for {c['id']}: {rows!r}")
                    ok_sql = False
            except sqlite3.Error as exc:
                failed_cases.append(f"  Execution failed for {c['id']}: {exc}")
                ok_sql = False
        if ok_kind and ok_sql:
            passed += 1
        else:
            failed_cases.append(
                f"  FAIL {c['id']}: {c['question']!r} -> got kind={res.get('kind')} sql={sql_text!r}"
            )

    db.close()
    total = len(data["cases"])
    pct = (passed / total) * 100 if total else 0
    print(f"Offline Golden Eval: {passed}/{total} ({pct:.1f}%) | backend={semantic_backend_status()['active_backend']}")
    for line in failed_cases:
        print(line)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
