"""MCP client used by the agent: starts or connects to the HR MCP server, discovers its tools, calls them.

Transport is chosen by configuration:
- MCP_SERVER_URL set     -> connect to a remote server over Streamable HTTP (e.g. http://host:8001/mcp)
- otherwise              -> launch mcp_server/server.py as a subprocess and talk over stdio
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


def _attr(obj, *names):
    for n in names:
        if hasattr(obj, n):
            return getattr(obj, n)
    return None


class MCPClient:
    def __init__(self, server_url: str | None = None):
        self.server_url = server_url or os.getenv("MCP_SERVER_URL")
        self.session: ClientSession | None = None
        self._stack = AsyncExitStack()
        self.tools: list[dict] = []

    async def __aenter__(self) -> "MCPClient":
        await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def connect(self) -> None:
        if self.server_url:
            from mcp.client.streamable_http import streamable_http_client

            streams = await self._stack.enter_async_context(streamable_http_client(self.server_url))
            read, write = streams[0], streams[1]
        else:
            params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"],
                                           env=dict(os.environ), cwd=str(ROOT))
            read, write = await self._stack.enter_async_context(stdio_client(params))
        self.session = await self._stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        await self.refresh_tools()

    async def close(self) -> None:
        await self._stack.aclose()
        self.session = None

    async def refresh_tools(self) -> list[dict]:
        """Tool discovery: ask the server which tools it offers (names, descriptions, JSON schemas)."""
        res = await self.session.list_tools()
        self.tools = [{"name": t.name, "description": t.description or "",
                       "input_schema": _attr(t, "input_schema", "inputSchema") or {}} for t in res.tools]
        return self.tools

    def openai_tools(self) -> list[dict]:
        """Tool definitions in the OpenAI function-calling format, built from the discovered MCP schemas."""
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                   "parameters": t["input_schema"]}} for t in self.tools]

    async def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        """Call a tool through MCP and return its result as a dict. Failures come back as {'ok': False, ...}."""
        try:
            res = await self.session.call_tool(name, arguments or {})
        except Exception as e:  # server crashed, timeout, connection lost
            return {"ok": False, "error_code": "mcp_unavailable", "message": f"MCP call failed: {e}"}
        structured = _attr(res, "structured_content", "structuredContent")
        is_error = _attr(res, "is_error", "isError")
        text = "".join(getattr(c, "text", "") for c in (res.content or []))
        if is_error:
            return {"ok": False, "error_code": "tool_error", "message": text or "tool reported an error"}
        if isinstance(structured, dict):
            return structured.get("result", structured) if set(structured) == {"result"} and isinstance(
                structured["result"], dict) else structured
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"ok": True, "text": text}
