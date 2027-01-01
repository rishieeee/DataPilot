"""External database connectors (MongoDB, SQL Server, MySQL, MariaDB, PostgreSQL,
Oracle, DuckDB, Snowflake, ClickHouse, Redshift, SQLite, and custom SQLAlchemy URLs).

Uses lazy schema/collection introspection (safe for massive databases — never loads
full tables/collections into Python memory), and enforces read-only AST/pipeline
guardrails before executing queries.
"""

from __future__ import annotations

import json
from src.registry import registry_lock, write_registry
from itertools import islice
import logging
import time
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from cryptography.fernet import Fernet, InvalidToken
import sqlglot
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL
from sqlglot import exp

from src.config import get_settings
from src.models import GuardrailReport
from src.schema import Column, SchemaContext, Table

log = logging.getLogger(__name__)

CONNECTIONS_PATH = Path(__file__).resolve().parents[1] / "data" / "db_connections.json"

DIALECT_MAP = {
    "mongodb": "mongodb",
    "mongo": "mongodb",
    "sqlserver": "tsql",
    "mssql": "tsql",
    "mysql": "mysql",
    "mariadb": "mysql",
    "postgres": "postgres",
    "postgresql": "postgres",
    "cockroachdb": "postgres",
    "redshift": "redshift",
    "oracle": "oracle",
    "duckdb": "duckdb",
    "snowflake": "snowflake",
    "clickhouse": "clickhouse",
    "sqlite": "sqlite",
    "other": "postgres",
}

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
    exp.Into,
    exp.Export,
    exp.Pragma,
)


class DbConnectionError(Exception):
    """Raised when connecting, introspecting, or querying an external DB fails."""


def _sanitize_db_error(prefix: str, exc: Exception) -> str:
    """Return a helpful error code/hint without ever leaking passwords or URIs."""
    raw = str(getattr(exc, "orig", exc) or "")
    lower = raw.lower()
    if "1045" in raw or "access denied" in lower or "password authentication failed" in lower or "authentication failed" in lower:
        return f"{prefix} (Authentication failed — check username and password)."
    if "1049" in raw or "unknown database" in lower or ("database" in lower and "does not exist" in lower):
        return f"{prefix} (Unknown database — check the exact Database Name)."
    if "2003" in raw or "connection refused" in lower or "can't connect to mysql" in lower or "timed out" in lower or "server selection timeout" in lower:
        return f"{prefix} (Cannot reach server — check Host, Port, and that the DB service is running)."
    if "2005" in raw or "unknown host" in lower or "name or service not known" in lower or "getaddrinfo failed" in lower:
        return f"{prefix} (Unknown host — check the Host address)."
    if "no module named" in lower:
        return f"{prefix} (Required Python database driver is not installed)."
    return f"{prefix} ({type(exc).__name__})."


def _cipher() -> Fernet:
    try:
        return Fernet(get_settings().datapilot_registry_key.strip().encode())
    except (ValueError, TypeError) as exc:
        raise DbConnectionError("Configure a valid DATAPILOT_REGISTRY_KEY to save or open credentials.") from exc


def _load_all() -> dict[str, dict[str, Any]]:
    if not CONNECTIONS_PATH.exists():
        return {}
    try:
        data = json.loads(CONNECTIONS_PATH.read_text(encoding="utf-8"))
        for conn_id, item in data.items():
            sealed = item.pop("encrypted_credentials", None)
            if sealed is not None:
                payload = json.loads(_cipher().decrypt(sealed.encode()))
                if payload["conn_id"] != conn_id:
                    raise InvalidToken
                for field in ("password", "connection_url"):
                    item[field] = payload[field]
        return data
    except (OSError, ValueError, InvalidToken, KeyError, AttributeError, TypeError) as exc:
        raise DbConnectionError("Cannot read the database registry. Check its integrity and key.") from exc


def _save_all(data: dict[str, dict[str, Any]]) -> None:
    records = {}
    for conn_id, cfg in data.items():
        record = cfg.copy()
        credentials = {field: record.pop(field, "") for field in ("password", "connection_url")}
        if any(credentials.values()):
            payload = json.dumps(dict(credentials, conn_id=conn_id)).encode()
            record["encrypted_credentials"] = _cipher().encrypt(payload).decode()
        records[conn_id] = record

    write_registry(CONNECTIONS_PATH, records)


