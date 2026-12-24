"""FastAPI app for the Meridian Works HR assistant.

  uvicorn app.main:app --port 8000          (local)
  uvicorn app.main:app --host 0.0.0.0 --port $PORT   (Render / Railway)

Endpoints: GET / (chat UI), POST /chat, POST /confirm, POST /cancel, GET /health, GET /tools, GET /employees.
The MCP server is started as a child process (stdio) or reached over HTTP (MCP_SERVER_URL), and the connection is
kept open for the life of the app.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent.mcp_client import MCPClient
from agent.orchestrator import HRAgent
from mcp_server import data
from rag import config
from rag.index import ensure_index, index_files_present, list_documents

log = logging.getLogger("hr-assistant")
STATIC = Path(__file__).parent / "static"
VERSION = "1.0.0"
MAX_CONCURRENT_TURNS = 4


class UTF8JSONResponse(JSONResponse):
    """Declare the charset so clients that default to Latin-1 (Windows PowerShell) still show characters like § correctly."""
    media_type = "application/json; charset=utf-8"


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    employee_id: str | None = Field(default=None, pattern=r"^[Ee]\d{3}$")
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)


class ActionRequest(BaseModel):
    action_id: str = Field(min_length=4, max_length=40)
    employee_id: str | None = Field(default=None, pattern=r"^[Ee]\d{3}$")


def _clip(value, n: int = 400):
    if isinstance(value, str):
        return value if len(value) <= n else value[:n] + "…"
    if isinstance(value, dict):
        return {k: _clip(v, n) for k, v in value.items()}
    if isinstance(value, list):
        return [_clip(v, n) for v in value[:20]]
    return value


def shape(out: dict) -> dict:
    """What the browser receives: the answer, evidence, a concise trace, and any action waiting for the user."""
    tool_trace = [{"tool": s["tool"], "arguments": _clip(s["arguments"]), "ok": s["ok"], "duration_ms": s["duration_ms"],
                   "summary": s["result_summary"], "origin": s.get("origin", "model")}
                  for s in out["trace"] if s["type"] == "tool_call"]
    return {"answer": out["answer"], "citations": out["citations"], "unverified_citations": out["unverified_citations"],
            "tool_trace": tool_trace, "trace": _clip([s for s in out["trace"] if s["type"] != "request"]),
            "pending_actions": out["pending_actions"], "artifacts": out["artifacts"], "escalation": out["escalation"],
            "clarification": out["clarification"], "refused": out["refused"], "degraded": out["degraded"],
            "intent": out["intent"], "latency_ms": out["latency_ms"]}


class RateLimiter:
    """Small in-memory per-client limiter that protects the (paid) LLM key from loops and abuse."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.time()
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise HTTPException(429, f"Too many requests. Limit is {self.per_minute} per minute; please wait a moment.")
        q.append(now)


