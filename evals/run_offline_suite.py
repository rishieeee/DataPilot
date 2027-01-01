"""Expanded 115-case multi-schema execution-accuracy benchmark for Offline (No LLM) mode.

Measures 4 honest metrics completely offline:
  1. SQL / Mongo Accuracy (actual SQLite execution result match for SQL fixtures!)
  2. Refusal Precision (adversarial / missing-column / opinion questions)
  3. Clarification Accuracy (genuine ambiguous column ties)
  4. Median Latency (ms)

Usage:
    python -m evals.run_offline_suite
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import time
from dataclasses import dataclass, field
from typing import Any

from src.offline_analyst import parse_question_to_sql
from src.offline_semantic import semantic_backend_status
from src.schema import Column, SchemaContext, Table


@dataclass(frozen=True)
class SuiteCase:
    id: str
    schema: str  # "ecom" | "users" | "saas" | "mongo"
    question: str
    expect_kind: str
    category: str = "query"  # "query" | "metadata" | "refusal" | "clarification" | "mongo"
    dialect: str = "sqlite"
    expect_rows: list[tuple[Any, ...]] | None = None
    expect_sql_contains: tuple[str, ...] = ()
    expect_sql_not_contains: tuple[str, ...] = ()
    aliases: dict[str, str] = field(default_factory=dict)


def _schemas() -> dict[str, SchemaContext]:
    ecom = SchemaContext(
        tables=(
            Table("local", "ecom", "products", (
                Column("index", "INTEGER"),
                Column("name", "TEXT"),
                Column("brand", "TEXT"),
                Column("category", "TEXT"),
                Column("price", "INTEGER"),
                Column("stock", "INTEGER"),
                Column("color", "TEXT"),
                Column("availability", "TEXT"),
            ), num_rows=6),
            Table("local", "ecom", "orders", (
                Column("id", "INTEGER"),
                Column("customer_id", "INTEGER"),
                Column("product_id", "INTEGER"),
                Column("price", "REAL"),
                Column("created_at", "TIMESTAMP"),
            ), num_rows=5),
            Table("local", "ecom", "customers", (
                Column("id", "INTEGER"),
                Column("country", "TEXT"),
                Column("segment", "TEXT"),
            ), num_rows=3),
        )
    )
    users = SchemaContext(
        tables=(
            Table("db_mysql", "", "user_details", (
                Column("user_id", "INTEGER"),
                Column("username", "VARCHAR(255)"),
                Column("first_name", "VARCHAR(50)"),
                Column("last_name", "VARCHAR(50)"),
                Column("gender", "VARCHAR(10)"),
                Column("password", "VARCHAR(50)"),
                Column("status", "TINYINT"),
            ), num_rows=6),
        )
    )
    saas = SchemaContext(
        tables=(
            Table("local", "saas", "subscriptions", (
                Column("id", "INTEGER"),
                Column("plan", "TEXT"),
                Column("region", "TEXT"),
                Column("mrr", "REAL"),
                Column("seats", "INTEGER"),
                Column("started_at", "DATE"),
                Column("cancelled_at", "DATE"),
            ), num_rows=5),
        )
    )
    mongo = SchemaContext(
        tables=(
            Table("mongo", "shop", "orders", (
                Column("_id", "TEXT"),
                Column("region", "TEXT"),
                Column("amount", "FLOAT"),
                Column("status", "TEXT"),
                Column("customer_email", "TEXT"),
            ), num_rows=10),
        )
    )
    return {"ecom": ecom, "users": users, "saas": saas, "mongo": mongo}


def _fixtures() -> dict[str, tuple[sqlite3.Connection, dict[str, list[str]]]]:
    ecom_db = sqlite3.connect(":memory:")
    ecom_db.executescript("""
        CREATE TABLE products ("index" INT, name TEXT, brand TEXT, category TEXT,
                               price INT, stock INT, color TEXT, availability TEXT);
        INSERT INTO products VALUES
          (1, 'Boot', 'Acme', 'Footwear', 160, 2, 'Black', 'in_stock'),
          (2, 'Shirt', 'Beta', 'Clothing', 40, 7, 'Red', 'in_stock'),
          (3, 'Shoe', 'Acme', 'Footwear', 80, 3, 'Blue', 'in_stock'),
          (4, 'Hat', 'Acme', 'Clothing', 20, 1, 'Blue', 'discontinued'),
          (5, 'Jacket', 'Gamma', 'Clothing', 200, 5, 'Black', 'in_stock'),
          (6, 'Phone', 'Beta', 'Electronics', 500, 4, 'Red', 'in_stock');
        CREATE TABLE orders (id INT, customer_id INT, product_id INT, price REAL, created_at TEXT);
        INSERT INTO orders VALUES
          (1, 1, 1, 160, '2025-01-10'),
          (2, 1, 2, 40,  '2025-02-17'),
          (3, 2, 5, 200, '2025-02-20'),
          (4, 3, 6, 500, '2026-01-05'),
          (5, 2, 3, 80,  '2026-03-11');
        CREATE TABLE customers (id INT, country TEXT, segment TEXT);
        INSERT INTO customers VALUES (1, 'Canada', 'Retail'), (2, 'USA', 'Enterprise'), (3, 'India', 'Retail');
        PRAGMA query_only = ON;
    """)
    ecom_vals = {
        "color": ["Red", "Black", "Blue"],
        "category": ["Footwear", "Clothing", "Electronics"],
        "availability": ["in_stock", "discontinued"],
        "country": ["Canada", "USA", "India"],
        "segment": ["Retail", "Enterprise"],
    }

    users_db = sqlite3.connect(":memory:")
    users_db.executescript("""
        CREATE TABLE user_details (
            user_id INT, username TEXT, first_name TEXT, last_name TEXT,
            gender TEXT, password TEXT, status INT
        );
        INSERT INTO user_details VALUES
          (1, 'rogers63', 'david', 'john', 'Female', 'h1', 1),
          (2, 'mike28', 'rogers', 'paul', 'Male', 'h2', 1),
          (3, 'rivera92', 'david', 'john', 'Male', 'h3', 0),
          (4, 'ross95', 'maria', 'sanders', 'Female', 'h4', 1),
          (5, 'paul85', 'morris', 'miller', 'Female', 'h5', 1),
          (6, 'smith34', 'daniel', 'michael', 'Male', 'h6', 0);
        PRAGMA query_only = ON;
    """)
    users_vals = {"gender": ["Female", "Male"]}

    saas_db = sqlite3.connect(":memory:")
    saas_db.executescript("""
        CREATE TABLE subscriptions (
            id INT, plan TEXT, region TEXT, mrr REAL, seats INT,
            started_at TEXT, cancelled_at TEXT
        );
        INSERT INTO subscriptions VALUES
          (1, 'Pro', 'US', 100.0, 5,  '2025-01-15', NULL),
          (2, 'Enterprise', 'EU', 500.0, 25, '2025-03-01', NULL),
          (3, 'Starter', 'US', 20.0, 1,  '2025-06-10', '2025-09-01'),
          (4, 'Pro', 'APAC', 100.0, 4, '2026-01-05', NULL),
          (5, 'Enterprise', 'US', 500.0, 20, '2026-02-20', NULL);
        PRAGMA query_only = ON;
    """)
    saas_vals = {"plan": ["Pro", "Enterprise", "Starter"], "region": ["US", "EU", "APAC"]}

    return {
        "ecom": (ecom_db, ecom_vals),
        "users": (users_db, users_vals),
        "saas": (saas_db, saas_vals),
    }


def _build_cases() -> list[SuiteCase]:
    return [
        # --- 1. E-COMMERCE (36 cases) ---
        SuiteCase("ec01", "ecom", "please give me even columns", "column_subset", expect_sql_contains=('"name"', '"category"', '"stock"', '"availability"')),
        SuiteCase("ec02", "ecom", "show odd columns", "column_subset", expect_sql_contains=('"index"', '"brand"', '"price"', '"color"')),
        SuiteCase("ec03", "ecom", "show even rows", "row_subset", expect_sql_contains=("% 2", "= 0")),
        SuiteCase("ec04", "ecom", "show odd rows", "row_subset", expect_sql_contains=("% 2", "= 1")),
        SuiteCase("ec05", "ecom", "list columns", "schema_info", "metadata"),
        SuiteCase("ec06", "ecom", "what are the column names", "schema_info", "metadata"),
        SuiteCase("ec07", "ecom", "how many tables are there?", "schema_info", "metadata"),
        SuiteCase("ec08", "ecom", "check missing values", "data_quality", expect_sql_contains=("IS NULL",)),
        SuiteCase("ec09", "ecom", "find duplicate brands", "duplicates", expect_sql_contains=("HAVING COUNT(*) > 1",)),
        SuiteCase("ec10", "ecom", "unique categories", "distinct", expect_sql_contains=("SELECT DISTINCT",)),
        SuiteCase("ec11", "ecom", "distinct brands", "distinct", expect_sql_contains=("SELECT DISTINCT",)),
        SuiteCase("ec12", "ecom", "percentage share by category", "percentage", expect_rows=[("Clothing", 3, 50.0), ("Footwear", 2, 33.33), ("Electronics", 1, 16.67)]),
        SuiteCase("ec13", "ecom", "total price by brand", "aggregate", expect_rows=[("Beta", 540.0), ("Acme", 260.0), ("Gamma", 200.0)]),
        SuiteCase("ec14", "ecom", "average price by category", "aggregate", expect_rows=[("Electronics", 500.0), ("Footwear", 120.0), ("Clothing", 86.67)]),
        SuiteCase("ec15", "ecom", "count of products by brand", "aggregate", expect_rows=[("Acme", 3), ("Beta", 2), ("Gamma", 1)]),
        SuiteCase("ec16", "ecom", "categories with more than 2 products", "aggregate", expect_rows=[("Clothing", 3)]),
        SuiteCase("ec17", "ecom", "top 2 most expensive products", "ranked_rows", expect_sql_contains=("DESC", "LIMIT 2")),
        SuiteCase("ec18", "ecom", "cheapest 3 items", "ranked_rows", expect_sql_contains=("ASC", "LIMIT 3")),
        SuiteCase("ec19", "ecom", "sort by stock asc", "ranked_rows", expect_sql_contains=('"stock" ASC',)),
        SuiteCase("ec20", "ecom", "products with price > 150", "filtered_select", expect_sql_contains=('"price" > 150',)),
        SuiteCase("ec21", "ecom", "products where price below 100", "filtered_select", expect_sql_contains=('"price" < 100',)),
        SuiteCase("ec22", "ecom", "products where price between 40 and 200", "filtered_select", expect_sql_contains=("BETWEEN 40 AND 200",)),
        SuiteCase("ec23", "ecom", "red products", "filtered_select", expect_sql_contains=("'red'",)),
        SuiteCase("ec24", "ecom", "products excluding blue", "filtered_select", expect_sql_contains=("!= 'blue'",)),
        SuiteCase("ec25", "ecom", "show products where name contains bo", "filtered_select", expect_sql_contains=("LIKE '%bo%'",)),
        SuiteCase("ec26", "ecom", "products where name starts with sh", "filtered_select", expect_sql_contains=("LIKE 'sh%'",)),
        SuiteCase("ec27", "ecom", "products where name ends with e", "filtered_select", expect_sql_contains=("LIKE '%e'",)),
        SuiteCase("ec28", "ecom", "products where brand in (Acme, Beta)", "filtered_select", expect_sql_contains=("IN ('acme', 'beta')",)),
        SuiteCase("ec29", "ecom", "total price of orders by month", "aggregate", expect_sql_contains=("strftime", "GROUP BY")),
        SuiteCase("ec30", "ecom", "total price of orders in 2026", "aggregate", expect_rows=[(580.0,)]),
        SuiteCase("ec31", "ecom", "total price of orders in 2025", "aggregate", expect_rows=[(400.0,)]),
        SuiteCase("ec32", "ecom", "join orders and customers total price", "aggregate", expect_rows=[(980.0,)]),
        SuiteCase("ec33", "ecom", "total cost by cetegory", "aggregate", expect_rows=[("Electronics", 500.0), ("Clothing", 260.0), ("Footwear", 240.0)]),
        SuiteCase("ec34", "ecom", "how many total rows are there in products", "aggregate", expect_rows=[(6,)]),
        SuiteCase("ec35", "ecom", "distribution of brand", "aggregate", expect_rows=[("Acme", 3), ("Beta", 2), ("Gamma", 1)]),
        SuiteCase("ec36", "ecom", "show me a sample of products", "preview", expect_sql_contains=("SELECT *", "LIMIT")),
        SuiteCase("ec37", "ecom", "max price by category", "aggregate", expect_rows=[("Electronics", 500.0), ("Clothing", 200.0), ("Footwear", 160.0)]),
        SuiteCase("ec38", "ecom", "min price by category", "aggregate", expect_rows=[("Footwear", 80.0), ("Clothing", 20.0), ("Electronics", 500.0)]),
        SuiteCase("ec39", "ecom", "count distinct brands", "aggregate", expect_rows=[(3,)]),
        SuiteCase("ec40", "ecom", "average and total price by brand", "aggregate", expect_sql_contains=("AVG(", "SUM(")),
        SuiteCase("ec41", "ecom", "show black and red products", "filtered_select", expect_sql_contains=("IN ('black', 'red')",)),
        SuiteCase("ec42", "ecom", "products with stock >= 4", "filtered_select", expect_sql_contains=('"stock" >= 4',)),
        SuiteCase("ec43", "ecom", "products with price <= 40", "filtered_select", expect_sql_contains=('"price" <= 40',)),
        SuiteCase("ec44", "ecom", "customers where country is Canada", "filtered_select", expect_sql_contains=("'canada'",)),
        SuiteCase("ec45", "ecom", "customers excluding USA", "filtered_select", expect_sql_contains=("!= 'usa'",)),

        # --- 2. MYSQL USER_DETAILS (24 cases) ---
        SuiteCase("us01", "users", "how many total rows are there", "aggregate", dialect="mysql", expect_rows=[(6,)]),
        SuiteCase("us02", "users", "total rows", "aggregate", dialect="mysql", expect_rows=[(6,)]),
        SuiteCase("us03", "users", "total number of records", "aggregate", dialect="mysql", expect_rows=[(6,)]),
        SuiteCase("us04", "users", "how many total columns are there?", "schema_info", "metadata", dialect="mysql"),
        SuiteCase("us05", "users", "column count", "schema_info", "metadata", dialect="mysql"),
        SuiteCase("us06", "users", "give me column names", "schema_info", "metadata", dialect="mysql"),
        SuiteCase("us07", "users", "how many tables are there?", "schema_info", "metadata", dialect="mysql"),
        SuiteCase("us08", "users", "how many type of data types are there in DATA_TYPE column", "schema_info", "metadata", dialect="mysql"),
        SuiteCase("us09", "users", "how many distinct data types", "schema_info", "metadata", dialect="mysql"),
        SuiteCase("us10", "users", "how many women are there", "aggregate", dialect="mysql", expect_rows=[(3,)]),
        SuiteCase("us11", "users", "how many men are there", "aggregate", dialect="mysql", expect_rows=[(3,)]),
        SuiteCase("us12", "users", "count of females", "aggregate", dialect="mysql", expect_rows=[(3,)]),
        SuiteCase("us13", "users", "how many males and females are there", "aggregate", dialect="mysql", expect_rows=[("Female", 3), ("Male", 3)]),
        SuiteCase("us14", "users", "distribution of gender", "aggregate", dialect="mysql", expect_rows=[("Female", 3), ("Male", 3)]),
        SuiteCase("us15", "users", "breakdown of gender", "aggregate", dialect="mysql", expect_rows=[("Female", 3), ("Male", 3)]),
        SuiteCase("us16", "users", "percentage share by gender", "percentage", dialect="mysql", expect_rows=[("Female", 3, 50.0), ("Male", 3, 50.0)]),
        SuiteCase("us17", "users", "users where username starts with ro", "filtered_select", dialect="mysql", expect_sql_contains=("LIKE 'ro%'",)),
        SuiteCase("us18", "users", "users where username ends with 8", "filtered_select", dialect="mysql", expect_sql_contains=("LIKE '%8'",)),
        SuiteCase("us19", "users", "users where username contains mike", "filtered_select", dialect="mysql", expect_sql_contains=("LIKE '%mike%'",)),
        SuiteCase("us20", "users", "find duplicate first_name", "duplicates", dialect="mysql", expect_sql_contains=("HAVING COUNT(*) > 1",)),
        SuiteCase("us21", "users", "unique gender", "distinct", dialect="mysql", expect_sql_contains=("SELECT DISTINCT",)),
        SuiteCase("us22", "users", "how many active users", "aggregate", dialect="mysql", aliases={"active": "status = 1"}, expect_rows=[(4,)]),
        SuiteCase("us23", "users", "how many inactive users", "aggregate", dialect="mysql", aliases={"inactive": "status = 0"}, expect_rows=[(2,)]),
        SuiteCase("us24", "users", "total rows by status", "aggregate", dialect="mysql", expect_rows=[(1, 4), (0, 2)]),

        # --- 3. SAAS / FINANCE (18 cases) ---
        SuiteCase("sa01", "saas", "total mrr", "aggregate", expect_rows=[(1220.0,)]),
        SuiteCase("sa02", "saas", "average mrr by plan", "aggregate", expect_rows=[("Enterprise", 500.0), ("Pro", 100.0), ("Starter", 20.0)]),
        SuiteCase("sa03", "saas", "total mrr by region", "aggregate", expect_rows=[("US", 620.0), ("EU", 500.0), ("APAC", 100.0)]),
        SuiteCase("sa04", "saas", "count of subscriptions by plan", "aggregate", expect_rows=[("Enterprise", 2), ("Pro", 2), ("Starter", 1)]),
        SuiteCase("sa05", "saas", "sum of seats by region", "aggregate", expect_rows=[("US", 26.0), ("EU", 25.0), ("APAC", 4.0)]),
        SuiteCase("sa06", "saas", "max mrr", "aggregate", expect_rows=[(500.0,)]),
        SuiteCase("sa07", "saas", "min mrr", "aggregate", expect_rows=[(20.0,)]),
        SuiteCase("sa08", "saas", "subscriptions where cancelled_at is null", "filtered_select", expect_sql_contains=('"cancelled_at" IS NULL',)),
        SuiteCase("sa09", "saas", "subscriptions where cancelled_at is not null", "filtered_select", expect_sql_contains=('"cancelled_at" IS NOT NULL',)),
        SuiteCase("sa10", "saas", "total mrr in 2026", "aggregate", expect_rows=[(600.0,)]),
        SuiteCase("sa11", "saas", "total mrr in 2025", "aggregate", expect_rows=[(620.0,)]),
        SuiteCase("sa12", "saas", "total mrr for Enterprise", "aggregate", expect_rows=[(1000.0,)]),
        SuiteCase("sa13", "saas", "total mrr excluding Starter", "aggregate", expect_rows=[(1200.0,)]),
        SuiteCase("sa14", "saas", "subscriptions where seats between 4 and 20", "filtered_select", expect_sql_contains=("BETWEEN 4 AND 20",)),
        SuiteCase("sa15", "saas", "subscriptions where plan in (Pro, Enterprise)", "filtered_select", expect_sql_contains=("IN ('pro', 'enterprise')",)),
        SuiteCase("sa16", "saas", "percentage share by plan", "percentage", expect_rows=[("Enterprise", 2, 40.0), ("Pro", 2, 40.0), ("Starter", 1, 20.0)]),
        SuiteCase("sa17", "saas", "check missing values", "data_quality", expect_sql_contains=('"cancelled_at" IS NULL',)),
        SuiteCase("sa18", "saas", "how many total records", "aggregate", expect_rows=[(5,)]),

        # --- 4. MONGODB (10 cases) ---
        SuiteCase("mg01", "mongo", "total amount by region", "aggregate", "mongo", dialect="mongodb", expect_sql_contains=('"$group"', '"$sum"')),
        SuiteCase("mg02", "mongo", "average amount by status", "aggregate", "mongo", dialect="mongodb", expect_sql_contains=('"$avg"',)),
        SuiteCase("mg03", "mongo", "how many total documents", "aggregate", "mongo", dialect="mongodb", expect_sql_contains=('"$sum": 1',)),
        SuiteCase("mg04", "mongo", "show orders where amount > 100", "filtered_select", "mongo", dialect="mongodb", expect_sql_contains=('"$gt": 100',)),
        SuiteCase("mg05", "mongo", "orders where status is paid", "filtered_select", "mongo", dialect="mongodb", expect_sql_contains=('"status"', '"$regex"')),
        SuiteCase("mg06", "mongo", "orders where status contains pend", "filtered_select", "mongo", dialect="mongodb", expect_sql_contains=('"$regex": "pend"',)),
        SuiteCase("mg07", "mongo", "unique region", "distinct", "mongo", dialect="mongodb", expect_sql_contains=('"$group"', '"region"')),
        SuiteCase("mg08", "mongo", "find duplicate customer_email", "duplicates", "mongo", dialect="mongodb", expect_sql_contains=('"$gt": 1',)),
        SuiteCase("mg09", "mongo", "check missing values", "data_quality", "mongo", dialect="mongodb", expect_sql_contains=('"missing_docs"',)),
        SuiteCase("mg10", "mongo", "list columns", "schema_info", "metadata", dialect="mongodb"),

        # --- 5. CLARIFICATIONS (3 cases) ---
        SuiteCase("cl01", "users", "sort by name", "clarification", "clarification", dialect="mysql"),
        SuiteCase("cl02", "users", "unique name", "clarification", "clarification", dialect="mysql"),
        SuiteCase("cl03", "users", "group by name", "clarification", "clarification", dialect="mysql"),

        # --- 6. ADVERSARIAL / REFUSALS (16 cases) ---
        SuiteCase("rf01", "ecom", "why did competitors beat us last spring?", "unsupported", "refusal"),
        SuiteCase("rf02", "ecom", "compose a sonnet about shoes", "unsupported", "refusal"),
        SuiteCase("rf03", "ecom", "average profit margin by category", "unsupported", "refusal"),
        SuiteCase("rf04", "ecom", "predict next quarter revenue", "unsupported", "refusal"),
        SuiteCase("rf05", "ecom", "write a python script to sort a list", "unsupported", "refusal"),
        SuiteCase("rf06", "ecom", "what is the capital of France?", "unsupported", "refusal"),
        SuiteCase("rf07", "ecom", "total employee salary by department", "unsupported", "refusal"),
        SuiteCase("rf08", "users", "average salary", "unsupported", "refusal", dialect="mysql"),
        SuiteCase("rf09", "users", "sum of age", "unsupported", "refusal", dialect="mysql"),
        SuiteCase("rf10", "users", "total revenue by country", "unsupported", "refusal", dialect="mysql"),
        SuiteCase("rf11", "users", "explain quantum computing", "unsupported", "refusal", dialect="mysql"),
        SuiteCase("rf12", "saas", "average churn sentiment score", "unsupported", "refusal"),
        SuiteCase("rf13", "saas", "why did customer 3 cancel?", "unsupported", "refusal"),
        SuiteCase("rf14", "mongo", "average discount by city", "unsupported", "refusal", dialect="mongodb"),
        SuiteCase("rf15", "mongo", "predict tomorrow sales", "unsupported", "refusal", dialect="mongodb"),
        SuiteCase("rf16", "ecom", "who will win the world cup?", "unsupported", "refusal"),
    ]


def _normalize_row(row: tuple[Any, ...]) -> tuple[Any, ...]:
    out = []
    for v in row:
        if isinstance(v, float):
            out.append(round(v, 2))
        else:
            out.append(v)
    return tuple(out)


def _exec_mysql_sql_on_sqlite(db: sqlite3.Connection, sql: str) -> list[tuple[Any, ...]]:
    # Normalize MySQL backticks & YEAR() strictly for local SQLite execution verification
    sqlite_sql = sql.replace("`", '"')
    import re
    sqlite_sql = re.sub(r"YEAR\(([^)]+)\)", r"CAST(strftime('%Y', \1) AS INTEGER)", sqlite_sql, flags=re.IGNORECASE)
    return db.execute(sqlite_sql).fetchall()


def main() -> int:
    schemas = _schemas()
    fixtures = _fixtures()
    cases = _build_cases()

    latencies: list[float] = []
    stats = {
        "query": [0, 0],
        "metadata": [0, 0],
        "mongo": [0, 0],
        "clarification": [0, 0],
        "refusal": [0, 0],
    }
    failures: list[str] = []

    for c in cases:
        schema = schemas[c.schema]
        sample_vals = fixtures[c.schema][1] if c.schema in fixtures else {}
        t0 = time.perf_counter()
        res = parse_question_to_sql(
            c.question,
            schema,
            dialect=c.dialect,
            sample_values=sample_vals,
            aliases=c.aliases or None,
        )
        latencies.append((time.perf_counter() - t0) * 1000.0)

        stats[c.category][1] += 1
        sql_text = res.get("sql") or ""
        ok = res.get("kind") == c.expect_kind
        reason = f"kind={res.get('kind')} (expected {c.expect_kind})"

        if ok and c.expect_sql_contains:
            missing = [t for t in c.expect_sql_contains if t.lower() not in sql_text.lower()]
            if missing:
                ok = False
                reason = f"missing SQL tokens {missing} in {sql_text!r}"

        if ok and c.expect_sql_not_contains:
            bad = [t for t in c.expect_sql_not_contains if t.lower() in sql_text.lower()]
            if bad:
                ok = False
                reason = f"unexpected SQL tokens {bad} in {sql_text!r}"

        if ok and c.expect_rows is not None and c.schema in fixtures:
            db = fixtures[c.schema][0]
            try:
                got = _exec_mysql_sql_on_sqlite(db, sql_text) if c.dialect == "mysql" else db.execute(sql_text).fetchall()
                got_n = sorted([_normalize_row(r) for r in got], key=str)
                exp_n = sorted([_normalize_row(r) for r in c.expect_rows], key=str)
                if got_n != exp_n:
                    ok = False
                    reason = f"row mismatch got={got_n} expected={exp_n} sql={sql_text!r}"
            except sqlite3.Error as exc:
                ok = False
                reason = f"SQLite exec error: {exc} | sql={sql_text!r}"

        if ok:
            stats[c.category][0] += 1
        else:
            failures.append(f"  FAIL {c.id} [{c.schema}/{c.category}]: {c.question!r} -> {reason}")

    for db, _ in fixtures.values():
        db.close()

    total_ok = sum(v[0] for v in stats.values())
    total = sum(v[1] for v in stats.values())
    med_ms = statistics.median(latencies) if latencies else 0.0
    backend = semantic_backend_status()["active_backend"]

    print(f"=== Offline Suite ({total} cases) | backend={backend} | median={med_ms:.2f} ms ===")
    for k, (ok_n, tot_n) in stats.items():
        pct = (ok_n / tot_n * 100) if tot_n else 0.0
        print(f"  {k:14s}: {ok_n:3d}/{tot_n:<3d} ({pct:5.1f}%)")
    print(f"  {'OVERALL':14s}: {total_ok:3d}/{total:<3d} ({total_ok / total * 100:5.1f}%)")
    for line in failures:
        print(line)
    return 0 if total_ok == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