def migrate_credentials() -> None:
    """Explicitly seal any legacy plaintext records using the configured key."""
    if CONNECTIONS_PATH.exists():
        with registry_lock(CONNECTIONS_PATH):
            _cipher()
            _save_all(_load_all())


def _mask_connection(item: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in item.items() if k not in ("password", "connection_url", "encrypted_credentials")}
    out["has_password"] = bool(item.get("password"))
    out["has_custom_url"] = bool(item.get("connection_url"))
    return out


# ---------------------------------------------------------------------------
# MongoDB Connector (pymongo)
# ---------------------------------------------------------------------------


def _build_mongo_uri(cfg: dict[str, Any]) -> str:
    if cfg.get("connection_url"):
        return cfg["connection_url"]
    host = cfg.get("host") or "localhost"
    port = int(cfg.get("port") or 27017)
    user = cfg.get("username") or ""
    password = cfg.get("password") or ""
    db_name = cfg.get("database") or "admin"
    if user:
        creds = f"{quote_plus(user)}:{quote_plus(password)}@"
        return f"mongodb://{creds}{host}:{port}/{quote_plus(db_name)}?authSource=admin"
    return f"mongodb://{host}:{port}/{quote_plus(db_name)}"


def _infer_mongo_type(val: Any) -> str:
    if isinstance(val, bool):
        return "BOOLEAN"
    if isinstance(val, int):
        return "INT"
    if isinstance(val, float):
        return "FLOAT"
    if isinstance(val, (datetime, date)):
        return "DATETIME"
    if isinstance(val, list):
        return "ARRAY"
    if isinstance(val, dict):
        return "OBJECT"
    return "TEXT"


def _json_safe_value(val: Any) -> Any:
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, list):
        return [_json_safe_value(x) for x in val[:25]]
    if isinstance(val, dict):
        return {str(k): _json_safe_value(v) for k, v in val.items()}
    return str(val)


def _introspect_mongodb(cfg: dict[str, Any], max_collections: int = 150) -> list[dict[str, Any]]:
    from pymongo import MongoClient

    uri = _build_mongo_uri(cfg)
    db_name = cfg.get("database")
    client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    try:
        client.admin.command("ping")
        if db_name:
            db = client[db_name]
        else:
            db = client.get_default_database()
        coll_names = [
            c for c in db.list_collection_names() if not c.startswith("system.")
        ][:max_collections]

        tables_out: list[dict[str, Any]] = []
        for cname in coll_names:
            coll = db[cname]
            sample_docs = list(coll.find({}, limit=25))
            field_types: dict[str, str] = {}
            for doc in sample_docs:
                for k, v in doc.items():
                    if k not in field_types and v is not None:
                        field_types[str(k)] = _infer_mongo_type(v)
            if not field_types:
                field_types["_id"] = "TEXT"
            est_count = None
            try:
                est_count = int(coll.estimated_document_count())
            except Exception:  # noqa: BLE001
                pass
            tables_out.append({
                "name": cname,
                "schema": db.name,
                "row_count": est_count,
                "column_count": len(field_types),
                "columns": [
                    {"name": fname, "type": ftype, "nullable": True}
                    for fname, ftype in field_types.items()
                ],
            })
        return tables_out
    except Exception as exc:  # noqa: BLE001
        raise DbConnectionError(_sanitize_db_error("MongoDB connection/introspection failed", exc)) from exc
    finally:
        client.close()


