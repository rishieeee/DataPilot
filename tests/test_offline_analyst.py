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
