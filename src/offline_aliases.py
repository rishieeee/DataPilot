"""Per-source user-approved domain aliases for Offline (No LLM) mode.

Maps business terms (e.g. "active" -> "status = 1", "vip" -> "tier = 'Gold'")
strictly using safe column-operator-literal predicates so no arbitrary SQL can
be injected into offline queries.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.registry import registry_lock, write_registry

ALIASES_PATH = Path(__file__).resolve().parents[1] / "data" / "offline_aliases.json"

_SAFE_PREDICATE_RE = re.compile(
    r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:(=|!=|<>|>=|<=|>|<)\s*('[^']*'|-?\d+(?:\.\d+)?)|IS\s+(?:NOT\s+)?NULL)\s*$",
    re.IGNORECASE,
)


def _norm_term(term: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", term.lower()).strip()


def validate_alias_predicate(expr: str) -> tuple[str, str, str | None]:
    """Validate a safe predicate and return (column_name, operator_sql, literal_or_none)."""
    m = _SAFE_PREDICATE_RE.match(expr or "")
    if not m:
        raise ValueError(
            f"Invalid alias expression {expr!r}. Use '<column> <op> <number_or_single_quoted_string>' or '<column> IS [NOT] NULL'."
        )
    col = m.group(1)
    if m.group(2) is None:
        return col, ("IS NOT NULL" if "NOT" in expr.upper() else "IS NULL"), None
    return col, m.group(2), m.group(3)


def _load_all() -> dict[str, dict[str, str]]:
    if not ALIASES_PATH.exists():
        return {}
    try:
        raw = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def get_source_aliases(source_id: str) -> dict[str, str]:
    if not source_id:
        return {}
    entry = _load_all().get(source_id)
    return dict(entry) if isinstance(entry, dict) else {}


def set_source_aliases(source_id: str, aliases: dict[str, str]) -> dict[str, str]:
    if not source_id or not source_id.strip():
        raise ValueError("source_id is required.")
    cleaned: dict[str, str] = {}
    for term, expr in aliases.items():
        norm = _norm_term(term)
        if not norm:
            raise ValueError(f"Invalid alias term: {term!r}.")
        validate_alias_predicate(expr)
        cleaned[norm] = expr.strip()

    with registry_lock(ALIASES_PATH):
        all_data = _load_all()
        if cleaned:
            all_data[source_id.strip()] = cleaned
        else:
            all_data.pop(source_id.strip(), None)
        write_registry(ALIASES_PATH, all_data)
    return cleaned


def delete_source_aliases(source_id: str) -> bool:
    with registry_lock(ALIASES_PATH):
        all_data = _load_all()
        if source_id not in all_data:
            return False
        del all_data[source_id]
        write_registry(ALIASES_PATH, all_data)
    return True