def check_mongo_query(query_str: str, schema: SchemaContext, max_rows: int = 500) -> GuardrailReport:
    """Validate a read-only MongoDB query/aggregation JSON specification."""
    checks_run = ["mongo_json_parse", "collection_allowlist", "read_only_pipeline", "row_limit"]
    violations: list[str] = []

    try:
        spec = json.loads(query_str)
    except Exception as exc:  # noqa: BLE001
        return GuardrailReport(passed=False, checks_run=checks_run, violations=[f"Invalid MongoDB JSON query: {exc}"])

    if not isinstance(spec, dict) or not spec.get("collection"):
        return GuardrailReport(
            passed=False,
            checks_run=checks_run,
            violations=['MongoDB query JSON must be an object with a "collection" field (and optional "pipeline" or "filter").'],
        )

    allowed = {t.name for t in schema.tables}
    if allowed and spec["collection"] not in allowed:
        violations.append(f"Collection '{spec['collection']}' is not in this MongoDB database.")

    pipeline = spec.get("pipeline")
    if pipeline is not None:
        if not isinstance(pipeline, list):
            violations.append('"pipeline" must be a JSON array of aggregation stages.')
        else:
            for idx, stage in enumerate(pipeline):
                if not isinstance(stage, dict):
                    violations.append(f"Pipeline stage {idx} must be an object.")
                    continue
                for op in stage.keys():
                    if op in ("$out", "$merge"):
                        violations.append(f"Write stage '{op}' is prohibited in read-only mode.")
                    if op == "$limit" and (type(stage[op]) is not int or not 1 <= stage[op] <= max_rows):
                        violations.append(f"$limit {stage[op]} exceeds cap ({max_rows}).")

    req_limit = spec.get("limit")
    if req_limit is not None and (type(req_limit) is not int or not 1 <= req_limit <= max_rows):
        violations.append(f"limit must be an integer between 1 and {max_rows}.")

    return GuardrailReport(passed=not violations, checks_run=checks_run, violations=violations)


def execute_mongodb_query(conn_id: str, query_str: str, max_rows: int = 500) -> list[dict[str, Any]]:
    from pymongo import MongoClient

    cfg = get_connection(conn_id, include_secret=True)
    if not cfg:
        raise DbConnectionError(f"Connection '{conn_id}' not found.")

    spec = json.loads(query_str)
    coll_name = spec["collection"]
    uri = _build_mongo_uri(cfg)
    db_name = cfg.get("database")
    client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    try:
        db = client[db_name] if db_name else client.get_default_database()
        coll = db[coll_name]

        if "pipeline" in spec and spec["pipeline"] is not None:
            pipeline = list(spec["pipeline"])
            pipeline.append({"$limit": max_rows})
            docs = list(islice(coll.aggregate(pipeline, maxTimeMS=15000), max_rows))
        else:
            flt = spec.get("filter") or {}
            proj = spec.get("projection")
            lim = min(int(spec.get("limit") or max_rows), max_rows)
            cursor = coll.find(flt, proj, max_time_ms=15000).limit(lim)
            if isinstance(spec.get("sort"), dict):
                cursor = cursor.sort(list(spec["sort"].items()))
            docs = list(islice(cursor, max_rows))

        return [_json_safe_value(d) for d in docs[:max_rows]]
    except Exception as exc:  # noqa: BLE001
        raise DbConnectionError("MongoDB query failed.") from exc
    finally:
        client.close()


# ---------------------------------------------------------------------------
# SQLAlchemy Multi-Database Connectors
# ---------------------------------------------------------------------------


