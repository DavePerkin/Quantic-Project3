"""MCP client used by the agent: starts or connects to the HR MCP server, discovers its tools, calls them.

Transport is chosen by configuration:
- MCP_SERVER_URL set     -> connect to a remote server over Streamable HTTP (e.g. http://host:8001/mcp)
- otherwise              -> launch mcp_server/server.py as a subprocess and talk over stdio

The connection is owned by one background task. (MCP transports use task groups that must be opened and
closed by the same task, so a web app can safely call connect/reconnect from any request handler.)
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent
CALL_TIMEOUT_SECONDS = float(os.getenv("MCP_CALL_TIMEOUT", "30"))


def simplify_schema(node):
    """Make an MCP/JSON schema friendlier to LLM function calling: drop titles, collapse
    'string or null' unions to the plain type, and turn a single 'const' into an enum."""
    if isinstance(node, list):
        return [simplify_schema(x) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: simplify_schema(v) for k, v in node.items() if k != "title"}
    any_of = out.get("anyOf")
    if any_of:
        non_null = [x for x in any_of if x.get("type") != "null"]
        if len(non_null) == 1:
            out.pop("anyOf")
            out = {**non_null[0], **{k: v for k, v in out.items() if k != "default" or v is not None}}
    if "const" in out:
        out["enum"] = [out.pop("const")]
    if out.get("default") is None and "default" in out:
        out.pop("default")
    return out


def _attr(obj, *names):
    for n in names:
        if hasattr(obj, n):
            return getattr(obj, n)
    return None


class MCPClient:
    def __init__(self, server_url: str | None = None):
        self.server_url = server_url or os.getenv("MCP_SERVER_URL")
        self.session: ClientSession | None = None
        self.tools: list[dict] = []
        self._task: asyncio.Task | None = None
        self._ready: asyncio.Event | None = None
        self._stop: asyncio.Event | None = None
        self._error: BaseException | None = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ lifecycle
    @property
    def transport(self) -> str:
        return "streamable-http" if self.server_url else "stdio"

    async def __aenter__(self) -> "MCPClient":
        await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def _runner(self) -> None:
        try:
            async with AsyncExitStack() as stack:
                if self.server_url:
                    from mcp.client.streamable_http import streamable_http_client

                    streams = await stack.enter_async_context(streamable_http_client(self.server_url))
                    read, write = streams[0], streams[1]
                else:
                    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"],
                                                   env=dict(os.environ), cwd=str(ROOT))
                    read, write = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                self.session = session
                await self.refresh_tools()
                self._ready.set()
                await self._stop.wait()
        except BaseException as e:  # noqa: BLE001 - surfaced to connect()
            self._error = e
            self._ready.set()
        finally:
            self.session = None

    async def connect(self) -> None:
        async with self._lock:
            if self._task and not self._task.done() and self.session:
                return
            self._error, self._ready, self._stop = None, asyncio.Event(), asyncio.Event()
            self._task = asyncio.create_task(self._runner())
            await self._ready.wait()
            if self._error is not None or self.session is None:
                err = self._error
                self._task = None
                raise ConnectionError(f"Could not connect to the MCP server: {err!r}")

    async def close(self) -> None:
        if self._task:
            self._stop.set()
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except Exception:  # noqa: BLE001
                self._task.cancel()
            self._task = None
        self.session = None

    async def reconnect(self) -> None:
        await self.close()
        await self.connect()

    async def ping(self) -> bool:
        """True if the server answers a tool-list request."""
        if not self.session:
            return False
        try:
            await asyncio.wait_for(self.session.list_tools(), timeout=10)
            return True
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------ tools
    async def refresh_tools(self) -> list[dict]:
        """Tool discovery: ask the server which tools it offers (names, descriptions, JSON schemas)."""
        res = await self.session.list_tools()
        self.tools = [{"name": t.name, "description": t.description or "",
                       "input_schema": _attr(t, "input_schema", "inputSchema") or {}} for t in res.tools]
        return self.tools

    def openai_tools(self, only: set[str] | None = None) -> list[dict]:
        """Tool definitions in the OpenAI function-calling format, built from the discovered MCP schemas."""
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                   "parameters": simplify_schema(t["input_schema"])}}
                for t in self.tools if only is None or t["name"] in only]

    async def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        """Call a tool through MCP and return its result as a dict. Failures come back as {'ok': False, ...}."""
        if not self.session:
            return {"ok": False, "error_code": "mcp_unavailable", "message": "MCP server is not connected."}
        try:
            res = await asyncio.wait_for(self.session.call_tool(name, arguments or {}), timeout=CALL_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            return {"ok": False, "error_code": "mcp_timeout", "message": f"Tool {name} timed out."}
        except Exception as e:  # noqa: BLE001 - server crashed, connection lost
            return {"ok": False, "error_code": "mcp_unavailable", "message": f"MCP call failed: {e}"}
        structured = _attr(res, "structured_content", "structuredContent")
        is_error = _attr(res, "is_error", "isError")
        text = "".join(getattr(c, "text", "") for c in (res.content or []))
        if is_error:
            return {"ok": False, "error_code": "tool_error", "message": text or "tool reported an error"}
        if isinstance(structured, dict):
            if set(structured) == {"result"} and isinstance(structured["result"], dict):
                return structured["result"]
            return structured
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"ok": True, "text": text}
