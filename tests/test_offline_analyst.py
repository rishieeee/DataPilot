"""Comprehensive tests for Offline Only (No LLM) query accuracy and honesty."""

from __future__ import annotations

from tests.owner_client import workspace_client

from src.offline_analyst import parse_question_to_sql
from src.schema import Column, SchemaContext, Table

client = workspace_client()


def _products_schema() -> SchemaContext:
    return SchemaContext(
        tables=(
            Table(
                project="local",
                dataset="ds_test",
                name="products_100",
                num_rows=100,
                columns=(
                    Column("index", "INTEGER"),
                    Column("name", "TEXT"),
                    Column("description", "TEXT"),
                    Column("brand", "TEXT"),
                    Column("category", "TEXT"),
                    Column("price", "INTEGER"),
                    Column("currency", "TEXT"),
                    Column("stock", "INTEGER"),
                    Column("ean", "INTEGER"),
                    Column("color", "TEXT"),
                    Column("size", "TEXT"),
                    Column("availability", "TEXT"),
                    Column("internal_id", "INTEGER"),
                ),
            ),
        )
    )


def test_even_and_odd_columns_and_rows():
    s = _products_schema()

    even_c = parse_question_to_sql("please give me even columns", s, dialect="sqlite")
    assert even_c["kind"] == "column_subset"
    assert '"name"' in even_c["sql"]
    assert '"brand"' in even_c["sql"]
    assert '"price"' in even_c["sql"]
    assert '"index"' not in even_c["sql"]

    odd_c = parse_question_to_sql("show odd columns", s, dialect="sqlite")
    assert odd_c["kind"] == "column_subset"
    assert '"index"' in odd_c["sql"]
    assert '"category"' in odd_c["sql"]
    assert '"brand"' not in odd_c["sql"]

    even_r = parse_question_to_sql("show even rows", s, dialect="sqlite")
    assert even_r["kind"] == "row_subset"
    assert "ROW_NUMBER()" in even_r["sql"]
    assert "% 2 = 0" in even_r["sql"]

    odd_r = parse_question_to_sql("give me odd rows", s, dialect="tsql")
    assert odd_r["kind"] == "row_subset"
    assert "TOP" in odd_r["sql"]
    assert "% 2 = 1" in odd_r["sql"]


def test_schema_nulls_duplicates_distinct_and_column_projection():
    s = _products_schema()

    cols_q = parse_question_to_sql("list columns", s)
    assert cols_q["kind"] == "schema_info"
    assert len(cols_q["rows"]) == 13

    nulls_q = parse_question_to_sql("check missing values", s)
    assert nulls_q["kind"] == "data_quality"
    assert "CASE WHEN" in nulls_q["sql"]

    dup_q = parse_question_to_sql("find duplicate brands", s)
    assert dup_q["kind"] == "duplicates"
    assert "HAVING COUNT(*) > 1" in dup_q["sql"]

    dist_q = parse_question_to_sql("unique categories", s)
    assert dist_q["kind"] == "distinct"
    assert "SELECT DISTINCT" in dist_q["sql"]

    proj_q = parse_question_to_sql("give me name, brand, price where price > 500", s)
    assert proj_q["kind"] == "filtered_select"
    assert '"name", "brand", "price"' in proj_q["sql"]
    assert '"price" > 500' in proj_q["sql"]


def test_natural_filters_ranking_and_honest_unsupported():
    s = _products_schema()

    rank_q = parse_question_to_sql("top 5 most expensive products", s)
    assert rank_q["kind"] == "ranked_rows"
    assert '"price" DESC' in rank_q["sql"]
    assert "LIMIT 5" in rank_q["sql"]

    cheap_q = parse_question_to_sql("cheapest 5 products", s)
    assert cheap_q["kind"] == "ranked_rows"
    assert '"price" ASC' in cheap_q["sql"]

    nl_flt = parse_question_to_sql("show products with price below 100", s)
    assert '"price" < 100' in nl_flt["sql"]

    btw = parse_question_to_sql("products where price between 50 and 200", s)
    assert '"price" BETWEEN 50 AND 200' in btw["sql"]

    # Honest refusal instead of silently running SUM(price) GROUP BY category!
    bad = parse_question_to_sql("why did competitors beat us last spring?", s)
    assert bad["kind"] == "unsupported"
    assert bad["sql"] is None
    assert "couldn't confidently map" in bad["explanation"]


