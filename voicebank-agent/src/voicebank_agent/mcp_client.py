"""Thin streamable-HTTP MCP client for health checks and dashboard snapshots.

Works with both mcp 1.x (``streamablehttp_client``) and mcp 2.x
(``streamable_http_client``), which renamed the transport helper.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from mcp import ClientSession

try:  # mcp >= 2.0
    from mcp.client.streamable_http import streamable_http_client as _transport

    _MCP_V2 = True
except ImportError:  # mcp 1.x
    from mcp.client.streamable_http import streamablehttp_client as _transport  # type: ignore

    _MCP_V2 = False

from .config import get_settings

log = logging.getLogger(__name__)


class MCPError(RuntimeError):
    pass


@asynccontextmanager
async def mcp_session(url: str | None = None) -> AsyncIterator[ClientSession]:
    url = url or get_settings().mcp_server_url
    async with _transport(url) as streams:
        read, write = streams[0], streams[1]  # mcp 1.x yields a 3-tuple
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def _decode_result(result: Any) -> Any:
    """Turn a CallToolResult into plain JSON-able data."""
    if getattr(result, "isError", False) or getattr(result, "is_error", False):
        texts = [getattr(c, "text", "") for c in getattr(result, "content", []) or []]
        raise MCPError(" ".join(t for t in texts if t) or "MCP tool error")
    structured = getattr(result, "structuredContent", None) or getattr(
        result, "structured_content", None
    )
    if structured is not None:
        # MCPServer wraps non-dict returns as {"result": ...}
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        return structured
    out: list[Any] = []
    for c in getattr(result, "content", []) or []:
        text = getattr(c, "text", None)
        if text is None:
            continue
        try:
            out.append(json.loads(text))
        except (json.JSONDecodeError, TypeError):
            out.append(text)
    if not out:
        return None
    return out[0] if len(out) == 1 else out


async def list_tools(url: str | None = None) -> list[dict[str, Any]]:
    async with mcp_session(url) as s:
        res = await s.list_tools()
        return [
            {"name": t.name, "description": (t.description or "").strip().split("\n")[0]}
            for t in res.tools
        ]


def _declared(tool: Any) -> set[str] | None:
    schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
    props = schema.get("properties") if isinstance(schema, dict) else None
    return set(props) if isinstance(props, dict) else None


def _fit_args(args: dict[str, Any], declared: set[str] | None, optional: set[str]) -> dict[str, Any]:
    """Drop OPTIONAL args (e.g. account_type) that this tool doesn't accept."""
    if declared is None:
        return {k: v for k, v in args.items() if k not in optional}
    return {k: v for k, v in args.items() if k not in optional or k in declared}


OPTIONAL_ARGS = {"account_type"}


async def call_tool(name: str, arguments: dict[str, Any] | None = None, url: str | None = None) -> Any:
    async with mcp_session(url) as s:
        tools = {t.name: t for t in (await s.list_tools()).tools}
        declared = _declared(tools[name]) if name in tools else None
        args = _fit_args(arguments or {}, declared, OPTIONAL_ARGS)
        return _decode_result(await s.call_tool(name, args))


async def call_tools(
    calls: dict[str, tuple[str, dict[str, Any]]], url: str | None = None
) -> dict[str, Any]:
    """Run several tool calls on ONE MCP session. Failures are captured per-key."""
    out: dict[str, Any] = {}
    async with mcp_session(url) as s:
        available = {t.name: t for t in (await s.list_tools()).tools}
        for key, (tool, args) in calls.items():
            if tool not in available:
                out[key] = {"error": f"tool '{tool}' not exposed by MCP server"}
                continue
            try:
                args = _fit_args(args, _declared(available[tool]), OPTIONAL_ARGS)
                out[key] = _decode_result(await s.call_tool(tool, args))
            except Exception as exc:  # noqa: BLE001
                log.warning("MCP tool %s failed: %s", tool, exc)
                out[key] = {"error": str(exc)}
    return out


async def health_check(url: str | None = None, timeout: float | None = None) -> dict[str, Any]:
    settings = get_settings()
    url = url or settings.mcp_server_url
    try:
        tools = await asyncio.wait_for(list_tools(url), timeout or settings.mcp_timeout_seconds)
    except Exception as exc:  # noqa: BLE001
        return {"connected": False, "url": url, "error": f"{type(exc).__name__}: {exc}", "tool_count": 0, "tools": []}
    return {
        "connected": True,
        "url": url,
        "tool_count": len(tools),
        "expected_tool_count": settings.mcp_expected_tool_count,
        "all_tools_present": len(tools) >= settings.mcp_expected_tool_count,
        "tools": [t["name"] for t in tools],
    }