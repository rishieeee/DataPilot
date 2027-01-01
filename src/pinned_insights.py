"""Saved / Pinned Insights Dashboard store (file-locked local JSON)."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from src.registry import registry_lock, write_registry

PINS_PATH = Path(__file__).resolve().parents[1] / "data" / "pinned_insights.json"


def _load_all() -> dict[str, dict[str, Any]]:
    if not PINS_PATH.exists():
        return {}
    try:
        raw = json.loads(PINS_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def list_pins(source_id: str | None = None) -> list[dict[str, Any]]:
    items = list(_load_all().values())
    if source_id is not None:
        items = [p for p in items if p.get("source_id") == source_id]
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return items


def get_pin(pin_id: str) -> dict[str, Any] | None:
    return _load_all().get(pin_id)


def create_pin(payload: dict[str, Any]) -> dict[str, Any]:
    pin_id = f"pin_{uuid.uuid4().hex[:8]}"
    record = {
        "pin_id": pin_id,
        "title": (payload.get("title") or payload.get("question") or "Pinned Insight").strip()[:120],
        "question": (payload.get("question") or "").strip(),
        "sql": (payload.get("sql") or "").strip(),
        "source_type": payload["source_type"],
        "source_id": payload.get("source_id"),
        "source_name": (payload.get("source_name") or "").strip(),
        "dialect": payload.get("dialect") or "sqlite",
        "created_at": time.time(),
    }
    if not record["sql"]:
        raise ValueError("Only insights with an executable SQL/pipeline query can be pinned.")
    with registry_lock(PINS_PATH):
        all_pins = _load_all()
        all_pins[pin_id] = record
        write_registry(PINS_PATH, all_pins)
    return record


def delete_pin(pin_id: str) -> bool:
    with registry_lock(PINS_PATH):
        all_pins = _load_all()
        if pin_id not in all_pins:
            return False
        del all_pins[pin_id]
        write_registry(PINS_PATH, all_pins)
    return True