def _build_sqlalchemy_url(cfg: dict[str, Any]) -> str | URL:
    if cfg.get("connection_url"):
        return cfg["connection_url"]

    db_type = cfg["db_type"].lower()
    host = cfg.get("host") or "localhost"
    database = cfg.get("database") or ""
    user = cfg.get("username") or ""
    password = cfg.get("password") or ""

    if db_type == "sqlite":
        if not database:
            raise DbConnectionError("SQLite database file path is required.")
        return f"sqlite:///{Path(database).as_posix()}"

    if db_type == "duckdb":
        if not database:
            raise DbConnectionError("DuckDB database file path is required.")
        return f"duckdb:///{Path(database).as_posix()}"

    if db_type in ("mysql", "mariadb"):
        port = int(cfg.get("port") or 3306)
        return URL.create(
            drivername="mysql+pymysql",
            username=user or None,
            password=password or None,
            host=host,
            port=port,
            database=database or None,
        )

    if db_type in ("postgres", "postgresql", "cockroachdb"):
        port = int(cfg.get("port") or 5432)
        return URL.create(
            drivername="postgresql+psycopg2",
            username=user or None,
            password=password or None,
            host=host,
            port=port,
            database=database or None,
        )

    if db_type == "redshift":
        port = int(cfg.get("port") or 5439)
        return URL.create(
            drivername="postgresql+psycopg2",
            username=user or None,
            password=password or None,
            host=host,
            port=port,
            database=database or None,
        )

    if db_type in ("sqlserver", "mssql"):
        port = int(cfg.get("port") or 1433)
        driver = cfg.get("odbc_driver") or "ODBC Driver 17 for SQL Server"
        query = {"driver": driver, "TrustServerCertificate": "yes"}
        if not user:
            query["Trusted_Connection"] = "yes"
        return URL.create(
            drivername="mssql+pyodbc",
            username=user or None,
            password=password or None,
            host=host,
            port=port,
            database=database or None,
            query=query,
        )

    if db_type == "oracle":
        port = int(cfg.get("port") or 1521)
        return URL.create(
            drivername="oracle+oracledb",
            username=user or None,
            password=password or None,
            host=host,
            port=port,
            query={"service_name": database} if database else {},
        )

    if db_type == "snowflake":
        # Host serves as Snowflake account identifier (e.g. xy12345.us-east-1)
        return URL.create(
            drivername="snowflake",
            username=user or None,
            password=password or None,
            host=host,
            database=database or None,
        )

    if db_type == "clickhouse":
        port = int(cfg.get("port") or 8123)
        return URL.create(
            drivername="clickhouse+http",
            username=user or None,
            password=password or None,
            host=host,
            port=port,
            database=database or "default",
        )

    raise DbConnectionError(
        f"Database type '{db_type}' requires a Custom SQLAlchemy URL."
    )


def _create_engine_for(cfg: dict[str, Any]):
    url = _build_sqlalchemy_url(cfg)
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if cfg["db_type"].lower() == "sqlite":
        kwargs["connect_args"] = {"timeout": 5}
    return create_engine(url, **kwargs)


def _introspect_duckdb(cfg: dict[str, Any], max_tables: int = 150) -> list[dict[str, Any]]:
    import duckdb

    db_path = cfg.get("database") or ""
    if not db_path:
        raise DbConnectionError("DuckDB database file path is required.")
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        tbl_rows = conn.execute("SHOW TABLES").fetchall()
        table_names = [r[0] for r in tbl_rows][:max_tables]
        tables_out: list[dict[str, Any]] = []
        for tname in table_names:
            safe_q = tname.replace('"', '""')
            desc = conn.execute(f'DESCRIBE "{safe_q}"').fetchall()
            tables_out.append({
                "name": tname,
                "schema": "main",
                "column_count": len(desc),
                "columns": [
                    {
                        "name": r[0],
                        "type": str(r[1] or "VARCHAR"),
                        "nullable": str(r[2]).upper() != "NO",
                    }
                    for r in desc
                ],
            })
        return tables_out
    except Exception as exc:  # noqa: BLE001
        raise DbConnectionError(_sanitize_db_error("DuckDB connection/introspection failed", exc)) from exc
    finally:
        conn.close()


def _execute_duckdb_sql(cfg: dict[str, Any], sql: str, max_rows: int = 500) -> list[dict[str, Any]]:
    import duckdb

    db_path = cfg.get("database") or ""
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        cur = conn.execute(sql)
        keys = [d[0] for d in (cur.description or [])]
        raw_rows = cur.fetchmany(max_rows)
        return [{k: _json_safe_value(v) for k, v in zip(keys, row)} for row in raw_rows]
    except Exception as exc:  # noqa: BLE001
        raise DbConnectionError("DuckDB query failed.") from exc
    finally:
        conn.close()


