"""Deterministic + Local-Semantic offline analyst engine (Zero Cloud LLM).

Combines 5 layers for high accuracy completely offline:
  1. Value-Aware Filter Linking: Matches actual low-cardinality values sampled
     from text columns (e.g. "red shoes under 100" -> color='Red' AND price<100).
  2. Typo Tolerance & Synonyms: Uses rapidfuzz + domain synonyms via
     src/offline_semantic.py (e.g. "cetegory" -> category, "cost" -> price).
  3. Rich SQL Grammar: Even/odd columns & rows, schema info, nulls, duplicates,
     distinct, percentages/share, multi-metric aggregations, HAVING thresholds,
     date grouping (month/year), exclusions/negations, and key-based joins.
  4. Local Semantic Intent Matching (Option A): Uses fastembed
     (BAAI/bge-small-en-v1.5 ONNX CPU) or pure-NumPy TF-IDF fallback to catch
     indirect phrasings ("which item costs the most?" -> ranked price DESC).
  5. Confidence & Unmatched-Token Receipt: Reports matched/ignored tokens and
     refuses honestly (`kind: "unsupported"`) instead of guessing wrongly.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from src.offline_semantic import (
    SYNONYMS,
    VALUE_ALIASES,
    fuzzy_match_token_to_column,
    match_column_semantic,
    match_intent_semantic,
    match_value_semantic,
)
from src.schema import Column, SchemaContext, Table

_NUMERIC_TYPES = {
    "INT", "INTEGER", "BIGINT", "SMALLINT", "TINYINT", "MEDIUMINT",
    "INT64", "FLOAT", "FLOAT64", "DOUBLE", "REAL", "DECIMAL", "NUMERIC",
    "NUMBER", "MONEY", "SMALLMONEY", "BIT",
}

_DATE_TYPES = {
    "DATE", "DATETIME", "DATETIME2", "SMALLDATETIME", "TIMESTAMP", "TIMESTAMPTZ",
}

_NOISE_WORDS = {
    "please", "give", "me", "show", "get", "fetch", "display", "list", "return",
    "what", "are", "is", "the", "a", "an", "of", "from", "in", "on", "for",
    "to", "with", "only", "all", "and", "or", "can", "you", "my", "this",
    "that", "data", "table", "rows", "row", "records", "record", "columns",
    "column", "cols", "col", "fields", "field", "values", "value", "find",
    "where", "by", "per", "across", "each", "group", "grouped", "top", "bottom",
    "first", "last", "limit", "sort", "sorted", "order", "ordered", "asc", "desc",
    "total", "sum", "avg", "average", "mean", "min", "minimum", "max", "maximum",
    "count", "many", "how", "number", "breakdown", "distribution", "frequency",
    "percent", "percentage", "share", "proportion", "unique", "distinct",
    "duplicate", "duplicates", "missing", "null", "empty", "blank", "check",
    "even", "odd", "alternate", "summary", "summarize", "overview", "stats",
    "statistics", "preview", "sample", "browse", "view", "schema", "describe",
    "above", "over", "below", "under", "greater", "less", "more", "than",
    "between", "contains", "contain", "includes", "include", "like", "equals",
    "equal", "not", "excluding", "exclude", "except", "without", "expensive",
    "cheapest", "priciest", "highest", "lowest", "largest", "smallest", "most",
    "least", "having", "products", "product", "items", "item", "month", "year",
    "monthly", "yearly", "annually", "entries", "entry", "tell", "about",
    "which", "costs", "cost", "typical", "peek", "info", "information", "names",
    "types", "exist", "dataset", "file", "collection", "documents", "at", "be",
    "there", "here", "have", "has", "does", "do", "did", "was", "were",
    "starts", "start", "begins", "begin", "ends", "end", "available", "users", "user",
}


def _is_numeric(col: Column) -> bool:
    base = col.type.upper().split("(")[0].strip()
    return base in _NUMERIC_TYPES or any(t in base for t in ("INT", "FLOAT", "DEC", "NUM", "DOUBLE", "REAL"))


def _is_date(col: Column) -> bool:
    base = col.type.upper().split("(")[0].strip()
    return base in _DATE_TYPES or "DATE" in base or "TIME" in base


def _is_text(col: Column) -> bool:
    return not _is_numeric(col) and not _is_date(col)


def quote_ident(name: str, dialect: str) -> str:
    d = dialect.lower()
    if d in ("tsql", "mssql", "sqlserver"):
        return f"[{name.replace(']', ']]')}]"
    if d in ("mysql", "bigquery", "clickhouse"):
        return f"`{name.replace('`', '``')}`"
    return f'"{name.replace(chr(34), chr(34) * 2)}"'


def format_table_ref(table: Table, dialect: str) -> str:
    d = dialect.lower()
    if table.project == "local":
        return quote_ident(table.name, d)
    if d == "bigquery":
        return f"`{table.project}.{table.dataset}.{table.name}`"
    if table.dataset and table.dataset not in ("main", "default", ""):
        return f"{quote_ident(table.dataset, d)}.{quote_ident(table.name, d)}"
    return quote_ident(table.name, d)


def _date_trunc_expr(col_expr: str, unit: str, dialect: str) -> str:
    d = dialect.lower()
    if unit == "year":
        if d == "sqlite":
            return f"strftime('%Y', {col_expr})"
        if d in ("mysql", "mariadb"):
            return f"DATE_FORMAT({col_expr}, '%Y')"
        if d in ("tsql", "mssql", "sqlserver"):
            return f"YEAR({col_expr})"
        if d == "oracle":
            return f"TO_CHAR({col_expr}, 'YYYY')"
        return f"EXTRACT(YEAR FROM {col_expr})"
    # month
    if d == "sqlite":
        return f"strftime('%Y-%m', {col_expr})"
    if d in ("mysql", "mariadb"):
        return f"DATE_FORMAT({col_expr}, '%Y-%m')"
    if d in ("tsql", "mssql", "sqlserver"):
        return f"FORMAT({col_expr}, 'yyyy-MM')"
    if d == "oracle":
        return f"TO_CHAR({col_expr}, 'YYYY-MM')"
    return f"DATE_TRUNC('month', {col_expr})"


def format_select_sql(
    *,
    select_exprs: list[str],
    table_ref: str,
    dialect: str,
    join_clause: str | None = None,
    where_clauses: list[str] | None = None,
    group_by: list[str] | None = None,
    having: str | None = None,
    order_by: str | None = None,
    limit: int = 100,
    distinct: bool = False,
) -> str:
    d = dialect.lower()
    is_tsql = d in ("tsql", "mssql", "sqlserver")
    is_oracle = d == "oracle"
    distinct_kw = "DISTINCT " if distinct else ""
    top_prefix = f"TOP {limit} " if is_tsql else ""
    parts = [f"SELECT {distinct_kw}{top_prefix}{', '.join(select_exprs)}", f"FROM {table_ref}"]
    if join_clause:
        parts.append(join_clause)
    if where_clauses:
        parts.append(f"WHERE {' AND '.join(where_clauses)}")
    if group_by:
        parts.append(f"GROUP BY {', '.join(group_by)}")
    if having:
        parts.append(f"HAVING {having}")
    if order_by:
        parts.append(f"ORDER BY {order_by}")
    if is_oracle:
        parts.append(f"FETCH FIRST {limit} ROWS ONLY")
    elif not is_tsql:
        parts.append(f"LIMIT {limit}")
    return "\n".join(parts)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _tokens(text: str) -> list[str]:
    return [t for t in _norm(text).split() if t]


def pick_table_for_question(question: str, schema: SchemaContext) -> Table:
    """Public helper returning the best-matching table for a question."""
    return _pick_table(question, schema)


def _pick_table(question: str, schema: SchemaContext) -> Table:
    q_norm = _norm(question)
    q_toks = set(_tokens(question))
    best_table = schema.tables[0]
    best_score = -1

    for t in schema.tables:
        score = 0
        t_norm = _norm(t.name)
        if t_norm and t_norm in q_norm:
            score += 20
        for tok in t_norm.split():
            if tok in q_toks or (tok.endswith("s") and tok[:-1] in q_toks) or f"{tok}s" in q_toks:
                score += 6
        for c in t.columns:
            c_norm = _norm(c.name)
            if c_norm and re.search(rf"\b{re.escape(c_norm)}\b", q_norm):
                score += 5
            else:
                for ctok in c_norm.split():
                    if len(ctok) > 2 and ctok in q_toks:
                        score += 2
        if score > best_score:
            best_score = score
            best_table = t

    return best_table


def _find_join_between(t1: Table, t2: Table, dialect: str) -> tuple[str, str] | None:
    """Detect simple FK/PK matching column join between two tables."""
    t1_cols = {c.name.lower(): c.name for c in t1.columns}
    t2_cols = {c.name.lower(): c.name for c in t2.columns}
    t1_sing = t1.name.lower().rstrip("s")
    t2_sing = t2.name.lower().rstrip("s")

    candidates = [
        (f"{t2_sing}_id", "id"),
        ("id", f"{t1_sing}_id"),
        (f"{t2_sing}_id", f"{t2_sing}_id"),
        (f"{t1_sing}_id", f"{t1_sing}_id"),
    ]
    for left_k, right_k in candidates:
        if left_k in t1_cols and right_k in t2_cols:
            return (
                f"{format_table_ref(t1, dialect)}.{quote_ident(t1_cols[left_k], dialect)}",
                f"{format_table_ref(t2, dialect)}.{quote_ident(t2_cols[right_k], dialect)}",
            )
    return None


def _match_column(phrase: str, columns: tuple[Column, ...], prefer_numeric: bool | None = None) -> Column | None:
    p_norm = _norm(phrase)
    p_toks = [t for t in _tokens(phrase) if t]
    if not p_toks:
        return None

    candidates = [
        c for c in columns
        if (prefer_numeric is None or (_is_numeric(c) if prefer_numeric else not _is_numeric(c)))
    ]
    if not candidates:
        return None

    best_col: Column | None = None
    best_score = 0

    for c in candidates:
        c_norm = _norm(c.name)
        c_toks = set(c_norm.split())
        score = 0
        if c_norm == p_norm:
            score += 35
        elif re.search(rf"\b{re.escape(c_norm)}\b", p_norm):
            score += 22
        overlap = len(set(p_toks) & c_toks)
        if overlap:
            score += overlap * 9
        for pt in p_toks:
            if len(pt) >= 3:
                for ct in c_toks:
                    if pt == ct or (pt.endswith("s") and pt[:-1] == ct) or (ct.endswith("s") and ct[:-1] == pt):
                        score += 6
                    elif len(ct) >= 4 and (pt.startswith(ct) or ct.startswith(pt)):
                        score += 3
        if score > best_score:
            best_score = score
            best_col = c

    if best_col is not None:
        return best_col

    # Fuzzy / synonym fallback per token
    cand_names = [c.name for c in candidates]
    for tok in p_toks:
        matched_name = fuzzy_match_token_to_column(tok, cand_names, cutoff=0.78)
        if matched_name:
            return next((c for c in candidates if c.name == matched_name), None)

    # Local ONNX semantic embedding fallback (strict threshold + margin guard)
    sem_phrase = " ".join(t for t in p_toks if t not in _NOISE_WORDS and len(t) >= 3)
    if sem_phrase:
        sem_col, _ = match_column_semantic(
            sem_phrase, cand_names, min_score=0.66, min_margin=0.06, allow_download=False
        )
        if sem_col:
            return next((c for c in candidates if c.name == sem_col), None)
    return None


def _find_mentioned_columns(question: str, columns: tuple[Column, ...]) -> tuple[list[Column], set[str]]:
    """Return columns mentioned explicitly (or via typo/synonym) + consumed tokens."""
    q_norm = _norm(question)
    q_toks = _tokens(question)
    col_names = [c.name for c in columns]
    col_map = {c.name: c for c in columns}
    hits: list[tuple[int, Column]] = []
    consumed: set[str] = set()

    for c in columns:
        c_norm = _norm(c.name)
        if not c_norm:
            continue
        patterns = [re.escape(c_norm), re.escape(c.name.lower())]
        if not c_norm.endswith("s") and len(c_norm) >= 3:
            patterns.append(re.escape(c_norm + "s"))
        elif c_norm.endswith("s") and len(c_norm) >= 4:
            patterns.append(re.escape(c_norm[:-1]))
        if c_norm == "category":
            patterns.append("categories")
        for pat in patterns:
            m = re.search(rf"\b{pat}\b", q_norm)
            if m:
                hits.append((m.start(), c))
                consumed.update(c_norm.split())
                consumed.add(m.group(0).strip())
                break

    # Check typo / synonym matches on unmatched tokens
    already_cols = {c.name for _, c in hits}
    for idx, tok in enumerate(q_toks):
        if len(tok) < 4 or tok in _NOISE_WORDS or tok in consumed or tok.isdigit():
            continue
        # Only fuzzy-match strong typos or direct synonyms (avoid false hits like 'beat' -> 'brand')
        matched = fuzzy_match_token_to_column(tok, col_names, cutoff=0.84)
        if matched and matched not in already_cols:
            # Verify synonym match or close typo
            is_syn = any(
                (tok == canon or tok in syns) and (canon in _norm(matched) or any(s in _norm(matched) for s in syns[:3]))
                for canon, syns in SYNONYMS.items()
            )
            if is_syn or tok[0] == _norm(matched)[0]:
                hits.append((idx * 5, col_map[matched]))
                already_cols.add(matched)
                consumed.add(tok)

    hits.sort(key=lambda pair: pair[0])
    seen: set[str] = set()
    out: list[Column] = []
    for _, col in hits:
        if col.name not in seen:
            seen.add(col.name)
            out.append(col)
    return out, consumed


def _best_default_numeric(columns: tuple[Column, ...]) -> Column | None:
    preferred_names = ("revenue", "sales", "amount", "total", "price", "value", "cost", "profit", "stock", "qty", "quantity", "units")
    num_cols = [c for c in columns if _is_numeric(c) and not c.name.lower().endswith("id") and c.name.lower() not in ("id", "index", "ean")]
    if not num_cols:
        num_cols = [c for c in columns if _is_numeric(c) and c.name.lower() not in ("id", "index")]
    if not num_cols:
        num_cols = [c for c in columns if _is_numeric(c)]
    for pref in preferred_names:
        for c in num_cols:
            if pref in c.name.lower():
                return c
    return num_cols[0] if num_cols else None


def _best_default_dimension(columns: tuple[Column, ...]) -> Column | None:
    text_cols = [c for c in columns if _is_text(c) and c.name.lower() not in ("id", "description")]
    for pref in ("category", "region", "country", "status", "type", "segment", "department", "brand", "color", "name"):
        for c in text_cols:
            if pref in c.name.lower():
                return c
    return text_cols[0] if text_cols else None


def _best_default_date(columns: tuple[Column, ...]) -> Column | None:
    date_cols = [c for c in columns if _is_date(c)]
    if date_cols:
        return date_cols[0]
    for c in columns:
        if any(k in c.name.lower() for k in ("date", "created_at", "timestamp", "month", "year")):
            return c
    return None


_SKIP_SAMPLE_COL_TOKENS = {
    "id", "user_id", "password", "passwd", "pwd", "hash", "token", "secret",
    "api_key", "key", "email", "phone", "mobile", "ssn", "address",
    "description", "name", "first_name", "last_name", "username",
}


def sample_categorical_values(
    table: Table,
    execute_fn: Callable[[str], list[dict[str, Any]]],
    dialect: str = "sqlite",
    max_cols: int = 8,
    max_vals: int = 40,
    check_fn: Callable[[str], Any] | None = None,
) -> dict[str, list[str]]:
    """Safely sample distinct low-cardinality text values for value-aware filtering.

    Skips likely PII/secret columns and checks guardrails when `check_fn` is provided.
    """
    if dialect.lower() == "mongodb":
        return {}
    tref = format_table_ref(table, dialect)
    out: dict[str, list[str]] = {}
    text_cols = [
        c for c in table.columns
        if _is_text(c)
        and c.name.lower() not in _SKIP_SAMPLE_COL_TOKENS
        and not any(tok in c.name.lower() for tok in ("pass", "secret", "token", "hash", "ssn"))
    ][:max_cols]
    for c in text_cols:
        qc = quote_ident(c.name, dialect)
        sql = format_select_sql(
            select_exprs=[qc],
            table_ref=tref,
            dialect=dialect,
            where_clauses=[f"{qc} IS NOT NULL"],
            limit=max_vals + 1,
            distinct=True,
        )
        if check_fn is not None:
            try:
                chk = check_fn(sql)
                if not getattr(chk, "passed", True):
                    continue
            except Exception:  # noqa: BLE001
                continue
        try:
            rows = execute_fn(sql)
            vals = [str(list(r.values())[0]).strip() for r in rows if list(r.values())[0] is not None]
            vals = [v for v in vals if 2 <= len(v) <= 40]
            if 0 < len(vals) <= max_vals:
                out[c.name] = vals
        except Exception:  # noqa: BLE001
            continue
    return out


def _escape_sql_str(val: str) -> str:
    return val.replace("'", "''")


def _extract_where_clauses(
    question: str,
    columns: tuple[Column, ...],
    dialect: str,
    sample_values: dict[str, list[str]] | None = None,
    return_value_groups: bool = False,
    aliases: dict[str, str] | None = None,
) -> tuple[list[str], set[str]] | tuple[list[str], set[str], list[Column]]:
    """Parse SQL-style, alias, natural-language, date, text-pattern, exclusion, and value-linked WHERE filters."""
    clauses: list[str] = []
    seen_cols: set[str] = set()
    consumed: set[str] = set()
    auto_group_cols: list[Column] = []
    q_lower = question.lower()
    d = dialect.lower()

    # 0. User-approved per-source domain aliases (e.g. "active" -> "status = 1")
    if aliases:
        from src.offline_aliases import validate_alias_predicate

        col_lookup = {c.name.casefold(): c for c in columns}
        q_norm_alias = _norm(question)
        for term, expr in aliases.items():
            t_norm = _norm(term)
            if not t_norm or not re.search(rf"\b{re.escape(t_norm)}\b", q_norm_alias):
                continue
            try:
                col_raw, op_sql, lit = validate_alias_predicate(expr)
            except ValueError:
                continue
            col = col_lookup.get(col_raw.casefold())
            if not col or col.name in seen_cols:
                continue
            qc = quote_ident(col.name, dialect)
            if lit is None:
                clauses.append(f"{qc} {op_sql}")
            else:
                clauses.append(f"{qc} {op_sql} {lit}")
            seen_cols.add(col.name)
            consumed.update(t_norm.split())

    # 1. Explicit operators
    for m in re.finditer(
        r"\b([a-zA-Z_][a-zA-Z0-9_\s]{0,25}?)\s*(=|!=|<>|>=|<=|>|<)\s*('[^']*'|\"[^\"]*\"|-?\d+(?:\.\d+)?)\b",
        question,
    ):
        col = _match_column(m.group(1), columns)
        if col and col.name not in seen_cols:
            op = m.group(2)
            raw_val = m.group(3)
            if raw_val.startswith('"') and raw_val.endswith('"'):
                raw_val = f"'{raw_val[1:-1]}'"
            clauses.append(f"{quote_ident(col.name, dialect)} {op} {raw_val}")
            seen_cols.add(col.name)
            consumed.update(_tokens(m.group(0)))

    # 1b. `col in (a, b, c)`
    for m in re.finditer(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(not\s+)?in\s*\(([^)]+)\)", q_lower):
        col = _match_column(m.group(1), columns)
        if col and col.name not in seen_cols:
            neg = "NOT " if m.group(2) else ""
            raw_items = [it.strip().strip("'\"") for it in m.group(3).split(",") if it.strip().strip("'\"")]
            if raw_items:
                if all(re.fullmatch(r"-?\d+(?:\.\d+)?", it) for it in raw_items):
                    list_sql = ", ".join(raw_items)
                    clauses.append(f"{quote_ident(col.name, dialect)} {neg}IN ({list_sql})")
                else:
                    list_sql = ", ".join(f"'{_escape_sql_str(it.lower())}'" for it in raw_items)
                    clauses.append(f"LOWER({quote_ident(col.name, dialect)}) {neg}IN ({list_sql})")
                seen_cols.add(col.name)
                consumed.update(_tokens(m.group(0)))

    # 2. `col between X and Y`
    for m in re.finditer(
        r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+between\s+(-?\d+(?:\.\d+)?)\s+and\s+(-?\d+(?:\.\d+)?)\b",
        q_lower,
    ):
        col = _match_column(m.group(1), columns, prefer_numeric=True)
        if col and col.name not in seen_cols:
            clauses.append(f"{quote_ident(col.name, dialect)} BETWEEN {m.group(2)} AND {m.group(3)}")
            seen_cols.add(col.name)
            consumed.update(_tokens(m.group(0)))

    # 3. Natural numeric comparisons (`price above 500`, `under 100`)
    cmp_patterns = [
        (r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:is\s+)?(?:greater\s+than|more\s+than|above|over|exceeds?)\s+(-?\d+(?:\.\d+)?)\b", ">"),
        (r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:is\s+)?(?:at\s+least|>=)\s+(-?\d+(?:\.\d+)?)\b", ">="),
        (r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:is\s+)?(?:less\s+than|below|under|fewer\s+than)\s+(-?\d+(?:\.\d+)?)\b", "<"),
        (r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:is\s+)?(?:at\s+most|<=)\s+(-?\d+(?:\.\d+)?)\b", "<="),
    ]
    for pat, op in cmp_patterns:
        for m in re.finditer(pat, q_lower):
            col = _match_column(m.group(1), columns, prefer_numeric=True)
            if col and col.name not in seen_cols:
                clauses.append(f"{quote_ident(col.name, dialect)} {op} {m.group(2)}")
                seen_cols.add(col.name)
                consumed.update(_tokens(m.group(0)))

    # Standalone `under 100` / `above 500` when no column precedes the operator
    if not seen_cols:
        sm = re.search(r"\b(under|below|less\s+than|above|over|more\s+than)\s+(-?\d+(?:\.\d+)?)\b", q_lower)
        if sm and not re.search(r"\bhaving\b|\bwith\s+more\s+than\b", q_lower):
            num_col = _best_default_numeric(columns)
            if num_col:
                op = "<" if sm.group(1).startswith(("under", "below", "less")) else ">"
                clauses.append(f"{quote_ident(num_col.name, dialect)} {op} {sm.group(2)}")
                seen_cols.add(num_col.name)
                consumed.update(_tokens(sm.group(0)))

    # 4. `col starts with/begins with/ends with/contains/includes/like word`
    text_pat_rules = [
        (r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:starts?|begins?)\s+with\s+'?([a-zA-Z0-9_\- ]{1,30}?)'?(?:\s+(?:and|or|limit|order|top|$)|$)", "{val}%"),
        (r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+ends?\s+with\s+'?([a-zA-Z0-9_\- ]{1,30}?)'?(?:\s+(?:and|or|limit|order|top|$)|$)", "%{val}"),
        (r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:contains?|includes?|like)\s+'?([a-zA-Z0-9_\- ]{1,30}?)'?(?:\s+(?:and|or|limit|order|top|$)|$)", "%{val}%"),
    ]
    for pat, tmpl in text_pat_rules:
        for m in re.finditer(pat, q_lower):
            col = _match_column(m.group(1), columns, prefer_numeric=False)
            val = _escape_sql_str(m.group(2).strip())
            if col and val and col.name not in seen_cols:
                like_val = tmpl.format(val=val)
                clauses.append(f"LOWER({quote_ident(col.name, dialect)}) LIKE '{like_val}'")
                seen_cols.add(col.name)
                consumed.update(_tokens(m.group(0)))

    # 5. `col is null` / `col is not null`
    for m in re.finditer(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+is\s+(not\s+)?null\b", q_lower):
        col = _match_column(m.group(1), columns)
        if col and col.name not in seen_cols:
            neg = "NOT " if m.group(2) else ""
            clauses.append(f"{quote_ident(col.name, dialect)} IS {neg}NULL")
            seen_cols.add(col.name)
            consumed.update(_tokens(m.group(0)))

    # 6. `col is value` / `col equals value`
    for m in re.finditer(
        r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:is|equals?)\s+([a-zA-Z][a-zA-Z0-9_\-]*)\b",
        q_lower,
    ):
        raw_col, raw_val = m.group(1), m.group(2)
        if raw_val in ("null", "not", "empty", "missing", "greater", "less", "above", "below", "between", "at"):
            continue
        col = _match_column(raw_col, columns, prefer_numeric=False)
        if col and col.name not in seen_cols:
            safe_val = _escape_sql_str(raw_val)
            clauses.append(f"LOWER({quote_ident(col.name, dialect)}) = '{safe_val}'")
            seen_cols.add(col.name)
            consumed.update(_tokens(m.group(0)))

    # 6b. Year & relative date filters when a date column exists
    dcol = _best_default_date(columns)
    if dcol and dcol.name not in seen_cols:
        qd = quote_ident(dcol.name, dialect)
        ym = re.search(r"\bin\s+(19\d{2}|20\d{2})\b", q_lower)
        lm = re.search(r"\blast\s+(\d{1,3})\s+(days?|months?)\b", q_lower)
        if ym:
            yr = ym.group(1)
            if d in ("mysql", "mariadb", "tsql"):
                clauses.append(f"YEAR({qd}) = {yr}")
            elif d in ("postgres", "postgresql", "redshift", "duckdb"):
                clauses.append(f"EXTRACT(YEAR FROM {qd}) = {yr}")
            else:
                clauses.append(f"strftime('%Y', {qd}) = '{yr}'")
            seen_cols.add(dcol.name)
            consumed.update(_tokens(ym.group(0)))
        elif lm:
            n_val = int(lm.group(1))
            unit = "MONTH" if lm.group(2).startswith("month") else "DAY"
            if d in ("mysql", "mariadb"):
                clauses.append(f"{qd} >= DATE_SUB(CURRENT_DATE, INTERVAL {n_val} {unit})")
            elif d in ("postgres", "postgresql", "redshift"):
                clauses.append(f"{qd} >= CURRENT_DATE - INTERVAL '{n_val} {unit.lower()}s'")
            elif d == "tsql":
                clauses.append(f"{qd} >= DATEADD({unit}, -{n_val}, GETDATE())")
            else:
                clauses.append(f"{qd} >= DATE('now', '-{n_val} {unit.lower()}s')")
            seen_cols.add(dcol.name)
            consumed.update(_tokens(lm.group(0)))

    # 7. Value-Aware Filter Linking (exact + aliases + local ONNX value matching!)
    if sample_values:
        q_norm = _norm(question)
        q_toks = [t for t in _tokens(question) if len(t) >= 3 and t not in _NOISE_WORDS]
        col_map = {c.name: c for c in columns}
        for col_name, vals in sample_values.items():
            if col_name in seen_cols or col_name not in col_map:
                continue
            matched_vals: list[tuple[str, bool, set[str]]] = []
            used_val_norms: set[str] = set()

            # Pass A: Exact sampled value match (longest first so "Women's Clothing" beats "Clothing")
            for val in sorted(vals, key=len, reverse=True):
                v_norm = _norm(val)
                if len(v_norm) < 3 or v_norm in _NOISE_WORDS or v_norm in used_val_norms:
                    continue
                if re.search(rf"\b{re.escape(v_norm)}\b", q_norm):
                    neg = bool(re.search(rf"\b(?:excluding|exclude|except|without|not)\s+(?:the\s+)?{re.escape(v_norm)}\b", q_norm))
                    matched_vals.append((val, neg, set(v_norm.split())))
                    used_val_norms.add(v_norm)

            # Pass B: Natural value aliases (e.g. "women"/"females" -> "Female", "men"/"males" -> "Male")
            for tok in q_toks:
                if tok in consumed:
                    continue
                for canon, aliases in VALUE_ALIASES.items():
                    if tok in aliases:
                        real_v = next((v for v in vals if _norm(v) == canon), None)
                        if real_v and _norm(real_v) not in used_val_norms:
                            neg = bool(re.search(rf"\b(?:excluding|exclude|except|without|not)\s+(?:the\s+)?{re.escape(tok)}\b", q_norm))
                            matched_vals.append((real_v, neg, {tok}))
                            used_val_norms.add(_norm(real_v))

            # Pass C: Local ONNX embedding value match on single remaining content tokens (only if nothing matched yet)
            if not matched_vals and len(vals) <= 25:
                for tok in q_toks:
                    if tok in consumed or tok in _tokens(col_name):
                        continue
                    sem_v, _ = match_value_semantic(tok, vals, min_score=0.76, min_margin=0.06, allow_download=False)
                    if sem_v and _norm(sem_v) not in used_val_norms:
                        neg = bool(re.search(rf"\b(?:excluding|exclude|except|without|not)\s+(?:the\s+)?{re.escape(tok)}\b", q_norm))
                        matched_vals.append((sem_v, neg, {tok}))
                        used_val_norms.add(_norm(sem_v))
                        break

            # If 2+ distinct positive values from the SAME column appear:
            # auto-group only when an aggregation/comparison intent is present ("how many males and females");
            # otherwise emit WHERE col IN (...) ("show black and red products").
            pos_vals = [mv for mv in matched_vals if not mv[1]]
            has_agg_intent = bool(re.search(
                r"\b(count|how many|number of|total|sum|avg|average|mean|min|max|breakdown|distribution|compare|vs|versus|each)\b",
                q_lower,
            ))
            if len(pos_vals) >= 2 and return_value_groups and has_agg_intent:
                auto_group_cols.append(col_map[col_name])
                seen_cols.add(col_name)
                for _, _, toks_u in pos_vals:
                    consumed.update(toks_u)
            elif len(pos_vals) >= 2:
                vals_sql = ", ".join(f"'{_escape_sql_str(v.lower())}'" for v, _, _ in pos_vals)
                clauses.append(f"LOWER({quote_ident(col_name, dialect)}) IN ({vals_sql})")
                seen_cols.add(col_name)
                for _, _, toks_u in pos_vals:
                    consumed.update(toks_u)
            elif len(matched_vals) == 1:
                val, neg, toks_u = matched_vals[0]
                op = "!=" if neg else "="
                safe_v = _escape_sql_str(val.lower())
                clauses.append(f"LOWER({quote_ident(col_name, dialect)}) {op} '{safe_v}'")
                seen_cols.add(col_name)
                consumed.update(toks_u)

    if return_value_groups:
        return clauses, consumed, auto_group_cols
    return clauses, consumed


def _build_confidence(
    question: str,
    table: Table,
    consumed_tokens: set[str],
    *,
    semantic_score: float | None = None,
    semantic_backend: str | None = None,
) -> dict[str, Any]:
    q_toks = _tokens(question)
    table_toks = set(_tokens(table.name))
    meaningful = [t for t in q_toks if len(t) >= 3 and not t.isdigit() and t not in _NOISE_WORDS and t not in table_toks]
    ignored = [t for t in meaningful if t not in consumed_tokens]

    if not meaningful:
        score = semantic_score if semantic_score is not None else 0.92
    else:
        matched_ratio = (len(meaningful) - len(ignored)) / len(meaningful)
        score = round(max(0.25, min(0.98, 0.45 + 0.50 * matched_ratio)), 2)
        if semantic_score is not None:
            score = round(max(score, min(0.92, semantic_score)), 2)
    if semantic_backend == "tfidf_numpy":
        score = round(max(0.25, score - 0.08), 2)

    warning = None
    if ignored:
        warning = f"Ignored unmatched word(s): {', '.join(dict.fromkeys(ignored))}. Check Inspect Query to verify accuracy."
    return {
        "confidence": score,
        "matched_tokens": sorted(consumed_tokens),
        "ignored_tokens": list(dict.fromkeys(ignored)),
        "warning": warning,
        "semantic_backend": semantic_backend,
    }


def _find_ambiguous_column_candidates(
    phrase: str,
    columns: tuple[Column, ...],
) -> list[str]:
    """Return 2+ column names when a phrase equally matches multiple columns (no exact match)."""
    p_toks = [t for t in _tokens(phrase) if len(t) >= 3 and t not in _NOISE_WORDS]
    if not p_toks:
        return []
    col_norms = {c.name: _norm(c.name) for c in columns}
    # If there's an exact match, it's never ambiguous
    p_norm = _norm(phrase)
    if any(cn == p_norm for cn in col_norms.values()):
        return []
    for tok in p_toks:
        if any(cn == tok for cn in col_norms.values()):
            return []
        matches = [c.name for c in columns if tok in col_norms[c.name].split()]
        if len(matches) >= 2:
            return matches[:4]
    return []


def _unsupported_response(table: Table, question: str, backend: str = "tfidf_numpy") -> dict[str, Any]:
    examples = generate_suggested_questions(SchemaContext(tables=(table,)))
    col_names = ", ".join(c.name for c in table.columns[:8])
    return {
        "sql": None,
        "table": table.name,
        "kind": "unsupported",
        "confidence": 0.0,
        "ignored_tokens": [],
        "warning": None,
        "semantic_backend": backend,
        "explanation": (
            f"Offline Only (No LLM) couldn't confidently map \"{question}\" to a SQL rule, "
            "so it refused instead of guessing the wrong answer. "
            f"Supported offline patterns include: even/odd columns or rows, listing columns, "
            f"selecting specific columns ({col_names}), filters (e.g. price > 100 or sampled values), "
            "unique/distinct values, duplicates, null/missing checks, percentage shares, "
            "multi-metric & HAVING aggregations, date grouping, top-N sorting, and key-based joins. "
            f"Try: \"{examples[0]}\" — or switch to Auto (LLM + Offline) mode."
        ),
    }


def answer_schema_metadata(
    question: str,
    schema: SchemaContext,
    dialect: str = "sqlite",
) -> dict[str, Any] | None:
    """Answer pure schema-metadata questions directly from introspected SchemaContext.

    Avoids querying forbidden system catalogs (information_schema, sqlite_master,
    sys.columns, pg_catalog) and works identically across SQL, MongoDB, and Auto/Offline modes.
    """
    if not schema.tables:
        return None
    q_lower = question.lower().strip().rstrip("?!.")

    # Never intercept actual data-selection questions like "show even columns"
    if re.search(r"\b(even|odd|alternate|every other)\s+(?:columns?|cols?|fields?)\b", q_lower):
        return None

    # 1. Table count / list tables ("how many tables are there", "list tables", "show tables")
    if re.search(
        r"\b(?:how many|count(?:\s+of)?|total(?:\s+number\s+of)?|number\s+of)\s+(?:total\s+)?(?:tables?|collections?)\b"
        r"|^(?:what|which|list|show|get|display|all)\s+(?:are\s+)?(?:the\s+)?(?:available\s+)?(?:tables?|collections?)(?:\s+(?:are\s+there|exist|names?))?$",
        q_lower,
    ):
        meta_rows = [
            {"position": idx, "table_name": t.name, "column_count": len(t.columns)}
            for idx, t in enumerate(schema.tables, start=1)
        ]
        names = ", ".join(t.name for t in schema.tables[:20])
        kind_word = "collection" if dialect == "mongodb" else "table"
        plural = f"{kind_word}s" if len(schema.tables) != 1 else kind_word
        return {
            "sql": None,
            "table": schema.tables[0].name,
            "kind": "schema_info",
            "rows": meta_rows,
            "confidence": 0.98,
            "warning": None,
            "ignored_tokens": [],
            "explanation": f"This source has {len(schema.tables)} {plural}: {names}.",
        }

    # 1b. Distinct column data types (e.g. "how many data types", "types in DATA_TYPE column")
    # Skip if the table actually has a real data column named `data_type`.
    has_real_dt_col = any(
        c.name.casefold() in ("data_type", "datatype", "column_type")
        for t in schema.tables
        for c in t.columns
    )
    if not has_real_dt_col and re.search(
        r"\b(?:data[\s_]?types?|column\s+types?|field\s+types?)\b",
        q_lower,
    ):
        table = _pick_table(question, schema)
        cols = table.columns
        base_groups: dict[str, list[str]] = {}
        exact_types: list[str] = []
        for c in cols:
            full_t = str(c.type or "TEXT").strip().upper()
            if full_t not in exact_types:
                exact_types.append(full_t)
            base_t = full_t.split("(", 1)[0].strip()
            base_groups.setdefault(base_t, []).append(f"{c.name} ({full_t})")
        meta_rows = [
            {
                "data_type": base_t,
                "column_count": len(items),
                "columns": ", ".join(items),
            }
            for base_t, items in base_groups.items()
        ]
        summary_list = ", ".join(f"{bt} ({len(items)})" for bt, items in base_groups.items())
        note_dt = (
            " (Note: 'DATA_TYPE' is not an actual column in the table; this comes from its schema metadata.)"
            if re.search(r"\bdata[\s_]?type\s+column\b", q_lower)
            else ""
        )
        return {
            "sql": None,
            "table": table.name,
            "kind": "schema_info",
            "rows": meta_rows,
            "confidence": 0.98,
            "warning": None,
            "ignored_tokens": [],
            "explanation": (
                f"Table '{table.name}' has {len(base_groups)} distinct base data type(s): {summary_list} "
                f"— and {len(exact_types)} distinct full type definition(s) including lengths: {', '.join(exact_types)}."
                f"{note_dt}"
            ),
        }

    # 2. Column/field count ("how many total columns are there", "column count", "number of fields")
    if re.search(
        r"\b(?:how many|count(?:\s+of)?|total(?:\s+number\s+of)?|number\s+of)\s+(?:total\s+)?(?:columns?|cols?|fields?|attributes?)\b"
        r"|^(?:column|col|field)\s+count$",
        q_lower,
    ):
        table = _pick_table(question, schema)
        cols = table.columns
        col_word = "field" if dialect == "mongodb" else "column"
        plural = f"{col_word}s" if len(cols) != 1 else col_word
        meta_rows = [
            {"position": idx, "column_name": c.name, "data_type": c.type, "nullable": c.mode != "REQUIRED"}
            for idx, c in enumerate(cols, start=1)
        ]
        label = "Collection" if dialect == "mongodb" else "Table"
        return {
            "sql": None,
            "table": table.name,
            "kind": "schema_info",
            "rows": meta_rows,
            "confidence": 0.98,
            "warning": None,
            "ignored_tokens": [],
            "explanation": (
                f"{label} '{table.name}' has {len(cols)} {plural}: "
                + ", ".join(c.name for c in cols)
                + "."
            ),
        }

    # 3. Column/field names or schema description ("list columns", "what are the column names", "describe")
    if re.search(
        r"\b(?:what|which|list|show|get|describe|display|give\s+me|all)\s+(?:are\s+)?(?:the\s+)?(?:columns?|cols?|fields?|schema)(?:\s+names?)?\b",
        q_lower,
    ) or q_lower in ("columns", "column names", "col names", "schema", "describe", "fields", "field names"):
        # Avoid intercepting data queries that mention a filter/aggregation alongside "columns"
        if re.search(r"\b(where|group\s+by|order\s+by|having|sum|avg|average|min|max)\b", q_lower):
            return None
        table = _pick_table(question, schema)
        cols = table.columns
        if dialect == "mongodb":
            meta_rows = [{"position": i, "column_name": c.name, "data_type": c.type} for i, c in enumerate(cols, start=1)]
            expl = f"Collection '{table.name}' has {len(cols)} sampled fields: " + ", ".join(c.name for c in cols) + "."
        else:
            meta_rows = [
                {"position": idx, "column_name": c.name, "data_type": c.type, "nullable": c.mode != "REQUIRED"}
                for idx, c in enumerate(cols, start=1)
            ]
            expl = f"Table '{table.name}' has {len(cols)} columns: " + ", ".join(c.name for c in cols) + "."
        return {
            "sql": None,
            "table": table.name,
            "kind": "schema_info",
            "rows": meta_rows,
            "confidence": 0.98,
            "warning": None,
            "ignored_tokens": [],
            "explanation": expl,
        }

    return None


def parse_question_to_sql(
    question: str,
    schema: SchemaContext,
    dialect: str = "sqlite",
    max_rows: int = 500,
    sample_values: dict[str, list[str]] | None = None,
    allow_embedding_download: bool = False,
    aliases: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Deterministically + semantically translate plain English to SQL offline."""
    if not schema.tables:
        raise ValueError("No tables available in schema.")

    if dialect.lower() == "mongodb":
        if re.search(
            r"\b(compose|sonnet|poem|essay|story|joke|predict|forecast|quantum|capital of|write a\s+(?:python|script|code|program)|why\s+did)\b",
            question.lower(),
        ):
            t0 = _pick_table(question, schema)
            return _unsupported_response(t0, question)
        return parse_question_to_mongo_query(question, schema, max_rows=max_rows)

    table = _pick_table(question, schema)
    table_ref = format_table_ref(table, dialect)
    cols = table.columns
    q_lower = question.lower().strip()
    d = dialect.lower()

    # Early honest refusal for clearly non-SQL / creative / causal / forecasting prompts
    if re.search(
        r"\b(compose|sonnet|poem|essay|story|joke|predict|forecast|quantum|capital of|write a\s+(?:python|script|code|program)|why\s+did)\b",
        q_lower,
    ):
        return _unsupported_response(table, question)

    # Check if a second table is needed for a key-based JOIN
    join_clause: str | None = None
    active_cols = cols
    if len(schema.tables) > 1:
        q_norm = _norm(question)
        mentioned_tables = [t for t in schema.tables if re.search(rf"\b{re.escape(_norm(t.name))}\b", q_norm)]
        if len(mentioned_tables) >= 2:
            t1, t2 = mentioned_tables[0], mentioned_tables[1]
            join_pair = _find_join_between(t1, t2, dialect)
            if join_pair:
                table = t1
                table_ref = format_table_ref(t1, dialect)
                join_clause = f"INNER JOIN {format_table_ref(t2, dialect)} ON {join_pair[0]} = {join_pair[1]}"
                active_cols = tuple(list(t1.columns) + list(t2.columns))

    limit = min(max_rows, 100)
    top_m = re.search(r"\b(?:top|first|bottom|last|cheapest|most\s+expensive|highest|lowest|priciest|best|worst)\s+(\d+)\b", q_lower)
    is_bottom = bool(re.search(r"\b(?:bottom|lowest|smallest|cheapest|worst|least\s+expensive)\b", q_lower))
    if top_m:
        limit = max(1, min(int(top_m.group(1)), max_rows))

    where_clauses, where_consumed, auto_group_cols = _extract_where_clauses(
        question, active_cols, dialect, sample_values=sample_values, return_value_groups=True, aliases=aliases
    )
    mentioned_cols, col_consumed = _find_mentioned_columns(question, active_cols)
    consumed = set(where_consumed) | set(col_consumed)

    def _finish(result: dict[str, Any], sem_score: float | None = None, sem_backend: str | None = None) -> dict[str, Any]:
        meta = _build_confidence(question, table, consumed, semantic_score=sem_score, semantic_backend=sem_backend)
        receipt = {
            "table": result.get("table", table.name),
            "operation": result.get("kind", "query"),
            "filters": list(where_clauses),
            "unmatched": meta.get("ignored_tokens", []),
        }
        return {**result, **meta, "receipt": receipt}

    # Ambiguity check on explicit column target clauses (e.g. "sort by name", "unique name", "group by name")
    ambig_m = re.search(
        r"\b(?:sort\s+by|order\s+by|group(?:ed)?\s+by|by|per|distinct|unique|duplicate|duplicates\s+in)\s+([a-zA-Z_][a-zA-Z0-9_]*)\b",
        q_lower,
    )
    if ambig_m and not where_clauses:
        amb_phrase = ambig_m.group(1)
        cands = _find_ambiguous_column_candidates(amb_phrase, active_cols)
        if len(cands) >= 2:
            quoted_cands = ", ".join(f"'{c}'" for c in cands)
            return {
                "sql": None,
                "table": table.name,
                "kind": "clarification",
                "confidence": 0.4,
                "ignored_tokens": [],
                "warning": f"Ambiguous column '{amb_phrase}' matches multiple columns.",
                "semantic_backend": None,
                "receipt": {
                    "table": table.name,
                    "operation": "clarification",
                    "filters": [],
                    "unmatched": [amb_phrase],
                },
                "explanation": (
                    f"'{amb_phrase}' is ambiguous on table '{table.name}' — it matches {quoted_cands}. "
                    f"Please re-ask specifying the exact column name."
                ),
            }

    # --- Explicit High-Precision Rules ---

    # 1. Even / Odd COLUMNS
    if re.search(r"\b(even|odd|alternate|every other)\s+(?:columns?|cols?|fields?)\b", q_lower):
        is_odd = bool(re.search(r"\bodd\b", q_lower))
        picked = [c for idx, c in enumerate(cols, start=1) if (idx % 2 == 1 if is_odd else idx % 2 == 0)] or list(cols)
        sql = format_select_sql(
            select_exprs=[quote_ident(c.name, dialect) for c in picked],
            table_ref=table_ref,
            dialect=dialect,
            where_clauses=where_clauses,
            limit=limit,
        )
        return _finish({
            "sql": sql,
            "table": table.name,
            "kind": "column_subset",
            "note": f"Selected {len(picked)} {'odd' if is_odd else 'even'}-positioned columns (1-indexed): {', '.join(c.name for c in picked)}.",
        })

    # 2. Even / Odd ROWS
    if re.search(r"\b(even|odd|alternate)\s+(?:rows?|records?|entries?)\b", q_lower):
        is_odd = bool(re.search(r"\bodd\b", q_lower))
        rem = 1 if is_odd else 0
        proj = ", ".join(quote_ident(c.name, dialect) for c in cols)
        rn_expr = (
            "ROW_NUMBER() OVER (ORDER BY (SELECT NULL))"
            if d in ("tsql", "mssql", "sqlserver")
            else ("ROW_NUMBER() OVER (ORDER BY 1)" if d == "oracle" else "ROW_NUMBER() OVER ()")
        )
        mod_pred = f"MOD(_rn, 2) = {rem}" if d == "oracle" else f"_rn % 2 = {rem}"
        if d in ("tsql", "mssql", "sqlserver"):
            sql = f"WITH _numbered AS (\n  SELECT *, {rn_expr} AS _rn FROM {table_ref}\n)\nSELECT TOP {limit} {proj} FROM _numbered WHERE {mod_pred}"
        elif d == "oracle":
            sql = f"WITH _numbered AS (\n  SELECT t.*, {rn_expr} AS _rn FROM {table_ref} t\n)\nSELECT {proj} FROM _numbered WHERE {mod_pred} FETCH FIRST {limit} ROWS ONLY"
        else:
            sql = f"WITH _numbered AS (\n  SELECT *, {rn_expr} AS _rn FROM {table_ref}\n)\nSELECT {proj} FROM _numbered WHERE {mod_pred} LIMIT {limit}"
        return _finish({
            "sql": sql,
            "table": table.name,
            "kind": "row_subset",
            "note": f"Filtered to {'odd' if is_odd else 'even'}-numbered rows (1-indexed) from {table.name}.",
        })

    # 3. Schema / Column / Table metadata (single shared helper)
    meta = answer_schema_metadata(question, schema, dialect=dialect)
    if meta is not None:
        return _finish(meta)

    # 4. Null / Missing values (skip when the user wrote an explicit `WHERE col IS [NOT] NULL` filter)
    if (
        re.search(r"\b(null|missing|empty|blank)\s*(values?|cells?|counts?|check)?\b", q_lower)
        and not re.search(r"\bwhere\b.*\bis\s+(?:not\s+)?null\b", q_lower)
    ):
        exprs = []
        for c in cols[:25]:
            qc = quote_ident(c.name, dialect)
            cond = f"{qc} IS NULL OR {qc} = ''" if _is_text(c) else f"{qc} IS NULL"
            exprs.append(f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END) AS {quote_ident(c.name + '_missing', dialect)}")
        sql = format_select_sql(select_exprs=exprs, table_ref=table_ref, dialect=dialect, limit=1)
        return _finish({
            "sql": sql,
            "table": table.name,
            "kind": "data_quality",
            "note": f"Counted NULL/empty values across {len(exprs)} columns of {table.name}.",
        })

    # 5. Duplicates
    if re.search(r"\bduplicates?\b", q_lower):
        dup_col = mentioned_cols[0] if mentioned_cols else _best_default_dimension(cols) or cols[0]
        qc = quote_ident(dup_col.name, dialect)
        alias = quote_ident("duplicate_count", dialect)
        sql = format_select_sql(
            select_exprs=[qc, f"COUNT(*) AS {alias}"],
            table_ref=table_ref,
            dialect=dialect,
            where_clauses=where_clauses,
            group_by=[qc],
            having="COUNT(*) > 1",
            order_by=f"{alias} DESC",
            limit=limit,
        )
        return _finish({
            "sql": sql,
            "table": table.name,
            "kind": "duplicates",
            "note": f"Checked duplicate values in '{dup_col.name}'.",
        })

    # 6. Distinct / Unique
    if re.search(r"\b(distinct|unique)\b", q_lower) and not re.search(r"\b(count|how many|number of)\b", q_lower):
        target_col = mentioned_cols[0] if mentioned_cols else _best_default_dimension(cols) or cols[0]
        qc = quote_ident(target_col.name, dialect)
        sql = format_select_sql(
            select_exprs=[qc],
            table_ref=table_ref,
            dialect=dialect,
            where_clauses=[*where_clauses, f"{qc} IS NOT NULL"],
            order_by=f"{qc} ASC",
            limit=limit,
            distinct=True,
        )
        return _finish({
            "sql": sql,
            "table": table.name,
            "kind": "distinct",
            "note": f"Listed distinct values of '{target_col.name}'.",
        })

    # 7. Percentage / Share of total
    if re.search(r"\b(percent|percentage|share|proportion|%)\b", q_lower):
        dim = mentioned_cols[0] if mentioned_cols and not _is_numeric(mentioned_cols[0]) else _best_default_dimension(cols)
        if dim:
            qdim = quote_ident(dim.name, dialect)
            pct_alias = quote_ident("pct_share", dialect)
            population = " WHERE " + " AND ".join(where_clauses) if where_clauses else ""
            sql = format_select_sql(
                select_exprs=[
                    qdim,
                    f"COUNT(*) AS {quote_ident('row_count', dialect)}",
                    f"ROUND(100.0 * COUNT(*) / NULLIF((SELECT COUNT(*) FROM {table_ref}{population}), 0), 2) AS {pct_alias}",
                ],
                table_ref=table_ref,
                dialect=dialect,
                where_clauses=where_clauses,
                group_by=[qdim],
                order_by=f"{pct_alias} DESC",
                limit=limit,
            )
            return _finish({
                "sql": sql,
                "table": table.name,
                "kind": "percentage",
                "note": f"Computed percentage share by '{dim.name}'.",
            })

    # 8. Group-By detection (`by month`/`by year` OR `by <col>`)
    group_exprs: list[tuple[str, str]] = []  # (select_expr, group_by_expr)
    date_unit = "year" if re.search(r"\b(by\s+year|yearly|annually)\b", q_lower) else (
        "month" if re.search(r"\b(by\s+month|monthly)\b", q_lower) else None
    )
    if date_unit:
        dcol = _best_default_date(active_cols)
        if dcol:
            expr = _date_trunc_expr(quote_ident(dcol.name, dialect), date_unit, dialect)
            alias = f"{dcol.name}_{date_unit}"
            group_exprs.append((f"{expr} AS {quote_ident(alias, dialect)}", expr))
            consumed.update(_tokens(dcol.name))

    group_cols: list[Column] = []
    for gm in re.finditer(
        r"(?<!sort )(?<!order )\b(?:by|per|across|for each|grouped by|breakdown of|distribution of)\s+([a-zA-Z0-9_\s]{2,35}?)(?:\s+(?:where|in|for|with|having|order|top|limit|and|,|$)|$)",
        q_lower,
    ):
        phrase = gm.group(1).strip()
        if phrase in ("month", "year"):
            continue
        dim = _match_column(phrase, active_cols, prefer_numeric=False) or _match_column(phrase, active_cols)
        if dim and dim not in group_cols:
            group_cols.append(dim)
            consumed.update(_tokens(dim.name))
            consumed.update(_tokens(phrase))
            qc = quote_ident(dim.name, dialect)
            group_exprs.append((qc, qc))

    # Apply auto-grouping when 2+ values from the same sampled column are compared (e.g. "males and females")
    for acol in auto_group_cols:
        if acol not in group_cols:
            group_cols.append(acol)
            qc = quote_ident(acol.name, dialect)
            group_exprs.append((qc, qc))

    # 9. HAVING threshold (`categories with more than 2 products`, `having count > 3`)
    having_clause: str | None = None
    hm = re.search(r"\b(?:with\s+more\s+than|having\s+count\s*>)\s+(\d+)\s*(?:rows?|items?|products?|records?|orders?)?", q_lower)
    if hm:
        if not group_exprs:
            dim = next((c for c in mentioned_cols if not _is_numeric(c)), None) or _best_default_dimension(active_cols)
            if dim:
                group_cols.append(dim)
                qc = quote_ident(dim.name, dialect)
                group_exprs.append((qc, qc))
                consumed.update(_tokens(dim.name))
        if group_exprs:
            having_clause = f"COUNT(*) > {hm.group(1)}"
            consumed.update(_tokens(hm.group(0)))

    # 10. Detect requested aggregation functions (supports multi-metric!)
    # Treat phrases like "total rows" / "how many total records" as COUNT, not SUM.
    q_for_sum = re.sub(
        r"\b(?:total|sum\s+of)\s+(?:number\s+of\s+)?(?:rows?|records?|entries|items|documents?|docs?|lines?|tuples?)\b",
        "count_rows",
        q_lower,
    )
    agg_fns: list[str] = []
    if re.search(r"\b(count|how many|number of)\s+(?:distinct|unique)\b", q_lower):
        agg_fns.append("COUNT_DISTINCT")
    elif (
        re.search(r"\b(count|how many|number of|breakdown|distribution|frequency)\b", q_lower)
        or "count_rows" in q_for_sum
    ):
        agg_fns.append("COUNT")
    if re.search(r"\b(total|sum)\b", q_for_sum):
        agg_fns.append("SUM")
    if re.search(r"\b(average|avg|mean)\b", q_lower):
        agg_fns.append("AVG")
    if re.search(r"\b(max|maximum|highest|largest|biggest)\b", q_lower):
        agg_fns.append("MAX")
    if re.search(r"\b(min|minimum|lowest|smallest)\b", q_lower):
        agg_fns.append("MIN")

    # Detect explicit row-ranking (`top 5 most expensive products`, `cheapest 10`, `sort by stock`)
    is_row_rank = bool(
        re.search(r"\b(most expensive|cheapest|priciest|sort by|order by)\b", q_lower)
        or (top_m and not agg_fns and not group_exprs)
    )
    if is_row_rank and not group_exprs and all(a in ("MAX", "MIN") for a in agg_fns):
        sort_col = None
        if re.search(r"\b(expensive|cheapest|priciest)\b", q_lower):
            sort_col = _match_column("price cost amount", active_cols, prefer_numeric=True)
        sort_m = re.search(r"\b(?:sort|order)\s+by\s+([a-zA-Z0-9_\s]{2,25}?)(?:\s+(asc|desc|ascending|descending))?(?:\s|$)", q_lower)
        if sort_m:
            sort_col = _match_column(sort_m.group(1), active_cols) or sort_col
            if sort_m.group(2) and sort_m.group(2).startswith("asc"):
                is_bottom = True
        if sort_col is None and mentioned_cols:
            nums = [c for c in mentioned_cols if _is_numeric(c)]
            sort_col = nums[-1] if nums else mentioned_cols[0]
        sort_col = sort_col or _best_default_numeric(active_cols)
        if sort_col:
            direction = "ASC" if is_bottom else "DESC"
            proj_cols = [quote_ident(c.name, dialect) for c in (mentioned_cols if len(mentioned_cols) >= 2 else active_cols[:8])]
            sql = format_select_sql(
                select_exprs=proj_cols,
                table_ref=table_ref,
                join_clause=join_clause,
                dialect=dialect,
                where_clauses=where_clauses,
                order_by=f"{quote_ident(sort_col.name, dialect)} {direction}",
                limit=limit if top_m else min(limit, 50),
            )
            return _finish({
                "sql": sql,
                "table": table.name,
                "kind": "ranked_rows",
                "note": f"Ranked rows by '{sort_col.name}' ({direction}).",
            })

    # Infer aggregation when GROUP BY is specified without explicit agg keyword (e.g. "Top 5 revenue by region")
    if not agg_fns and group_exprs:
        metric_phrase = re.split(r"\b(?:by|per|across|for each)\b", q_lower)[0]
        inferred = _match_column(metric_phrase, active_cols, prefer_numeric=True)
        agg_fns = ["SUM"] if inferred else ["COUNT"]

    if agg_fns:
        metric_phrase = re.split(r"\b(?:by|per|across|for each)\b", q_lower)[0]
        target_num = _match_column(metric_phrase, active_cols, prefer_numeric=True)
        if target_num is None and any(fn not in {"COUNT", "COUNT_DISTINCT"} for fn in agg_fns):
            return _unsupported_response(table, question)
        select_exprs = [se for se, _ in group_exprs]
        gb_exprs = [ge for _, ge in group_exprs]
        order_alias: str | None = None

        for fn in agg_fns:
            if fn == "COUNT":
                alias = "row_count"
                select_exprs.append(f"COUNT(*) AS {quote_ident(alias, dialect)}")
            elif fn == "COUNT_DISTINCT":
                cd_col = mentioned_cols[0] if mentioned_cols else _best_default_dimension(active_cols) or active_cols[0]
                alias = f"distinct_{cd_col.name}"
                select_exprs.append(f"COUNT(DISTINCT {quote_ident(cd_col.name, dialect)}) AS {quote_ident(alias, dialect)}")
            elif target_num:
                alias = f"{fn.lower()}_{target_num.name}"
                select_exprs.append(f"ROUND({fn}({quote_ident(target_num.name, dialect)}), 2) AS {quote_ident(alias, dialect)}")
            else:
                alias = "row_count"
                select_exprs.append(f"COUNT(*) AS {quote_ident(alias, dialect)}")
            order_alias = order_alias or alias

        order_by = f"{quote_ident(order_alias, dialect)} {'ASC' if is_bottom else 'DESC'}" if (gb_exprs and order_alias) else None
        sql = format_select_sql(
            select_exprs=select_exprs,
            table_ref=table_ref,
            join_clause=join_clause,
            dialect=dialect,
            where_clauses=where_clauses,
            group_by=gb_exprs or None,
            having=having_clause,
            order_by=order_by,
            limit=limit,
        )
        return _finish({
            "sql": sql,
            "table": table.name,
            "kind": "aggregate",
            "metric": order_alias,
        })

    # 11. Summary / Overview
    if re.search(r"\b(summary|summarize|overview|stats|statistics)\b", q_lower):
        target_num = _best_default_numeric(active_cols)
        default_dim = _best_default_dimension(active_cols)
        if target_num and default_dim:
            alias = f"sum_{target_num.name}"
            sql = format_select_sql(
                select_exprs=[
                    quote_ident(default_dim.name, dialect),
                    f"COUNT(*) AS {quote_ident('row_count', dialect)}",
                    f"ROUND(SUM({quote_ident(target_num.name, dialect)}), 2) AS {quote_ident(alias, dialect)}",
                ],
                table_ref=table_ref,
                dialect=dialect,
                where_clauses=where_clauses,
                group_by=[quote_ident(default_dim.name, dialect)],
                order_by=f"{quote_ident(alias, dialect)} DESC",
                limit=limit,
            )
            return _finish({"sql": sql, "table": table.name, "kind": "summary", "note": f"Summarized {table.name} grouped by '{default_dim.name}'."})

    # 12. Specific column projection or filtered preview
    if where_clauses or mentioned_cols:
        select_exprs = [quote_ident(c.name, dialect) for c in mentioned_cols] if mentioned_cols else ["*"]
        sql = format_select_sql(
            select_exprs=select_exprs,
            table_ref=table_ref,
            join_clause=join_clause,
            dialect=dialect,
            where_clauses=where_clauses,
            limit=min(limit, 50 if not top_m else limit),
        )
        return _finish({
            "sql": sql,
            "table": table.name,
            "kind": "filtered_select",
            "note": (
                f"Selected {', '.join(c.name for c in mentioned_cols)}."
                if mentioned_cols
                else f"Filtered rows from {table.name}."
            ),
        })

    # 13. Explicit preview
    if re.search(r"\b(show|preview|sample|list|display|all rows|first \d+ rows|view|browse)\b", q_lower):
        sql = format_select_sql(select_exprs=["*"], table_ref=table_ref, dialect=dialect, limit=min(limit, 50 if not top_m else limit))
        return _finish({"sql": sql, "table": table.name, "kind": "preview"})

    # 14. Option A: Local Semantic Intent Matching fallback (zero cloud LLM!)
    sem_intent, sem_score, sem_backend = match_intent_semantic(question, allow_download=allow_embedding_download)
    if sem_intent:
        if sem_intent in ("even_columns", "odd_columns"):
            is_odd = sem_intent == "odd_columns"
            picked = [c for idx, c in enumerate(cols, start=1) if (idx % 2 == 1 if is_odd else idx % 2 == 0)] or list(cols)
            sql = format_select_sql(select_exprs=[quote_ident(c.name, dialect) for c in picked], table_ref=table_ref, dialect=dialect, limit=limit)
            return _finish({"sql": sql, "table": table.name, "kind": "column_subset", "note": f"Semantic match ({sem_backend}, {sem_score}): selected {'odd' if is_odd else 'even'} columns."}, sem_score, sem_backend)
        if sem_intent in ("rank_desc", "rank_asc"):
            num = _best_default_numeric(active_cols)
            if num:
                direction = "DESC" if sem_intent == "rank_desc" else "ASC"
                sql = format_select_sql(
                    select_exprs=[quote_ident(c.name, dialect) for c in active_cols[:8]],
                    table_ref=table_ref,
                    dialect=dialect,
                    order_by=f"{quote_ident(num.name, dialect)} {direction}",
                    limit=min(limit, 10),
                )
                return _finish({"sql": sql, "table": table.name, "kind": "ranked_rows", "note": f"Semantic match ({sem_backend}, {sem_score}): ranked by '{num.name}' {direction}."}, sem_score, sem_backend)
        if sem_intent == "missing_values":
            exprs = [f"SUM(CASE WHEN {quote_ident(c.name, dialect)} IS NULL THEN 1 ELSE 0 END) AS {quote_ident(c.name + '_missing', dialect)}" for c in cols[:25]]
            sql = format_select_sql(select_exprs=exprs, table_ref=table_ref, dialect=dialect, limit=1)
            return _finish({"sql": sql, "table": table.name, "kind": "data_quality", "note": f"Semantic match ({sem_backend}, {sem_score}): checked missing values."}, sem_score, sem_backend)
        if sem_intent == "schema_info":
            meta_rows = [{"position": i, "column_name": c.name, "data_type": c.type, "nullable": c.mode != "REQUIRED"} for i, c in enumerate(cols, start=1)]
            return _finish({"sql": None, "table": table.name, "kind": "schema_info", "rows": meta_rows, "explanation": f"Table '{table.name}' has {len(cols)} columns."}, sem_score, sem_backend)
        if sem_intent == "preview" and re.search(
            r"\b(peek|glimpse|preview|sample|browse|inspect|look at|view|display|show|list|fetch|read)\b",
            q_lower,
        ):
            sql = format_select_sql(select_exprs=["*"], table_ref=table_ref, dialect=dialect, limit=25)
            return _finish({"sql": sql, "table": table.name, "kind": "preview", "note": f"Semantic match ({sem_backend}, {sem_score}): sample preview."}, sem_score, sem_backend)
        if sem_intent in ("agg_avg", "agg_sum", "agg_max", "agg_min"):
            num = _match_column(question, active_cols, prefer_numeric=True)
            if num:
                fn = sem_intent.replace("agg_", "").upper()
                alias = f"{fn.lower()}_{num.name}"
                sql = format_select_sql(select_exprs=[f"ROUND({fn}({quote_ident(num.name, dialect)}), 2) AS {quote_ident(alias, dialect)}"], table_ref=table_ref, dialect=dialect, limit=1)
                return _finish({"sql": sql, "table": table.name, "kind": "aggregate", "note": f"Semantic match ({sem_backend}, {sem_score}): computed {fn}({num.name})."}, sem_score, sem_backend)
        if sem_intent == "agg_count":
            sql = format_select_sql(select_exprs=[f"COUNT(*) AS {quote_ident('row_count', dialect)}"], table_ref=table_ref, dialect=dialect, limit=1)
            return _finish({"sql": sql, "table": table.name, "kind": "aggregate", "note": f"Semantic match ({sem_backend}, {sem_score}): counted rows."}, sem_score, sem_backend)

    # 15. Honest refusal
    return _unsupported_response(table, question, backend=sem_backend)


