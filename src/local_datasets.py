"""Local dataset ingestion, introspection, AST guardrails, and read-only SQLite execution.

Lets users upload CSV, TSV, Excel (.xlsx/.xlsm), JSON/JSONL, .sql dumps, or
SQLite database files (.db/.sqlite/.sqlite3) directly from the React frontend,
converting each upload into a local SQLite database under data/user_datasets/
and enforcing the same AST-level safety rules (SELECT-only, table allowlist,
strict column validation, explicit LIMIT, bounded retries) used on BigQuery.
"""

from __future__ import annotations

import json
from src.registry import registry_lock, write_registry
import logging
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import sqlglot
from sqlglot import exp

from src.models import GuardrailReport
from src.schema import Column, SchemaContext, Table

log = logging.getLogger(__name__)

DATASETS_DIR = Path(__file__).resolve().parents[1] / "data" / "user_datasets"
REGISTRY_PATH = DATASETS_DIR / "registry.json"

SUPPORTED_EXTENSIONS = {
    ".csv",
    ".tsv",
    ".xlsx",
    ".xlsm",
    ".json",
    ".jsonl",
    ".sql",
    ".db",
    ".sqlite",
    ".sqlite3",
}

_SQLITE_MAGIC = b"SQLite format 3\x00"

_DML_DDL_TYPES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Grant,
    exp.Command,
    exp.Export,
    exp.Pragma,
)


class DatasetUploadError(Exception):
    """Raised when an uploaded file cannot be parsed or safely loaded."""


@dataclass(frozen=True)
class DatasetInfo:
    dataset_id: str
    name: str
    filename: str
    source_type: str
    created_at: float
    db_path: str
    tables: list[dict[str, Any]]
    total_rows: int


def _ensure_dir() -> None:
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)


def _load_registry() -> dict[str, dict[str, Any]]:
    _ensure_dir()
    if not REGISTRY_PATH.exists():
        return {}
    try:
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DatasetUploadError("Cannot read the dataset registry.") from exc


def _save_registry(reg: dict[str, dict[str, Any]]) -> None:
    _ensure_dir()
    write_registry(REGISTRY_PATH, reg)


def _sanitize_ident(raw: str, fallback: str = "table") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", str(raw).strip()).strip("_").lower()
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    if cleaned.startswith("sqlite_"):
        cleaned = f"user_{cleaned}"
    return cleaned[:60]


