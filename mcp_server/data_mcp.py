"""Dedicated Read-Only MCP Server for uploaded datasets and connected SQL databases.

Kept separate from mcp_server/server.py (which stays strictly 1-tool for
semantic_model.yaml compliance) so external AI tools or this app's own MCP
client can query massive SQL Server, MySQL, PostgreSQL, SQLite, and uploaded
CSV/Excel sources cleanly over MCP without loading datasets into memory.

Run standalone via stdio:
    python -m mcp_server.data_mcp
"""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from src.config import get_settings
from src.db_connectors import (
    DbConnectionError,
    check_db_sql,
    connection_schema_context,
    execute_db_sql,
    list_connections,
)
from src.local_datasets import (
    check_local_sql,
    execute_local_sql,
    get_dataset_schema_context,
    list_datasets,
)
from src.offline_analyst import compute_table_insights

data_mcp = FastMCP(
    name="data-analyst-sources-bridge",
    instructions=(
        "Read-only MCP bridge over uploaded datasets (CSV, Excel, SQLite) and "
        "connected databases (SQL Server, MySQL, PostgreSQL). Call list_data_sources "
        "first, then describe_source_schema, then execute_read_only_sql."
    ),
)


@data_mcp.tool
def list_data_sources() -> dict[str, Any]:
    """List all uploaded local datasets and connected SQL databases."""
    return {
        "uploaded_datasets": [
            {
                "source_type": "dataset",
                "source_id": d["dataset_id"],
                "name": d["name"],
                "tables": [t["name"] for t in d["tables"]],
                "total_rows": d["total_rows"],
            }
            for d in list_datasets()
        ],
        "connected_databases": [
            {
                "source_type": "database",
                "source_id": c["conn_id"],
                "name": c["name"],
                "db_type": c["db_type"],
                "tables": [t["name"] for t in c.get("tables", [])],
            }
            for c in list_connections()
        ],
    }


@data_mcp.tool
def describe_source_schema(source_type: str, source_id: str) -> dict[str, Any]:
    """Return all tables and columns for a dataset or connected database."""
    try:
        if source_type == "dataset":
            schema = get_dataset_schema_context(source_id)
            dialect = "sqlite"
        elif source_type == "database":
            schema, dialect = connection_schema_context(source_id)
        else:
            raise ToolError(f"Unknown source_type '{source_type}'. Use 'dataset' or 'database'.")
    except (FileNotFoundError, DbConnectionError) as exc:
        raise ToolError(str(exc)) from exc

    return {
        "source_type": source_type,
        "source_id": source_id,
        "dialect": dialect,
        "tables": [
            {
                "name": t.name,
                "num_rows": t.num_rows,
                "columns": [{"name": c.name, "type": c.type} for c in t.columns],
            }
            for t in schema.tables
        ],
    }


@data_mcp.tool
def execute_read_only_sql(source_type: str, source_id: str, sql: str) -> dict[str, Any]:
    """Execute a guardrailed read-only SELECT query (max 500 rows)."""
    max_rows = get_settings().max_rows
    try:
        if source_type == "dataset":
            schema = get_dataset_schema_context(source_id)
            report = check_local_sql(sql, schema, max_rows=max_rows)
            if not report.passed:
                raise ToolError(f"Blocked by guardrails: {'; '.join(report.violations)}")
            rows = execute_local_sql(source_id, sql, max_rows=max_rows)
        elif source_type == "database":
            schema, dialect = connection_schema_context(source_id)
            report = check_db_sql(sql, schema, dialect=dialect, max_rows=max_rows)
            if not report.passed:
                raise ToolError(f"Blocked by guardrails: {'; '.join(report.violations)}")
            rows = execute_db_sql(source_id, sql, max_rows=max_rows)
        else:
            raise ToolError(f"Unknown source_type '{source_type}'.")
    except (FileNotFoundError, DbConnectionError) as exc:
        raise ToolError(str(exc)) from exc

    return {"row_count": len(rows), "rows": rows}


@data_mcp.tool
def get_table_insights(source_type: str, source_id: str, table_name: str) -> dict[str, Any]:
    """Compute SQL-pushed statistical insights for a table without loading it into memory."""
    try:
        if source_type == "dataset":
            schema = get_dataset_schema_context(source_id)
            dialect = "sqlite"
            exec_fn = lambda q: execute_local_sql(source_id, q, max_rows=50)
        elif source_type == "database":
            schema, dialect = connection_schema_context(source_id)
            exec_fn = lambda q: execute_db_sql(source_id, q, max_rows=50)
        else:
            raise ToolError(f"Unknown source_type '{source_type}'.")
    except (FileNotFoundError, DbConnectionError) as exc:
        raise ToolError(str(exc)) from exc

    table = next((t for t in schema.tables if t.name.lower() == table_name.lower()), None)
    if not table:
        raise ToolError(f"Table '{table_name}' not found.")
    return compute_table_insights(table, exec_fn, dialect=dialect)


if __name__ == "__main__":
    data_mcp.run()