def _extract_mongo_filter(question: str, cols: tuple[Column, ...]) -> dict[str, Any]:
    """Parse common equality, numeric comparison, regex contains, and null checks into Mongo filter dict."""
    flt: dict[str, Any] = {}
    q_lower = question.lower()
    op_map = {">": "$gt", ">=": "$gte", "<": "$lt", "<=": "$lte", "!=": "$ne", "<>": "$ne", "=": "$eq"}

    for m in re.finditer(
        r"\b([a-zA-Z_][a-zA-Z0-9_\s]{0,25}?)\s*(=|!=|<>|>=|<=|>|<)\s*('[^']*'|\"[^\"]*\"|-?\d+(?:\.\d+)?)\b",
        question,
    ):
        col = _match_column(m.group(1), cols)
        if not col or col.name in flt:
            continue
        raw = m.group(3)
        if (raw.startswith("'") and raw.endswith("'")) or (raw.startswith('"') and raw.endswith('"')):
            val: Any = raw[1:-1]
        elif "." in raw:
            val = float(raw)
        else:
            val = int(raw)
        mop = op_map[m.group(2)]
        flt[col.name] = val if mop == "$eq" else {mop: val}

    for m in re.finditer(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:contains?|includes?|like)\s+'?([a-zA-Z0-9_\- ]{1,30}?)'?(?:\s+(?:and|or|limit|$)|$)", q_lower):
        col = _match_column(m.group(1), cols, prefer_numeric=False)
        if col and col.name not in flt:
            flt[col.name] = {"$regex": re.escape(m.group(2).strip()), "$options": "i"}

    for m in re.finditer(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+is\s+(not\s+)?null\b", q_lower):
        col = _match_column(m.group(1), cols)
        if col and col.name not in flt:
            flt[col.name] = {"$ne": None} if m.group(2) else None

    for m in re.finditer(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s+(?:is|equals?)\s+([a-zA-Z][a-zA-Z0-9_\-]*)\b", q_lower):
        if m.group(2) in ("null", "not", "empty", "missing", "greater", "less", "above", "below", "between", "at"):
            continue
        col = _match_column(m.group(1), cols, prefer_numeric=False)
        if col and col.name not in flt:
            flt[col.name] = {"$regex": f"^{re.escape(m.group(2))}$", "$options": "i"}

    return flt


def parse_question_to_mongo_query(
    question: str,
    schema: SchemaContext,
    max_rows: int = 500,
) -> dict[str, Any]:
    """Deterministically translate plain English into a read-only MongoDB query/pipeline JSON."""
    table = _pick_table(question, schema)
    cols = table.columns
    q_lower = question.lower().strip()
    mongo_filter = _extract_mongo_filter(question, cols)

    limit = min(max_rows, 100)
    top_m = re.search(r"\b(?:top|first|bottom|last)\s+(\d+)\b", q_lower)
    is_bottom = bool(re.search(r"\b(?:bottom|lowest|smallest|cheapest|worst)\b", q_lower))
    if top_m:
        limit = max(1, min(int(top_m.group(1)), max_rows))

    if re.search(r"\b(even|odd)\s+(?:columns?|fields?)\b", q_lower):
        is_odd = bool(re.search(r"\bodd\b", q_lower))
        picked = [c for idx, c in enumerate(cols, start=1) if (idx % 2 == 1 if is_odd else idx % 2 == 0)]
        proj = {c.name: 1 for c in picked}
        if "_id" not in proj:
            proj["_id"] = 0
        spec = {"collection": table.name, "filter": mongo_filter, "projection": proj, "limit": min(limit, 50)}
        return {"sql": json.dumps(spec, indent=2), "table": table.name, "kind": "column_subset", "confidence": 0.95}

    meta = answer_schema_metadata(question, schema, dialect="mongodb")
    if meta is not None:
        return meta

    # Missing / null check
    if re.search(r"\b(null|missing|empty|blank)\s*(values?|cells?|counts?|check)?\b", q_lower):
        or_clauses = [{c.name: None} for c in cols if c.name != "_id"][:15]
        spec = {"collection": table.name, "pipeline": [{"$match": {"$or": or_clauses}}, {"$count": "missing_docs"}, {"$limit": 1}]}
        return {"sql": json.dumps(spec, indent=2), "table": table.name, "kind": "data_quality", "confidence": 0.9}

    # Duplicate check
    if re.search(r"\b(duplicates?|repeated)\b", q_lower):
        target = _match_column(q_lower, cols) or _best_default_dimension(cols) or cols[0]
        pipeline = [
            {"$group": {"_id": f"${target.name}", "count": {"$sum": 1}}},
            {"$match": {"count": {"$gt": 1}}},
            {"$project": {"_id": 0, target.name: "$_id", "count": 1}},
            {"$sort": {"count": -1}},
            {"$limit": limit},
        ]
        return {"sql": json.dumps({"collection": table.name, "pipeline": pipeline}, indent=2), "table": table.name, "kind": "duplicates", "confidence": 0.9}

    # Distinct values
    if re.search(r"\b(distinct|unique)\b", q_lower) and not re.search(r"\b(count|how many|number of)\b", q_lower):
        target = _match_column(q_lower, cols) or _best_default_dimension(cols) or cols[0]
        pipeline = [
            {"$group": {"_id": f"${target.name}"}},
            {"$project": {"_id": 0, target.name: "$_id"}},
            {"$limit": limit},
        ]
        if mongo_filter:
            pipeline.insert(0, {"$match": mongo_filter})
        return {"sql": json.dumps({"collection": table.name, "pipeline": pipeline}, indent=2), "table": table.name, "kind": "distinct", "confidence": 0.9}

    if (mongo_filter or re.search(r"\b(show|preview|sample|list|display|all rows|documents)\b", q_lower)) and not re.search(
        r"\b(sum|total|avg|average|mean|count|how many|min|max|by\s+|breakdown|distribution)\b", q_lower
    ):
        spec = {"collection": table.name, "filter": mongo_filter, "limit": min(limit, 50 if not top_m else limit)}
        return {"sql": json.dumps(spec, indent=2), "table": table.name, "kind": "filtered_select" if mongo_filter else "preview", "confidence": 0.9}

    group_col: Column | None = None
    for gm in re.finditer(
        r"\b(?:by|per|across|for each|grouped by|breakdown of|distribution of)\s+([a-zA-Z0-9_\s]{2,35}?)(?:\s+(?:where|in|for|with|order|top|limit|and|,|$)|$)",
        q_lower,
    ):
        dim = _match_column(gm.group(1).strip(), cols, prefer_numeric=False) or _match_column(gm.group(1).strip(), cols)
        if dim:
            group_col = dim
            break

    q_for_sum = re.sub(
        r"\b(?:total|sum\s+of)\s+(?:number\s+of\s+)?(?:rows?|records?|entries|items|documents?|docs?|lines?|tuples?)\b",
        "count_rows",
        q_lower,
    )
    agg_op: str | None = None
    if re.search(r"\b(average|avg|mean)\b", q_lower):
        agg_op = "$avg"
    elif re.search(r"\b(max|maximum|highest|largest)\b", q_lower):
        agg_op = "$max"
    elif re.search(r"\b(min|minimum|lowest|smallest)\b", q_lower):
        agg_op = "$min"
    elif re.search(r"\b(total|sum)\b", q_for_sum):
        agg_op = "$sum"
    elif (
        re.search(r"\b(count|how many|number of|breakdown|distribution)\b", q_lower)
        or "count_rows" in q_for_sum
    ):
        agg_op = "$count"

    if agg_op is None and not group_col:
        return _unsupported_response(table, question)

    agg_op = agg_op or "$sum"
    agg_alias = "count"
    target_num: Column | None = None
    if agg_op != "$count":
        metric_phrase = re.split(r"\b(?:by|per|across|for each)\b", q_lower)[0]
        target_num = _match_column(metric_phrase, cols, prefer_numeric=True)
        if target_num:
            agg_alias = f"{agg_op.lstrip('$')}_{target_num.name}"
        else:
            return _unsupported_response(table, question)

    agg_expr: Any = {"$sum": 1} if agg_op == "$count" else {agg_op: f"${target_num.name}"}  # type: ignore[union-attr]
    if agg_op == "$count":
        agg_alias = "count"

    group_id: Any = f"${group_col.name}" if group_col else None
    pipeline: list[dict[str, Any]] = []
    if mongo_filter:
        pipeline.append({"$match": mongo_filter})
    pipeline.append({"$group": {"_id": group_id, agg_alias: agg_expr}})
    if group_col:
        pipeline.append({"$project": {"_id": 0, group_col.name: "$_id", agg_alias: 1}})
        pipeline.append({"$sort": {agg_alias: 1 if is_bottom else -1}})
    else:
        pipeline.append({"$project": {"_id": 0, agg_alias: 1}})
    pipeline.append({"$limit": limit})

    spec = {"collection": table.name, "pipeline": pipeline}
    return {"sql": json.dumps(spec, indent=2), "table": table.name, "kind": "aggregate", "metric": agg_alias, "confidence": 0.9}


def explain_rows_offline(
    question: str,
    rows: list[dict[str, Any]],
    sql: str = "",
    note: str | None = None,
) -> str:
    """Deterministic plain-English summary of query results (zero LLM)."""
    if note:
        return f"{note} Returned {len(rows)} row(s)."

    if not rows:
        return "The query ran cleanly and returned 0 matching rows."

    if len(rows) == 1:
        pairs = [f"{k}: {v}" for k, v in rows[0].items()]
        return f"Result — {', '.join(pairs[:6])}."

    cols = list(rows[0].keys())
    num_col = next((c for c in cols if isinstance(rows[0].get(c), (int, float))), None)
    dim_col = next((c for c in cols if c != num_col), cols[0])
    top = rows[0]

    parts = [f"Returned {len(rows)} rows."]
    if num_col and dim_col and dim_col != num_col:
        parts.append(f"Top entry is {dim_col} = '{top.get(dim_col)}' ({num_col}: {top.get(num_col)}).")
        vals = [r[num_col] for r in rows if isinstance(r.get(num_col), (int, float))]
        if vals:
            parts.append(f"Across these {len(vals)} rows, {num_col} ranges from {min(vals):,.2f} to {max(vals):,.2f}.")
    else:
        preview = ", ".join(f"{k}={v}" for k, v in list(top.items())[:4])
        parts.append(f"First row: {preview}.")
    return " ".join(parts)


def generate_suggested_questions(schema: SchemaContext) -> list[str]:
    suggestions: list[str] = []
    for t in schema.tables[:2]:
        num = _best_default_numeric(t.columns)
        dim = _best_default_dimension(t.columns)
        if num and dim:
            suggestions.append(f"Total {num.name.replace('_', ' ')} by {dim.name.replace('_', ' ')} in {t.name}")
            suggestions.append(f"Top 5 {t.name} by {num.name.replace('_', ' ')}")
            suggestions.append(f"Percentage share by {dim.name.replace('_', ' ')}")
        elif dim:
            suggestions.append(f"Count of {t.name} by {dim.name.replace('_', ' ')}")
        suggestions.append(f"Check missing values in {t.name}")
    seen: set[str] = set()
    out: list[str] = []
    for s in suggestions:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out[:6]


def compute_table_insights(
    table: Table,
    execute_fn: Callable[[str], list[dict[str, Any]]],
    dialect: str = "sqlite",
) -> dict[str, Any]:
    if dialect.lower() == "mongodb":
        return _compute_mongo_insights(table, execute_fn)

    tref = format_table_ref(table, dialect)
    insights: list[dict[str, Any]] = []
    charts: list[dict[str, Any]] = []

    cnt_sql = format_select_sql(select_exprs=[f"COUNT(*) AS {quote_ident('total_rows', dialect)}"], table_ref=tref, dialect=dialect, limit=1)
    row_count = table.num_rows
    try:
        cnt_rows = execute_fn(cnt_sql)
        if cnt_rows:
            row_count = int(list(cnt_rows[0].values())[0])
    except Exception:  # noqa: BLE001
        pass

    insights.append({
        "title": "Dataset Scale",
        "value": f"{row_count:,} rows" if row_count is not None else "Unknown rows",
        "detail": f"Table '{table.name}' has {len(table.columns)} columns.",
        "kind": "scale",
    })

    num_cols = [c for c in table.columns if _is_numeric(c) and c.name.lower() not in ("id", "index", "ean")][:3]
    for nc in num_cols:
        qcol = quote_ident(nc.name, dialect)
        sql = format_select_sql(
            select_exprs=[
                f"ROUND(MIN({qcol}), 2) AS {quote_ident('min_val', dialect)}",
                f"ROUND(AVG({qcol}), 2) AS {quote_ident('avg_val', dialect)}",
                f"ROUND(MAX({qcol}), 2) AS {quote_ident('max_val', dialect)}",
                f"ROUND(SUM({qcol}), 2) AS {quote_ident('sum_val', dialect)}",
            ],
            table_ref=tref,
            dialect=dialect,
            limit=1,
        )
        try:
            res = execute_fn(sql)
            if res:
                r = res[0]
                insights.append({
                    "title": nc.name,
                    "value": f"avg {r.get('avg_val')}",
                    "detail": f"min {r.get('min_val')} · max {r.get('max_val')} · sum {r.get('sum_val')}",
                    "kind": "numeric",
                })
        except Exception:  # noqa: BLE001
            continue

    dim_cols = [c for c in table.columns if _is_text(c) and c.name.lower() not in ("id", "description")][:2]
    for dc in dim_cols:
        qcol = quote_ident(dc.name, dialect)
        metric_expr = f"COUNT(*) AS {quote_ident('count', dialect)}"
        order_expr = f"{quote_ident('count', dialect)} DESC"
        if num_cols:
            qnum = quote_ident(num_cols[0].name, dialect)
            metric_expr = f"ROUND(SUM({qnum}), 2) AS {quote_ident(num_cols[0].name, dialect)}"
            order_expr = f"{quote_ident(num_cols[0].name, dialect)} DESC"
        sql = format_select_sql(
            select_exprs=[qcol, metric_expr],
            table_ref=tref,
            dialect=dialect,
            where_clauses=[f"{qcol} IS NOT NULL"],
            group_by=[qcol],
            order_by=order_expr,
            limit=6,
        )
        try:
            rows = execute_fn(sql)
            if rows:
                charts.append({"title": f"Top {dc.name} by {num_cols[0].name if num_cols else 'count'}", "sql": sql, "rows": rows})
        except Exception:  # noqa: BLE001
            continue

    return {"table": table.name, "row_count": row_count, "insights": insights, "charts": charts}


def _compute_mongo_insights(
    table: Table,
    execute_fn: Callable[[str], list[dict[str, Any]]],
) -> dict[str, Any]:
    insights: list[dict[str, Any]] = []
    charts: list[dict[str, Any]] = []

    row_count = table.num_rows
    if row_count is None:
        cnt_q = json.dumps({"collection": table.name, "pipeline": [{"$count": "total_rows"}]})
        try:
            res = execute_fn(cnt_q)
            if res:
                row_count = int(res[0].get("total_rows", 0))
        except Exception:  # noqa: BLE001
            pass

    insights.append({
        "title": "Collection Scale",
        "value": f"{row_count:,} docs" if row_count is not None else "Unknown docs",
        "detail": f"Collection '{table.name}' has {len(table.columns)} sampled fields.",
        "kind": "scale",
    })

    num_cols = [c for c in table.columns if _is_numeric(c) and c.name != "_id"][:3]
    for nc in num_cols:
        q = json.dumps({
            "collection": table.name,
            "pipeline": [
                {"$group": {"_id": None, "min_val": {"$min": f"${nc.name}"}, "avg_val": {"$avg": f"${nc.name}"}, "max_val": {"$max": f"${nc.name}"}, "sum_val": {"$sum": f"${nc.name}"}}},
                {"$limit": 1},
            ],
        })
        try:
            res = execute_fn(q)
            if res:
                r = res[0]
                avg_v = round(r["avg_val"], 2) if isinstance(r.get("avg_val"), (int, float)) else r.get("avg_val")
                insights.append({"title": nc.name, "value": f"avg {avg_v}", "detail": f"min {r.get('min_val')} · max {r.get('max_val')} · sum {r.get('sum_val')}", "kind": "numeric"})
        except Exception:  # noqa: BLE001
            continue

    dim_cols = [c for c in table.columns if _is_text(c) and c.name != "_id"][:2]
    for dc in dim_cols:
        metric_name = num_cols[0].name if num_cols else "count"
        agg_expr = {"$sum": f"${num_cols[0].name}"} if num_cols else {"$sum": 1}
        q = json.dumps({
            "collection": table.name,
            "pipeline": [
                {"$match": {dc.name: {"$ne": None}}},
                {"$group": {"_id": f"${dc.name}", metric_name: agg_expr}},
                {"$project": {"_id": 0, dc.name: "$_id", metric_name: 1}},
                {"$sort": {metric_name: -1}},
                {"$limit": 6},
            ],
        })
        try:
            rows = execute_fn(q)
            if rows:
                charts.append({"title": f"Top {dc.name} by {metric_name}", "sql": q, "rows": rows})
        except Exception:  # noqa: BLE001
            continue

    return {"table": table.name, "row_count": row_count, "insights": insights, "charts": charts}