def _dedupe_columns(cols: list[Any]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for idx, raw in enumerate(cols):
        base = _sanitize_ident(str(raw), fallback=f"col_{idx + 1}")
        count = seen.get(base, 0) + 1
        seen[base] = count
        out.append(base if count == 1 else f"{base}_{count}")
    return out


def _clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = _dedupe_columns(list(df.columns))
    # Convert datetime/Timestamp/complex objects cleanly for SQLite storage
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = df[col].dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def _introspect_sqlite(db_path: Path, dataset_id: str) -> tuple[SchemaContext, list[dict[str, Any]], int]:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        table_names = [row[0] for row in cur.fetchall()]
        if not table_names:
            raise DatasetUploadError("Database contains no user tables.")

        tables: list[Table] = []
        summary: list[dict[str, Any]] = []
        total_rows = 0

        for tname in table_names:
            safe_q = tname.replace('"', '""')
            info_rows = conn.execute(f'PRAGMA table_info("{safe_q}")').fetchall()
            cols = tuple(
                Column(
                    name=r[1],
                    type=(r[2] or "TEXT").upper(),
                    mode="REQUIRED" if r[3] else "NULLABLE",
                )
                for r in info_rows
            )
            cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{safe_q}"').fetchone()[0])
            total_rows += cnt
            tables.append(
                Table(
                    project="local",
                    dataset=dataset_id,
                    name=tname,
                    columns=cols,
                    num_rows=cnt,
                )
            )
            summary.append({
                "name": tname,
                "row_count": cnt,
                "column_count": len(cols),
                "columns": [{"name": c.name, "type": c.type} for c in cols],
            })

        return SchemaContext(tables=tuple(tables), strategy="full"), summary, total_rows
    finally:
        conn.close()


def _execute_safe_sql_dump(sql_text: str, db_path: Path) -> None:
    """Load a .sql dump file into a fresh SQLite DB, blocking unsafe pragmas/attaches."""
    try:
        parsed = [stmt for stmt in sqlglot.parse(sql_text, read="sqlite", error_level=sqlglot.ErrorLevel.RAISE)
                  if stmt is not None]
    except Exception as exc:
        raise DatasetUploadError("SQL dump could not be validated.") from exc
    if not parsed:
        raise DatasetUploadError("SQL dump contains no statements.")
    statements = []
    for stmt in parsed:
        create_table = (isinstance(stmt, exp.Create) and stmt.kind == "TABLE"
                        and isinstance(stmt.this, exp.Schema) and stmt.expression is None)
        literal_insert = isinstance(stmt, exp.Insert) and isinstance(stmt.expression, exp.Values)
        if not (create_table or literal_insert or isinstance(stmt, (exp.Transaction, exp.Commit))):
            raise DatasetUploadError("Only table definitions and literal data inserts are supported.")
        if stmt.find(exp.Select, exp.Func, exp.Command):
            raise DatasetUploadError("Expressions in SQL dumps are unsupported.")
        statements.append(stmt.sql(dialect="sqlite", comments=False))

    conn = sqlite3.connect(str(db_path))
    try:
        allowed = {sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_INSERT,
                   sqlite3.SQLITE_READ, sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SELECT}
        def authorize(action, table, column, database, trigger):
            if action == sqlite3.SQLITE_UPDATE and table == "sqlite_master":
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_OK if action in allowed and database in {None, "main"} else sqlite3.SQLITE_DENY
        conn.set_authorizer(authorize)
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    except sqlite3.Error as exc:
        raise DatasetUploadError(f"Failed to execute .sql script in SQLite: {exc}") from exc
    finally:
        conn.close()


def ingest_uploaded_file(filename: str, content: bytes, display_name: str | None = None) -> dict[str, Any]:
    """Parse an uploaded file and persist it as a queryable local SQLite dataset."""
    if not content:
        raise DatasetUploadError("Uploaded file is empty.")

    path = Path(filename)
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DatasetUploadError(
            f"Unsupported file type '{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )

    _ensure_dir()
    dataset_id = f"ds_{uuid.uuid4().hex[:10]}"
    db_path = DATASETS_DIR / f"{dataset_id}.db"
    stem = _sanitize_ident(path.stem, fallback="dataset")
    label = (display_name or path.name).strip()

    try:
        if ext in (".db", ".sqlite", ".sqlite3"):
            if not content.startswith(_SQLITE_MAGIC):
                raise DatasetUploadError("File does not have a valid SQLite 3 header.")
            db_path.write_bytes(content)
            source_type = "sqlite"

        elif ext == ".sql":
            try:
                sql_text = content.decode("utf-8")
            except UnicodeDecodeError:
                sql_text = content.decode("latin-1")
            _execute_safe_sql_dump(sql_text, db_path)
            source_type = "sql"

        elif ext in (".csv", ".tsv"):
            sep = "\t" if ext == ".tsv" else ","
            import io

            df = pd.read_csv(io.BytesIO(content), sep=sep)
            if df.empty and len(df.columns) == 0:
                raise DatasetUploadError("CSV/TSV file has no columns.")
            df = _clean_dataframe(df)
            conn = sqlite3.connect(str(db_path))
            try:
                df.to_sql(stem, conn, if_exists="replace", index=False)
                conn.commit()
            finally:
                conn.close()
            source_type = ext.lstrip(".")

        elif ext in (".xlsx", ".xlsm"):
            import io

            sheets: dict[str, pd.DataFrame] = pd.read_excel(
                io.BytesIO(content), sheet_name=None, engine="openpyxl"
            )
            if not sheets:
                raise DatasetUploadError("Excel workbook contains no sheets.")
            conn = sqlite3.connect(str(db_path))
            try:
                used_names: set[str] = set()
                for sheet_name, df in sheets.items():
                    if df.empty and len(df.columns) == 0:
                        continue
                    tname = _sanitize_ident(sheet_name, fallback="sheet")
                    while tname in used_names:
                        tname = f"{tname}_2"
                    used_names.add(tname)
                    _clean_dataframe(df).to_sql(tname, conn, if_exists="replace", index=False)
                if not used_names:
                    raise DatasetUploadError("All worksheets in Excel file were empty.")
                conn.commit()
            finally:
                conn.close()
            source_type = "xlsx"

        elif ext in (".json", ".jsonl"):
            import io

            df = pd.read_json(io.BytesIO(content), lines=(ext == ".jsonl"))
            if df.empty and len(df.columns) == 0:
                raise DatasetUploadError("JSON file produced no tabular columns.")
            df = _clean_dataframe(df)
            conn = sqlite3.connect(str(db_path))
            try:
                df.to_sql(stem, conn, if_exists="replace", index=False)
                conn.commit()
            finally:
                conn.close()
            source_type = ext.lstrip(".")

        else:
            raise DatasetUploadError(f"Unhandled extension: {ext}")

        _, tables_summary, total_rows = _introspect_sqlite(db_path, dataset_id)
    except Exception:
        if db_path.exists():
            db_path.unlink(missing_ok=True)
        raise

    record = {
        "dataset_id": dataset_id,
        "name": label,
        "filename": path.name,
        "source_type": source_type,
        "created_at": time.time(),
        "db_path": str(db_path),
        "tables": tables_summary,
        "total_rows": total_rows,
    }
    with registry_lock(REGISTRY_PATH):
        reg = _load_registry()
        reg[dataset_id] = record
        _save_registry(reg)
    return record


def list_datasets() -> list[dict[str, Any]]:
    reg = _load_registry()
    valid: list[dict[str, Any]] = []
    for ds_id, item in reg.items():
        if Path(item["db_path"]).exists():
            valid.append(item)
    valid.sort(key=lambda d: d.get("created_at", 0), reverse=True)
    return valid


def get_dataset(dataset_id: str) -> dict[str, Any] | None:
    reg = _load_registry()
    item = reg.get(dataset_id)
    if not item or not Path(item["db_path"]).exists():
        return None
    return item


def delete_dataset(dataset_id: str) -> bool:
    with registry_lock(REGISTRY_PATH):
        reg = _load_registry()
        item = reg.pop(dataset_id, None)
        if not item:
            return False
        _save_registry(reg)
    db_path = Path(item["db_path"])
    if db_path.exists():
        db_path.unlink(missing_ok=True)
    return True


def preview_dataset_table(dataset_id: str, table_name: str, limit: int = 25) -> list[dict[str, Any]]:
    item = get_dataset(dataset_id)
    if not item:
        raise FileNotFoundError(f"Dataset '{dataset_id}' not found.")
    allowed = {t["name"] for t in item["tables"]}
    if table_name not in allowed:
        raise ValueError(f"Table '{table_name}' not in dataset '{dataset_id}'.")

    safe_q = table_name.replace('"', '""')
    db_path = Path(item["db_path"])
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(f'SELECT * FROM "{safe_q}" LIMIT ?', (min(limit, 100),)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_dataset_schema_context(dataset_id: str) -> SchemaContext:
    item = get_dataset(dataset_id)
    if not item:
        raise FileNotFoundError(f"Dataset '{dataset_id}' not found.")
    schema, _, _ = _introspect_sqlite(Path(item["db_path"]), dataset_id)
    return schema


# ---------------------------------------------------------------------------
# AST Guardrails + Read-only SQLite Execution
# ---------------------------------------------------------------------------


def check_local_sql(sql: str, schema: SchemaContext, max_rows: int = 500) -> GuardrailReport:
    """Run the 4 static AST safety checks against a local SQLite dataset."""
    checks_run = [
        "single_statement_select_only",
        "table_allowlist",
        "column_validation",
        "row_limit",
    ]
    violations: list[str] = []

    try:
        statements = [s for s in sqlglot.parse(sql, dialect="sqlite") if s is not None]
    except Exception as exc:  # noqa: BLE001
        return GuardrailReport(
            passed=False,
            checks_run=checks_run,
            violations=[f"SQL did not parse: {exc}"],
        )

    if len(statements) == 0:
        return GuardrailReport(passed=False, checks_run=checks_run, violations=["No SQL statement found."])
    if len(statements) > 1:
        return GuardrailReport(
            passed=False,
            checks_run=checks_run,
            violations=[f"Multiple statements are not allowed ({len(statements)} found)."],
        )

    tree = statements[0]
    if not isinstance(tree, exp.Select):
        return GuardrailReport(
            passed=False,
            checks_run=checks_run,
            violations=[f"Only SELECT statements are allowed; got {type(tree).__name__}."],
        )

    offenders = list(tree.find_all(*_DML_DDL_TYPES))
    if offenders:
        kinds = sorted({type(n).__name__ for n in offenders})
        return GuardrailReport(
            passed=False,
            checks_run=checks_run,
            violations=[f"Disallowed DML/DDL inside query: {', '.join(kinds)}."],
        )

    # Check 2: Table allowlist (and block sqlite_master / sqlite_schema)
    cte_names = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}
    allowed_tables = {t.name.lower(): t for t in schema.tables}
    alias_to_table: dict[str, Table] = {}
    referenced_tables: list[Table] = []

    for tbl in tree.find_all(exp.Table):
        tname = (tbl.name or "").lower()
        if not tname or tname in cte_names:
            continue
        if tname.startswith("sqlite_"):
            violations.append(f"System metadata table '{tbl.name}' is not permitted.")
            continue
        if tname not in allowed_tables:
            violations.append(
                f"Table '{tbl.name}' is not in this dataset. Allowed: {sorted(t.name for t in schema.tables)}"
            )
            continue
        t_obj = allowed_tables[tname]
        referenced_tables.append(t_obj)
        alias = (tbl.alias_or_name or tbl.name).lower()
        alias_to_table[alias] = t_obj
        alias_to_table[tname] = t_obj

    # Check 3: Column validation
    select_aliases = {
        a.alias.lower() for a in tree.find_all(exp.Alias) if a.alias
    }
    has_cte = bool(cte_names)
    in_scope_cols = {c.name.lower() for t in referenced_tables for c in t.columns}
    for col in tree.find_all(exp.Column):
        cname = col.name.lower()
        if cname == "*" or not cname:
            continue
        # Ignore references to SELECT/CTE aliases in ORDER BY / GROUP BY / HAVING / outer CTE WHERE
        if cname in select_aliases and (has_cte or col.find_ancestor(exp.Order, exp.Group, exp.Having)):
            continue
        tref = (col.table or "").lower()
        if tref:
            if tref in cte_names:
                continue
            target_t = alias_to_table.get(tref)
            if target_t and cname not in {c.name.lower() for c in target_t.columns}:
                violations.append(f"Column '{col.table}.{col.name}' does not exist on table '{target_t.name}'.")
        elif referenced_tables and cname not in in_scope_cols:
            violations.append(f"Column '{col.name}' does not exist on any referenced table.")

    # Check 4: Row limit
    limit_node = tree.args.get("limit")
    if limit_node is None:
        violations.append(f"Query must include an explicit LIMIT clause (max {max_rows}).")
    else:
        lim_expr = limit_node.expression
        if isinstance(lim_expr, exp.Literal) and lim_expr.is_int:
            val = int(lim_expr.this)
            if val > max_rows:
                violations.append(f"LIMIT {val} exceeds maximum allowed row cap ({max_rows}).")
            elif val <= 0:
                violations.append("LIMIT must be a positive integer.")

    return GuardrailReport(
        passed=not violations,
        checks_run=checks_run,
        violations=violations,
        estimated_bytes_scanned=0,
    )


def execute_local_sql(dataset_id: str, sql: str, max_rows: int = 500) -> list[dict[str, Any]]:
    item = get_dataset(dataset_id)
    if not item:
        raise FileNotFoundError(f"Dataset '{dataset_id}' not found.")
    db_path = Path(item["db_path"])
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only = ON")
        rows = conn.execute(sql).fetchmany(max_rows)
        return [dict(r) for r in rows]
    finally:
        conn.close()