def test_end_to_end_offline_api_on_csv_all_patterns(isolated_datasets):
    csv_bytes = (
        b"index,name,brand,category,price,stock,color\n"
        b"1,Shirt,Acme,Clothing,40,15,Red\n"
        b"2,Shoe,Nike,Footwear,120,8,Black\n"
        b"3,Hat,Acme,Clothing,25,30,Red\n"
        b"4,Jacket,North,Clothing,200,5,Blue\n"
        b"5,Boot,Nike,Footwear,180,2,Black\n"
    )
    up = client.post("/api/datasets/upload", files={"file": ("p_test.csv", csv_bytes, "text/csv")})
    assert up.status_code == 200
    ds_id = up.json()["dataset"]["dataset_id"]

    try:
        cases = [
            ("please give me even columns", lambda d: list(d["rows"][0].keys()) == ["name", "category", "stock"]),
            ("show odd rows", lambda d: len(d["rows"]) == 3),
            ("list columns", lambda d: len(d["rows"]) == 7),
            ("unique brands", lambda d: len(d["rows"]) == 3),
            ("find duplicate brands", lambda d: len(d["rows"]) == 2),
            ("check missing values", lambda d: len(d["rows"]) == 1),
            ("top 2 most expensive products", lambda d: len(d["rows"]) == 2 and d["rows"][0]["price"] == 200),
            ("give me name, price where price > 100", lambda d: len(d["rows"]) == 3 and set(d["rows"][0].keys()) == {"name", "price"}),
            ("average price by category", lambda d: d["rows"][0]["category"] == "Footwear"),
            ("count of products by brand", lambda d: len(d["rows"]) == 3),
            ("price between 30 and 150", lambda d: len(d["rows"]) == 2),
            ("why did competitors launch earlier?", lambda d: d["rows"] is None and d["sql"] is None and "Offline Only" in d["explanation"]),
            ("how many total rows are there", lambda d: d["rows"] == [{"row_count": 5}]),
        ]
        for q, check in cases:
            res = client.post(
                "/api/ask",
                json={"question": q, "ai_mode": "offline", "source_type": "dataset", "source_id": ds_id},
            )
            assert res.status_code == 200, f"HTTP failed for: {q}"
            body = res.json()
            assert body["guardrails"]["passed"] is True, f"Guardrail failed for: {q} -> {body['guardrails']}"
            assert check(body), f"Check failed for: {q} -> rows={body['rows']} sql={body['sql']} expl={body['explanation']}"
    finally:
        client.delete(f"/api/datasets/{ds_id}")


def test_total_rows_phrases_use_count_not_sum():
    from src.schema import Column, SchemaContext, Table
    mysql_schema = SchemaContext(
        tables=(
            Table(
                project="db_test",
                dataset="",
                name="user_details",
                columns=(
                    Column("user_id", "INT"),
                    Column("username", "VARCHAR"),
                    Column("status", "INT"),
                ),
            ),
        )
    )
    for q in ("how many total rows are there", "total rows", "total number of records"):
        res = parse_question_to_sql(q, mysql_schema, dialect="mysql")
        assert res["kind"] == "aggregate", f"Failed for {q}: {res}"
        assert "COUNT(*)" in res["sql"]
        assert "SUM(" not in res["sql"]

    by_status = parse_question_to_sql("total rows by status", mysql_schema, dialect="mysql")
    assert by_status["kind"] == "aggregate"
    assert "COUNT(*)" in by_status["sql"]
    assert "GROUP BY" in by_status["sql"]

    mongo_res = parse_question_to_sql("how many total documents", mysql_schema, dialect="mongodb")
    assert mongo_res["kind"] == "aggregate"
    assert '"$sum": 1' in mongo_res["sql"]