def introspect_connection(cfg: dict[str, Any], max_tables: int = 150) -> list[dict[str, Any]]:
    if cfg["db_type"].lower() in ("mongodb", "mongo"):
        return _introspect_mongodb(cfg, max_collections=max_tables)
    if cfg["db_type"].lower() == "duckdb" and not cfg.get("connection_url"):
        return _introspect_duckdb(cfg, max_tables=max_tables)

    engine = _create_engine_for(cfg)
    schema_filter = cfg.get("schema_name") or None
    try:
        insp = inspect(engine)
        table_names = insp.get_table_names(schema=schema_filter)[:max_tables]
        if not table_names and not schema_filter:
            table_names = insp.get_view_names()[:max_tables]

        tables_out: list[dict[str, Any]] = []
        for tname in table_names:
            cols = insp.get_columns(tname, schema=schema_filter)
            tables_out.append({
                "name": tname,
                "schema": schema_filter or "",
                "column_count": len(cols),
                "columns": [
                    {
                        "name": c["name"],
                        "type": str(c.get("type") or "TEXT"),
                        "nullable": bool(c.get("nullable", True)),
                    }
                    for c in cols
                ],
            })
        return tables_out
    except Exception as exc:  # noqa: BLE001
        raise DbConnectionError(_sanitize_db_error("Database connection/introspection failed", exc)) from exc
    finally:
        engine.dispose()


def create_or_test_connection(payload: dict[str, Any], save: bool = True) -> dict[str, Any]:
    """Test connecting + introspect tables/collections; optionally persist."""
    db_type = payload["db_type"].lower()
    cfg = {
        "conn_id": payload.get("conn_id") or f"db_{uuid.uuid4().hex[:8]}",
        "name": (payload.get("name") or f"{db_type} · {payload.get('database') or 'db'}").strip(),
        "db_type": db_type,
        "host": payload.get("host", ""),
        "port": payload.get("port"),
        "database": payload.get("database", ""),
        "schema_name": payload.get("schema_name", ""),
        "username": payload.get("username", ""),
        "password": payload.get("password", ""),
        "odbc_driver": payload.get("odbc_driver", ""),
        "connection_url": payload.get("connection_url", ""),
        "created_at": time.time(),
    }

    tables = introspect_connection(cfg)
    cfg["tables"] = tables
    cfg["dialect"] = payload.get("dialect") or DIALECT_MAP.get(db_type, "postgres")

    if save:
        with registry_lock(CONNECTIONS_PATH):
            all_conns = _load_all()
            all_conns[cfg["conn_id"]] = cfg
            _save_all(all_conns)

    return _mask_connection(cfg)


def list_connections() -> list[dict[str, Any]]:
    all_conns = _load_all()
    items = [_mask_connection(v) for v in all_conns.values()]
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return items


def get_connection(conn_id: str, include_secret: bool = False) -> dict[str, Any] | None:
    item = _load_all().get(conn_id)
    if not item:
        return None
    return item if include_secret else _mask_connection(item)


def delete_connection(conn_id: str) -> bool:
    with registry_lock(CONNECTIONS_PATH):
        all_conns = _load_all()
        if conn_id not in all_conns:
            return False
        del all_conns[conn_id]
        _save_all(all_conns)
    return True


def refresh_connection_schema(conn_id: str) -> dict[str, Any]:
    all_conns = _load_all()
    cfg = all_conns.get(conn_id)
    if not cfg:
        raise DbConnectionError(f"Connection '{conn_id}' not found.")
    cfg["tables"] = introspect_connection(cfg)
    with registry_lock(CONNECTIONS_PATH):
        all_conns = _load_all()
        if conn_id not in all_conns:
            raise DbConnectionError("Connection was deleted during refresh.")
        all_conns[conn_id] = cfg
        _save_all(all_conns)
    return _mask_connection(cfg)


def connection_schema_context(conn_id: str) -> tuple[SchemaContext, str]:
    cfg = get_connection(conn_id, include_secret=True)
    if not cfg:
        raise DbConnectionError(f"Connection '{conn_id}' not found.")
    tables = tuple(
        Table(
            project=conn_id,
            dataset=t.get("schema") or cfg.get("schema_name") or "",
            name=t["name"],
            num_rows=t.get("row_count"),
            columns=tuple(Column(name=c["name"], type=c["type"]) for c in t["columns"]),
        )
        for t in cfg.get("tables", [])
    )
    return SchemaContext(tables=tables, strategy="full"), cfg.get("dialect", "sqlite")


