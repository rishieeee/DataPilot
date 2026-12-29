"""Coordinate JSON registry updates across workers sharing a local filesystem."""
import json
import tempfile
from pathlib import Path

from filelock import FileLock


def registry_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    return FileLock(str(path) + ".lock", timeout=15)


def write_registry(path: Path, records: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    pending = Path(handle.name)
    try:
        with handle:
            json.dump(records, handle, indent=2)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