def test_auto_mode_uses_llm_for_unrestricted_mysql_source(monkeypatch):
    from types import SimpleNamespace
    from src import api_frontend
    from src.config import get_settings
    from src.schema import Column, SchemaContext, Table

    settings = get_settings()
    monkeypatch.setattr(settings, "datapilot_source_providers", {})
    monkeypatch.setattr(settings, "google_api_key", "fake-test-key")
    monkeypatch.setattr(api_frontend, "get_connection", lambda cid: {"conn_id": cid, "db_type": "mysql", "name": "sample"})
    schema = SchemaContext(
        tables=(
            Table(
                project="db_test",
                dataset="",
                name="user_details",
                columns=(Column("user_id", "INT"), Column("username", "VARCHAR")),
            ),
        )
    )
    monkeypatch.setattr(api_frontend, "connection_schema_context", lambda cid: (schema, "mysql"))
    monkeypatch.setattr(api_frontend, "execute_db_sql", lambda cid, sql, max_rows=500: [{"row_count": 42}])

    calls = []

    class FakeLLM:
        def invoke(self, msgs):
            calls.append(msgs)
            if len(calls) == 1:
                return SimpleNamespace(text="SELECT COUNT(*) AS row_count FROM user_details LIMIT 1")
            return SimpleNamespace(text="There are 42 total rows in user_details.")

    import src.graph as graph_mod
    monkeypatch.setattr(graph_mod, "_build_llm", lambda s: FakeLLM())

    res = client.post(
        "/api/ask",
        json={"question": "how many total rows are there", "ai_mode": "auto", "source_type": "database", "source_id": "db_test"},
    )
    assert res.status_code == 200
    body = res.json()
    assert len(calls) == 2
    assert body["route_taken"] == "db_mysql (llm)"
    assert body["rows"] == [{"row_count": 42}]

    # Explicit opt-out in DATAPILOT_SOURCE_PROVIDERS forces offline fallback with clear reason
    monkeypatch.setattr(settings, "datapilot_source_providers", {"db_test": []})
    res_off = client.post(
        "/api/ask",
        json={"question": "how many total rows are there", "ai_mode": "auto", "source_type": "database", "source_id": "db_test"},
    )
    assert res_off.status_code == 200
    off_body = res_off.json()
    assert off_body["route_taken"] == "db_mysql (offline)"
    assert off_body["rows"] == [{"row_count": 42}]
    sqlgen = next(s for s in off_body["stages"] if s["id"] == "sqlgen")
    assert sqlgen["status"] == "fallback"
    assert "DATAPILOT_SOURCE_PROVIDERS" in sqlgen["detail"]


def test_schema_metadata_questions_bypass_system_catalogs(monkeypatch):
    from src import api_frontend
    from src.config import get_settings
    from src.schema import Column, SchemaContext, Table

    settings = get_settings()
    monkeypatch.setattr(settings, "datapilot_source_providers", {})
    monkeypatch.setattr(settings, "google_api_key", "fake-test-key")
    monkeypatch.setattr(api_frontend, "get_connection", lambda cid: {"conn_id": cid, "db_type": "mysql", "name": "sample"})
    schema = SchemaContext(
        tables=(
            Table(
                project="db_test",
                dataset="",
                name="user_details",
                columns=(
                    Column("user_id", "INT"),
                    Column("username", "VARCHAR"),
                    Column("first_name", "VARCHAR"),
                    Column("last_name", "VARCHAR"),
                    Column("gender", "VARCHAR"),
                    Column("password", "VARCHAR"),
                    Column("status", "INT"),
                ),
            ),
        )
    )
    monkeypatch.setattr(api_frontend, "connection_schema_context", lambda cid: (schema, "mysql"))
    import src.graph as graph_mod
    monkeypatch.setattr(graph_mod, "_build_llm", lambda s: (_ for _ in ()).throw(AssertionError("LLM must not be called for pure metadata")))

    for mode in ("auto", "offline"):
        for q in ("how many total columns are there?", "column count", "list columns", "how many tables are there?"):
            res = client.post(
                "/api/ask",
                json={"question": q, "ai_mode": mode, "source_type": "database", "source_id": "db_test"},
            )
            assert res.status_code == 200, f"HTTP failed for ({mode}) {q}"
            body = res.json()
            assert body["guardrails"]["passed"] is True
            assert body["sql"] is None
            assert body["route_taken"] == "db_mysql (metadata)"
            if "tables" in q:
                assert body["rows"] == [{"position": 1, "table_name": "user_details", "column_count": 7}]
            else:
                assert len(body["rows"]) == 7
                assert "7 columns" in body["explanation"]

    # Ensure data queries like "show even columns" are NOT hijacked as metadata
    from src.offline_analyst import answer_schema_metadata
    assert answer_schema_metadata("please give me even columns", schema, dialect="mysql") is None
    assert answer_schema_metadata("show columns where status = 1", schema, dialect="mysql") is None


