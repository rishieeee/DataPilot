"""Test fixtures.

Schema comes from a snapshot of REAL BigQuery introspection
(tests/schema_snapshot.json) so tests run offline but validate against
genuine column names -- including GA's four-level nested paths.
Regenerate with: python -m tools.snapshot_schema
"""

import json
from pathlib import Path

import pytest

from src.schema import Column, SchemaContext, Table

SNAPSHOT = Path(__file__).parent / "schema_snapshot.json"


@pytest.fixture(scope="session")
def schema() -> SchemaContext:
    raw = json.loads(SNAPSHOT.read_text())
    tables = tuple(
        Table(
            project=t["project"], dataset=t["dataset"], name=t["name"],
            num_rows=t["num_rows"],
            columns=tuple(Column(**c) for c in t["columns"]),
        )
        for t in raw["tables"]
    )
    return SchemaContext(tables=tables)


@pytest.fixture(autouse=True)
def test_owner_key(monkeypatch):
    monkeypatch.setattr("src.access.owner_key", lambda: "unit-test-owner")


@pytest.fixture(autouse=True)
def prevent_live_bigquery(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("A unit test attempted to construct a live BigQuery client")
    monkeypatch.setattr("google.cloud.bigquery.Client", blocked)


@pytest.fixture
def isolated_datasets(tmp_path, monkeypatch):
    from src import local_datasets
    target = tmp_path / "uploads"
    monkeypatch.setattr(local_datasets, "DATASETS_DIR", target)
    monkeypatch.setattr(local_datasets, "REGISTRY_PATH", target / "registry.json")


@pytest.fixture(autouse=True)
def prevent_live_provider(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("A unit test attempted to contact a live LLM provider")
    monkeypatch.setattr("src.llm_fallback.FallbackLLM._invoke_provider", blocked)