def check_db_sql(sql: str, schema: SchemaContext, dialect: str, max_rows: int = 500) -> GuardrailReport:
    if dialect == "mongodb":
        return check_mongo_query(sql, schema, max_rows=max_rows)

    checks_run = ["single_statement_select_only", "table_allowlist", "column_validation", "row_limit"]
    violations: list[str] = []

    try:
        stmts = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except Exception as exc:  # noqa: BLE001
        return GuardrailReport(passed=False, checks_run=checks_run, violations=[f"SQL did not parse ({dialect}): {exc}"])

    if len(stmts) != 1:
        return GuardrailReport(passed=False, checks_run=checks_run, violations=["Exactly one SELECT statement is required."])

    tree = stmts[0]
    if not isinstance(tree, exp.Select):
        return GuardrailReport(passed=False, checks_run=checks_run, violations=[f"Only SELECT statements allowed; got {type(tree).__name__}."])

    offenders = list(tree.find_all(*_DML_DDL_TYPES))
    if offenders:
        kinds = sorted({type(n).__name__ for n in offenders})
        return GuardrailReport(passed=False, checks_run=checks_run, violations=[f"Disallowed DML/DDL inside query: {', '.join(kinds)}."])

    from sqlglot.optimizer.scope import traverse_scope

    tables = {t.name.casefold(): t for t in schema.tables}
    try:
        scopes = traverse_scope(tree)
        for scope in scopes:
            columns = {}
            for alias, (_, source) in scope.selected_sources.items():
                if isinstance(source, exp.Table):
                    table = tables.get(source.name.casefold())
                    if (not table or source.catalog or not isinstance(source.this, exp.Identifier)
                            or (source.db and source.db.casefold() != table.dataset.casefold())):
                        violations.append(f"Table {source.name!r} is outside the connection schema.")
                        continue
                    columns[alias.casefold()] = {c.name.casefold() for c in table.columns}
                else:
                    columns[alias.casefold()] = {n.casefold() for n in source.expression.named_selects}
            for col in scope.columns:
                if col.is_star:
                    continue
                name = col.name.casefold()
                if not col.table and col.find_ancestor(exp.Order, exp.Group, exp.Having):
                    if name in {n.casefold() for n in scope.expression.named_selects}:
                        continue
                options = [columns.get(col.table.casefold(), set())] if col.table else columns.values()
                if not any(name in fields or "*" in fields for fields in options):
                    violations.append(f"Unknown column {col.name!r}.")
    except Exception:
        violations.append("Cannot resolve query scopes against this connection.")

    limit_node = tree.args.get("limit")
    if limit_node is None:
        violations.append(f"Query must include an explicit row limit (LIMIT {max_rows}, TOP {max_rows}, or FETCH FIRST {max_rows} ROWS ONLY).")
    else:
        lim_expr = limit_node.args.get("count") if isinstance(limit_node, exp.Fetch) else limit_node.expression
        if not (isinstance(lim_expr, exp.Literal) and lim_expr.is_int and 1 <= int(lim_expr.this) <= max_rows):
            violations.append(f"Row limit must be a literal integer between 1 and {max_rows}.")

    return GuardrailReport(passed=not violations, checks_run=checks_run, violations=violations)


def execute_db_sql(conn_id: str, sql: str, max_rows: int = 500) -> list[dict[str, Any]]:
    cfg = get_connection(conn_id, include_secret=True)
    if not cfg:
        raise DbConnectionError(f"Connection '{conn_id}' not found.")

    if cfg.get("dialect") == "mongodb" or cfg["db_type"].lower() in ("mongodb", "mongo"):
        return execute_mongodb_query(conn_id, sql, max_rows=max_rows)
    if cfg["db_type"].lower() == "duckdb" and not cfg.get("connection_url"):
        return _execute_duckdb_sql(cfg, sql, max_rows=max_rows)

    engine = _create_engine_for(cfg)
    try:
        with engine.connect() as conn:
            if cfg["db_type"] in ("postgres", "postgresql", "redshift"):
                conn = conn.execution_options(postgresql_readonly=True)
            if engine.dialect.name == "sqlite":
                conn.exec_driver_sql("PRAGMA query_only = ON")
            result = conn.execute(text(sql))
            keys = list(result.keys())
            raw_rows = result.fetchmany(max_rows)
            return [
                {k: _json_safe_value(v) for k, v in zip(keys, row)}
                for row in raw_rows
            ]
    except Exception as exc:  # noqa: BLE001
        raise DbConnectionError("Query failed.") from exc
    finally:
        engine.dispose()