def test_distinct_data_types_metadata_and_real_data_type_column(monkeypatch):
    from types import SimpleNamespace
    from src import api_frontend
    from src.config import get_settings
    from src.offline_analyst import answer_schema_metadata
    from src.schema import Column, SchemaContext, Table

    settings = get_settings()
    monkeypatch.setattr(settings, "datapilot_source_providers", {})
    monkeypatch.setattr(settings, "google_api_key", "fake-test-key")
    monkeypatch.setattr(api_frontend, "get_connection", lambda cid: {"conn_id": cid, "db_type": "mysql", "name": "sample"})
    user_schema = SchemaContext(
        tables=(
            Table(
                project="db_test",
                dataset="",
                name="user_details",
                columns=(
                    Column("user_id", "INTEGER"),
                    Column("username", "VARCHAR(255)"),
                    Column("first_name", "VARCHAR(50)"),
                    Column("last_name", "VARCHAR(50)"),
                    Column("gender", "VARCHAR(10)"),
                    Column("password", "VARCHAR(50)"),
                    Column("status", "TINYINT"),
                ),
            ),
        )
    )
    monkeypatch.setattr(api_frontend, "connection_schema_context", lambda cid: (user_schema, "mysql"))
    import src.graph as graph_mod
    monkeypatch.setattr(graph_mod, "_build_llm", lambda s: (_ for _ in ()).throw(AssertionError("LLM must not be called for data-type metadata")))

    for mode in ("auto", "offline"):
        for q in (
            "how many type of data types are there in DATA_TYPE column",
            "total number data type in DATA_TYPE column",
            "how many distinct data types are there?",
        ):
            res = client.post(
                "/api/ask",
                json={"question": q, "ai_mode": mode, "source_type": "database", "source_id": "db_test"},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["guardrails"]["passed"] is True
            assert body["sql"] is None
            assert body["route_taken"] == "db_mysql (metadata)"
            assert len(body["rows"]) == 3
            assert "3 distinct base data type(s)" in body["explanation"]
            assert "5 distinct full type definition(s)" in body["explanation"]

    # If a table genuinely HAS a column named `data_type`, do NOT hijack it as metadata
    real_dt_schema = SchemaContext(
        tables=(Table("db_real", "", "events", (Column("id", "INT"), Column("data_type", "VARCHAR"))),)
    )
    assert answer_schema_metadata("how many distinct data types", real_dt_schema, dialect="mysql") is None

    # If the LLM responds UNAVAILABLE for a truly missing column, stop cleanly with 1 call (no retries/hallucination)
    calls = []

    class UnavailableLLM:
        def invoke(self, msgs):
            calls.append(msgs)
            return SimpleNamespace(text="UNAVAILABLE: Column 'salary' does not exist in user_details.")

    monkeypatch.setattr(graph_mod, "_build_llm", lambda s: UnavailableLLM())
    res_miss = client.post(
        "/api/ask",
        json={"question": "what is the average salary?", "ai_mode": "auto", "source_type": "database", "source_id": "db_test"},
    )
    assert res_miss.status_code == 200
    miss_body = res_miss.json()
    assert len(calls) == 1
    assert miss_body["sql"] is None
    assert miss_body["rows"] is None
    assert miss_body["guardrails"]["passed"] is True
    assert "salary" in miss_body["explanation"].lower()


def test_phase1_value_aliases_autogroup_grammar_and_pii_skip():
    from src.offline_analyst import sample_categorical_values
    from src.schema import Column, SchemaContext, Table

    schema = SchemaContext(
        tables=(
            Table(
                project="db_mysql",
                dataset="",
                name="user_details",
                columns=(
                    Column("user_id", "INTEGER"),
                    Column("username", "VARCHAR(255)"),
                    Column("first_name", "VARCHAR(50)"),
                    Column("last_name", "VARCHAR(50)"),
                    Column("gender", "VARCHAR(10)"),
                    Column("password", "VARCHAR(50)"),
                    Column("status", "TINYINT"),
                ),
            ),
        )
    )
    sampled_queries = []

    def fake_exec(sql):
        sampled_queries.append(sql)
        return [{"gender": "Female"}, {"gender": "Male"}]

    vals = sample_categorical_values(schema.tables[0], fake_exec, dialect="mysql")
    assert vals == {"gender": ["Female", "Male"]}
    assert all("password" not in q.lower() and "username" not in q.lower() for q in sampled_queries)

    # Alias value filter: "how many women" -> WHERE LOWER(gender) = 'female'
    f_res = parse_question_to_sql("how many women are there", schema, dialect="mysql", sample_values=vals)
    assert f_res["kind"] == "aggregate"
    assert "COUNT(*)" in f_res["sql"]
    assert "LOWER(`gender`) = 'female'" in f_res["sql"]

    # Value comparison: "how many males and females" -> GROUP BY gender
    cmp_res = parse_question_to_sql("how many males and females are there", schema, dialect="mysql", sample_values=vals)
    assert cmp_res["kind"] == "aggregate"
    assert "GROUP BY `gender`" in cmp_res["sql"]

    # Standalone distribution phrasing
    dist_res = parse_question_to_sql("distribution of gender", schema, dialect="mysql")
    assert dist_res["kind"] == "aggregate"
    assert "GROUP BY `gender`" in dist_res["sql"]

    # Text pattern rules: starts with / ends with / IN
    sw = parse_question_to_sql("users where username starts with ro", schema, dialect="mysql")
    assert "LIKE 'ro%'" in sw["sql"]
    ew = parse_question_to_sql("users where username ends with 8", schema, dialect="mysql")
    assert "LIKE '%8'" in ew["sql"]
    inf = parse_question_to_sql("users where gender in (Male, Female)", schema, dialect="mysql")
    assert "IN ('male', 'female')" in inf["sql"]

    # Relative date & year filters (MySQL + SQLite)
    ord_schema = SchemaContext(
        tables=(Table("db", "", "orders", (Column("id", "INT"), Column("amount", "FLOAT"), Column("order_date", "DATE"))),)
    )
    yr_mysql = parse_question_to_sql("total amount in 2026", ord_schema, dialect="mysql")
    assert "YEAR(`order_date`) = 2026" in yr_mysql["sql"]
    last_mysql = parse_question_to_sql("total amount in last 30 days", ord_schema, dialect="mysql")
    assert "DATE_SUB(CURRENT_DATE, INTERVAL 30 DAY)" in last_mysql["sql"]

    # MongoDB parity: filters, distinct, duplicates, missing
    import json
    m_flt = parse_question_to_sql("show orders where amount > 100", ord_schema, dialect="mongodb")
    assert json.loads(m_flt["sql"])["filter"] == {"amount": {"$gt": 100}}
    m_dist = parse_question_to_sql("unique order_date", ord_schema, dialect="mongodb")
    assert m_dist["kind"] == "distinct"
    m_dup = parse_question_to_sql("find duplicate amount", ord_schema, dialect="mongodb")
    assert m_dup["kind"] == "duplicates"
    m_miss = parse_question_to_sql("check missing values", ord_schema, dialect="mongodb")
    assert m_miss["kind"] == "data_quality"


def test_phase2_ambiguity_receipt_confidence_and_aliases(tmp_path, monkeypatch):
    import pytest
    from src import offline_aliases
    from src.schema import Column, SchemaContext, Table

    monkeypatch.setattr(offline_aliases, "ALIASES_PATH", tmp_path / "offline_aliases.json")

    schema = SchemaContext(
        tables=(
            Table(
                project="db_mysql",
                dataset="",
                name="user_details",
                columns=(
                    Column("user_id", "INTEGER"),
                    Column("username", "VARCHAR(255)"),
                    Column("first_name", "VARCHAR(50)"),
                    Column("last_name", "VARCHAR(50)"),
                    Column("gender", "VARCHAR(10)"),
                    Column("status", "TINYINT"),
                ),
            ),
        )
    )

    # 1. Ambiguous column reference returns clarification instead of guessing
    amb = parse_question_to_sql("sort by name", schema, dialect="mysql")
    assert amb["kind"] == "clarification"
    assert amb["sql"] is None
    assert "first_name" in amb["explanation"] and "last_name" in amb["explanation"]

    # 2. Exact confidence calibration on "how many total rows are there" + receipt
    cnt = parse_question_to_sql("how many total rows are there", schema, dialect="mysql")
    assert cnt["confidence"] >= 0.9
    assert cnt["receipt"]["table"] == "user_details"
    assert cnt["receipt"]["operation"] == "aggregate"
    assert cnt["receipt"]["unmatched"] == []

    # 3. User-approved per-source alias dictionary (and strict SQL-injection rejection)
    saved = offline_aliases.set_source_aliases("db_mysql_test", {"active": "status = 1", "inactive": "status = 0"})
    assert saved == {"active": "status = 1", "inactive": "status = 0"}
    with pytest.raises(ValueError):
        offline_aliases.set_source_aliases("db_mysql_test", {"bad": "1 = 1; DROP TABLE user_details"})

    aliased = parse_question_to_sql(
        "how many active users", schema, dialect="mysql", aliases=offline_aliases.get_source_aliases("db_mysql_test")
    )
    assert aliased["kind"] == "aggregate"
    assert "`status` = 1" in aliased["sql"]
    assert aliased["receipt"]["filters"] == ["`status` = 1"]

    # 4. Alias API round-trip
    put_res = client.put("/api/offline/aliases/db_api_test", json={"aliases": {"active": "status = 1"}})
    assert put_res.status_code == 200
    assert client.get("/api/offline/aliases/db_api_test").json()["aliases"] == {"active": "status = 1"}
    bad_res = client.put("/api/offline/aliases/db_api_test", json={"aliases": {"x": "status = 1 OR 1=1"}})
    assert bad_res.status_code == 400


def test_multi_turn_follow_up_and_pinned_insights(tmp_path, monkeypatch, isolated_datasets):
    from src import pinned_insights

    monkeypatch.setattr(pinned_insights, "PINS_PATH", tmp_path / "pinned_insights.json")

    csv_bytes = (
        b"name,brand,category,price\n"
        b"Shirt,Acme,Clothing,40\n"
        b"Shoe,Nike,Footwear,120\n"
        b"Hat,Acme,Clothing,25\n"
        b"Jacket,North,Clothing,200\n"
    )
    up = client.post("/api/datasets/upload", files={"file": ("pin_test.csv", csv_bytes, "text/csv")})
    assert up.status_code == 200
    ds_id = up.json()["dataset"]["dataset_id"]

    try:
        # 1. Initial offline query
        r1 = client.post("/api/ask", json={
            "question": "total price by brand",
            "ai_mode": "offline",
            "source_type": "dataset",
            "source_id": ds_id,
        }).json()
        assert r1["guardrails"]["passed"] is True
        assert len(r1["rows"]) == 3

        # 2. Multi-turn offline follow-up: "now top 2"
        r2 = client.post("/api/ask", json={
            "question": "now top 2",
            "previous_question": "total price by brand",
            "previous_sql": r1["sql"],
            "ai_mode": "offline",
            "source_type": "dataset",
            "source_id": ds_id,
        }).json()
        assert r2["guardrails"]["passed"] is True
        assert len(r2["rows"]) == 2

        # 3. Pin insight, list, re-run live, reject non-SELECT, and delete
        pin_res = client.post("/api/pins", json={
            "title": "Price by brand",
            "question": "total price by brand",
            "sql": r1["sql"],
            "source_type": "dataset",
            "source_id": ds_id,
            "source_name": "pin_test.csv",
        })
        assert pin_res.status_code == 200
        pin_id = pin_res.json()["pin"]["pin_id"]

        listed = client.get(f"/api/pins?source_id={ds_id}").json()["pins"]
        assert len(listed) == 1 and listed[0]["pin_id"] == pin_id

        rerun = client.post(f"/api/pins/{pin_id}/run")
        assert rerun.status_code == 200
        assert rerun.json()["row_count"] == 3

        bad_pin = client.post("/api/pins", json={
            "title": "Bad",
            "sql": "DROP TABLE pin_test",
            "source_type": "dataset",
            "source_id": ds_id,
        })
        assert bad_pin.status_code == 400

        del_res = client.delete(f"/api/pins/{pin_id}")
        assert del_res.status_code == 200
        assert client.get(f"/api/pins?source_id={ds_id}").json()["pins"] == []
    finally:
        client.delete(f"/api/datasets/{ds_id}")
