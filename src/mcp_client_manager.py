"""MCP Client Manager: connect external MCP servers (stdio or HTTP/SSE) to query massive datasets."""

from __future__ import annotations

import asyncio
import json
from src.registry import registry_lock, write_registry
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from src.config import get_settings

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

MCP_SERVERS_PATH = Path(__file__).resolve().parents[1] / "data" / "mcp_connections.json"


class McpClientError(Exception):
    """Raised when connecting to or invoking a remote MCP server fails."""


def _load_all() -> dict[str, dict[str, Any]]:
    if not MCP_SERVERS_PATH.exists():
        return {}
    try:
        return json.loads(MCP_SERVERS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise McpClientError("Cannot read the MCP registry.") from exc


def _save_all(data: dict[str, dict[str, Any]]) -> None:
    MCP_SERVERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_registry(MCP_SERVERS_PATH, data)


BUILTIN_ID = "mcp_builtin_data_bridge"


def _public_server(cfg: dict[str, Any]) -> dict[str, Any]:
    return {k: cfg[k] for k in (
        "server_id", "name", "transport", "tools", "resources", "query_tool",
        "sql_arg", "dialect", "created_at",
    ) if k in cfg}


def _build_transport(cfg: dict[str, Any]):
    # Recheck persisted definitions on every use, including pre-upgrade records.
    if cfg.get("transport") == "stdio":
        if cfg.get("server_id") != BUILTIN_ID:
            raise McpClientError("Only the built-in bridge may use stdio.")
        return StdioTransport(
            command=sys.executable, args=["-m", "mcp_server.data_mcp"],
            cwd=str(Path(__file__).resolve().parents[1]),
        )
    url = cfg.get("url", "")
    if cfg.get("transport") not in {"http", "sse"} or url not in get_settings().datapilot_mcp_urls:
        raise McpClientError("Endpoint is not in DATAPILOT_MCP_URLS.")
    parsed = urlsplit(url)
    if (parsed.scheme not in {"https", "http"} or not parsed.hostname
            or parsed.username is not None or parsed.query or parsed.fragment):
        raise McpClientError("Use an approved HTTP/S endpoint without credentials or query strings.")
    return url


def _run_async(coro):
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


async def _inspect_async(cfg: dict[str, Any]) -> dict[str, Any]:
    transport = _build_transport(cfg)
    async with Client(transport, timeout=20.0) as client:
        tools = await client.list_tools()
        try:
            resources = await client.list_resources()
        except Exception:  # noqa: BLE001
            resources = []
        return {
            "tools": [
                {
                    "name": t.name,
                    "description": t.description or "",
                    "input_schema": getattr(t, "input_schema", None) or {},
                }
                for t in tools
            ],
            "resources": [
                {
                    "uri": str(r.uri),
                    "name": r.name or str(r.uri),
                    "description": r.description or "",
                }
                for r in resources
            ],
        }


async def _call_tool_async(cfg: dict[str, Any], tool_name: str, arguments: dict[str, Any]) -> Any:
    transport = _build_transport(cfg)
    async with Client(transport, timeout=30.0) as client:
        result = await client.call_tool(tool_name, arguments)
        # Normalize fastmcp CallToolResult across versions
        if hasattr(result, "data") and result.data is not None:
            return result.data
        content = getattr(result, "content", result)
        texts: list[str] = []
        if isinstance(content, list):
            for item in content:
                txt = getattr(item, "text", None)
                if txt is not None:
                    texts.append(txt)
        joined = "\n".join(texts).strip()
        if joined:
            try:
                return json.loads(joined)
            except json.JSONDecodeError:
                return {"text": joined}
        return {"raw": str(result)}


def register_or_test_mcp_server(payload: dict[str, Any], save: bool = True) -> dict[str, Any]:
    cfg = {
        "server_id": payload.get("server_id") or f"mcp_{uuid.uuid4().hex[:8]}",
        "name": (payload.get("name") or "MCP Data Server").strip(),
        "transport": (payload.get("transport") or "stdio").lower(),
        "url": payload.get("url") or "",
        "query_tool": payload.get("query_tool") or "",
        "sql_arg": payload.get("sql_arg") or "sql",
        "dialect": payload.get("dialect") or "sqlite",
        "created_at": time.time(),
    }
    try:
        discovered = _run_async(_inspect_async(cfg))
    except McpClientError:
        raise
    except Exception as exc:
        raise McpClientError("MCP discovery failed.") from exc

    cfg["tools"] = discovered["tools"]
    cfg["resources"] = discovered["resources"]

    # Auto-detect likely query tool if not specified
    if not cfg["query_tool"] and cfg["tools"]:
        preferred = ("execute_read_only_sql", "read_query", "query", "execute_sql", "run_sql", "query_semantic_metric")
        names = [t["name"] for t in cfg["tools"]]
        cfg["query_tool"] = next((p for p in preferred if p in names), names[0])

    if save:
        with registry_lock(MCP_SERVERS_PATH):
            all_mcp = _load_all()
            all_mcp[cfg["server_id"]] = cfg
            _save_all(all_mcp)
    return _public_server(cfg)


def add_builtin_bridge_preset() -> dict[str, Any]:
    """Register the built-in Data & DB MCP Bridge (mcp_server.data_mcp)."""
    return register_or_test_mcp_server({
        "server_id": "mcp_builtin_data_bridge",
        "name": "Local Data & DB MCP Bridge",
        "transport": "stdio",
        "query_tool": "execute_read_only_sql",
        "sql_arg": "sql",
        "dialect": "sqlite",
    })


def list_mcp_servers() -> list[dict[str, Any]]:
    items = list(_load_all().values())
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return [_public_server(item) for item in items]


def get_mcp_server(server_id: str) -> dict[str, Any] | None:
    return _load_all().get(server_id)


def delete_mcp_server(server_id: str) -> bool:
    with registry_lock(MCP_SERVERS_PATH):
        all_mcp = _load_all()
        if server_id not in all_mcp:
            return False
        del all_mcp[server_id]
        _save_all(all_mcp)
    return True


def call_mcp_tool(server_id: str, tool_name: str, arguments: dict[str, Any]) -> Any:
    cfg = get_mcp_server(server_id)
    if not cfg:
        raise McpClientError(f"MCP server '{server_id}' not found.")
    if tool_name not in {t["name"] for t in cfg.get("tools", [])}:
        raise McpClientError("Tool is not registered for this server.")
    try:
        return _run_async(_call_tool_async(cfg, tool_name, arguments))
    except Exception as exc:  # noqa: BLE001
        raise McpClientError("MCP tool invocation failed.") from exc