def create_app(chat_fn=None, rate_limit_per_minute: int | None = None) -> FastAPI:
    limiter = RateLimiter(rate_limit_per_minute or int(os.getenv("RATE_LIMIT_PER_MIN", "30")))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.started = time.time()
        app.state.sem = asyncio.Semaphore(MAX_CONCURRENT_TURNS)
        app.state.mcp_error = None
        t0 = time.time()
        if not index_files_present():
            await asyncio.to_thread(ensure_index)               # normally a no-op: the index is built at deploy time
        mcp = MCPClient()
        app.state.mcp = mcp
        try:
            await mcp.__aenter__()
        except Exception as e:  # noqa: BLE001 - keep serving; /health will report the problem and the agent degrades gracefully
            app.state.mcp_error = f"{type(e).__name__}: {e}"
            log.error("MCP connection failed at startup: %s", app.state.mcp_error)
        app.state.agent = HRAgent(mcp, chat_fn=chat_fn)
        # Load the embedding model inside the MCP server now (it lives only there), so the first user is not the one waiting.
        if not app.state.mcp_error:
            w0 = time.time()
            await mcp.call_tool("search_policy_documents", {"query": "warm up", "top_k": 1})
            app.state.warmup_ms = round((time.time() - w0) * 1000)
        log.info("ready in %s ms (MCP warm-up %s ms)", round((time.time() - app.state.started) * 1000), getattr(app.state, "warmup_ms", None))
        try:
            yield
        finally:
            await mcp.__aexit__(None, None, None)

    app = FastAPI(title="Meridian Works HR Assistant", version=VERSION, lifespan=lifespan,
                  default_response_class=UTF8JSONResponse)

    def client_key(request: Request) -> str:
        fwd = request.headers.get("x-forwarded-for", "")
        return fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")

    def check_employee(eid: str | None) -> str | None:
        if not eid:
            return None
        eid = eid.upper()
        if not data.get_employee(eid):
            raise HTTPException(404, f"Unknown employee ID {eid}.")
        return eid

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/status", include_in_schema=False)
    async def status_page():
        """Overview page: is each part up, plus the MCP tool catalogue. (/health has the detailed numbers.)"""
        return FileResponse(STATIC / "status.html")

    @app.get("/health")
    async def health(request: Request, format: str = ""):
        """JSON health check. A browser (Accept: text/html) gets the graphical page instead, which reads this same
        endpoint; CI, curl and Render send no text/html, so they still get JSON. ?format=json forces JSON."""
        if format.lower() != "json" and "text/html" in request.headers.get("accept", ""):
            return FileResponse(STATIC / "health.html", headers={"Vary": "Accept"})
        mcp: MCPClient = app.state.mcp
        t0 = time.time()
        mcp_ok = await mcp.ping()
        if not mcp_ok and not app.state.mcp_error:
            try:  # one quiet reconnect attempt so a restarted tool server heals itself
                await mcp.reconnect()
                mcp_ok = await mcp.ping()
            except Exception as e:  # noqa: BLE001
                app.state.mcp_error = f"{type(e).__name__}: {e}"
        ready = index_files_present() and mcp_ok
        docs = list_documents() if ready else []
        body = {
            "status": "ok" if (mcp_ok and ready) else "degraded", "version": VERSION,
            "commit": (os.getenv("RENDER_GIT_COMMIT") or os.getenv("GIT_COMMIT") or "")[:7],
            "uptime_seconds": round(time.time() - app.state.started),
            "mcp": {"connected": mcp_ok, "transport": mcp.transport, "tools": len(mcp.tools),
                    "ping_ms": round((time.time() - t0) * 1000), "error": None if mcp_ok else app.state.mcp_error},
            "index": {"ready": ready, "documents": len(docs), "chunks": sum(d["chunks"] for d in docs)},
            "llm": {"configured": bool(config.LLM_API_KEY), "model": config.LLM_MODEL},
            "demo_date": data.today().isoformat(),
        }
        return UTF8JSONResponse(body, status_code=200 if body["status"] == "ok" else 503, headers={"Vary": "Accept"})

    @app.get("/tools")
    async def tools(request: Request, format: str = ""):
        """Tool discovery: what the MCP server exposes (this is what the agent sees). JSON for programs; a browser
        (Accept: text/html) gets a readable table of the same fields. ?format=json forces JSON."""
        if format.lower() != "json" and "text/html" in request.headers.get("accept", ""):
            return FileResponse(STATIC / "tools.html", headers={"Vary": "Accept"})
        return UTF8JSONResponse({"transport": app.state.mcp.transport,
                                 "tools": [{"name": t["name"], "description": t.get("description", "")} for t in app.state.mcp.tools]},
                                headers={"Vary": "Accept"})

    @app.get("/employees")
    async def employees():
        """Demo sign-in list. A real deployment would use SSO instead of a dropdown."""
        emps = list(data.employees().values())
        return {"employees": [{"employee_id": e["employee_id"], "name": e["name"], "title": e["title"]} for e in emps]}

    @app.post("/chat")
    async def chat(req: ChatRequest, request: Request):
        limiter.check(client_key(request))
        eid = check_employee(req.employee_id)
        history = [m.model_dump() for m in req.history]
        async with app.state.sem:
            out = await app.state.agent.run_turn(req.message, history, eid)
        log.info("chat intent=%s tools=%s latency=%sms", out["intent"], [t["tool"] for t in out["tool_calls"]], out["latency_ms"])
        return shape(out)

    @app.post("/confirm")
    async def confirm(req: ActionRequest, request: Request):
        limiter.check(client_key(request))
        eid = check_employee(req.employee_id)
        return shape(await app.state.agent.confirm_action(req.action_id, eid))

    @app.post("/cancel")
    async def cancel(req: ActionRequest, request: Request):
        limiter.check(client_key(request))
        return {"cancelled": app.state.agent.cancel_action(req.action_id)}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
