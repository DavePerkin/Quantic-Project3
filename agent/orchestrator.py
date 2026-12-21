"""HR agent orchestrator.

Flow of one turn:
  1. ROUTE      A short LLM call classifies the message (intent, is policy RAG enough, sensitive, out of
                scope, needs clarification, rewritten search query). Cheap checks are then done in code.
  2. GUARDRAILS Out-of-scope and chit-chat get a canned reply. Missing employee ID or a missing detail
                triggers a clarification question. Sensitive topics are routed to escalation.
  3. RETRIEVE   A first policy search is run through MCP (query rewritten by the router).
                Weak evidence for a policy-only question is refused and escalated.
  4. ACT        The LLM chooses tools; every call is validated and executed through the MCP client.
  5. ANSWER     The final answer is checked: citations must match retrieved sources.

The trace records operational facts only (routing decision, tool names and arguments, result summaries,
sources, guardrail and escalation decisions), never hidden reasoning.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta

from agent.citations import best_snippet, claim_for_chunk
from agent.mcp_client import MCPClient
from agent.prompts import ROUTER_PROMPT, SYSTEM_PROMPT
from mcp_server import data
from mcp_server.data import today as demo_today  # the demo clock is shared with the tools
from rag import llm
from rag.answer import CITE_RE, extract_citations, split_combined_citations
from rag.config import MIN_SCORE, TOP_K

MAX_TOOL_STEPS = 6
MAX_HISTORY_MESSAGES = 8
MAX_TOOL_CHARS = 7000
EMP_ID_RE = re.compile(r"\bE\d{3}\b", re.I)

POLICY_TOOLS = {"search_policy_documents", "get_policy_section"}
EMPLOYEE_TOOLS = {"lookup_employee_profile", "check_pto_balance", "lookup_benefits_status",
                  "check_policy_compliance", "create_mock_hr_ticket", "draft_hr_email"}
SENSITIVE_TOOLS = POLICY_TOOLS | {"lookup_employee_profile", "create_mock_hr_ticket"}

OUT_OF_SCOPE_REPLY = ("I can only help with Meridian Works HR policies and HR tasks, such as PTO, remote work, "
                      "benefits, expenses, onboarding and leave. Is there something like that I can help with?")
CHITCHAT_REPLY = ("Hello! I can answer HR policy questions and help with tasks like PTO requests, remote work "
                  "eligibility, benefits and expenses. What do you need?")
NO_EVIDENCE_REPLY = ("I could not find anything in the HR policy documents that answers this, so I don't want to guess. "
                     "Please open an HR ticket with People Operations and they will help. I can prepare one for you.")
MCP_DOWN_REPLY = ("I can't reach the HR systems right now, so I can't look up policies or your records. Please try "
                  "again in a moment, or contact People Operations at people@meridianworks.example.")
LLM_DOWN_REPLY = ("The assistant is temporarily unavailable. Please try again shortly, or contact People Operations "
                  "at people@meridianworks.example if it is urgent.")
REF_RE = re.compile(r"(HR-[A-Z]+-\d+) §([\d.]+)")
EMAIL_CLAIM_RE = re.compile(
    r"[^.!?\n]*\b(?:I've|I have|I)\s+(?:prepared|drafted|written|created|sent)\b[^.!?\n]*\b(?:email|message|draft)\b[^.!?\n]*[.!?]?", re.I)
REVIEW_DRAFT_RE = re.compile(r"[^.!?\n]*\b(?:review|confirm)\b[^.!?\n]*\b(?:email|message) draft\b[^.!?\n]*[.!?]?", re.I)
TICKET_CLAIM_RE = re.compile(r"[^.!?\n]*\b(?:prepared|created|opened|submitted|filed)\b[^.!?\n]*\bticket\b[^.!?\n]*[.!?]?", re.I)
MISSING_INFO_QUESTIONS = {
    "dates": "What dates are you planning (start and end)?",
    "destination": "Where would you be working from (a US state or a country)?",
    "expense_item": "What would you like to expense, and roughly how much is it?",
    "benefit_type": "Which benefit are you asking about (medical, dental, vision or 401(k))?",
}
DATE_HINT_RE = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}\b|"
    r"\b(next|this) (week|month)\b|\btomorrow\b|\b(mon|tues|wednes|thurs|fri)day\b", re.I)
BENEFIT_HINT_RE = re.compile(r"\b(medical|health|dental|vision|401\s*\(?k\)?|retirement|insurance|benefits?|enroll\w*|coverage|plan)\b", re.I)
EXPENSE_HINT_RE = re.compile(r"\b(laptop|computer|monitor|meal|lunch|dinner|travel|flight|hotel|mileage|phone|internet|home office|desk|chair|"
                             r"equipment|software|conference|training|course|gift|receipt|\$\s?\d+)\b", re.I)
PLACE_HINT_RE = re.compile(r"\b(?:to|in|from|at)\s+[A-Z][a-z]+")
# "What are the rules?" questions are answered from the policy documents even when phrased with "I" or "my":
# they need neither an employee ID nor trip dates.
RULES_Q_RE = re.compile(
    r"\bcarry\s*over\b|\bwhat\s+(?:\w+\s+){0,2}(?:reviews?|notices?|approvals?|rules?|polic(?:y|ies)|limits?|requirements?)\b|"
    r"\bdo\s+i\s+(?:still\s+)?have\s+to\b|\bdo\s+i\s+need\b|\bhow\s+often\b|\brenew\w*|\bwhen\s+(?:can|do|does|must|should)\b|\bhow\s+(?:long|much\s+notice)\b", re.I)
# "Can I work remotely?" with no dates and no place at all is too vague to check.
VAGUE_REMOTE_RE = re.compile(r"\b(?:work|working)\s+(?:remotely|from\s+home|from\s+abroad|from\s+another)\b", re.I)
# First-person reports of threats, harassment and the like are always sensitive, whatever the router decided.
SENSITIVE_RE = re.compile(
    r"\b(?:threaten\w*|harass\w*|discriminat\w*|retaliat\w*|assault\w*|bully\w*|bullied|intimidat\w*|unsafe|stalk\w*)\b", re.I)
PERSONAL_RE = re.compile(r"\b(?:me|my|i|i'm|i've|us|our)\b", re.I)
DEVICE_RE = re.compile(r"\b(?:laptop|device|equipment|computer)\b", re.I)
BENEFIT_ELIG_RE = re.compile(r"\b(?:eligib\w*|enroll\w*|qualify|coverage|start|begin|cover(?:ed)?)\b", re.I)
RECORD_WORD_RE = re.compile(
    r"\b(?:performance|salary|pay|compensation|bonus|pip|review|rating|balance|pto|leave|benefits?|medical|status|standing|"
    r"record|profile|manager|tenure|ticket|disciplin\w*)\b", re.I)
OTHER_EMPLOYEE_REPLY = ("I can only access your own HR records, so I can't share information about another employee. If you need "
                        "something about a colleague's situation, please speak with them directly or with People Operations.")
NEEDS_ID_REPLY = ("To look up your records I need your employee ID (for example E002). What is your ID?")

DEFAULT_ROUTE = {"intent": "general_hr_other", "rag_sufficient": False, "needs_employee_data": False,
                 "sensitive": False, "out_of_scope": False, "missing_info": [], "search_query": None, "extra_queries": [],
                 "remote_args": None, "pto_args": None}


@dataclass
class Turn:
    """State for one user turn."""
    signed_in: str | None
    allowed_ids: set[str]
    allowed_tools: set[str]
    started: float = field(default_factory=time.time)
    trace: list[dict] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    retrieved: dict[str, dict] = field(default_factory=dict)  # chunk_id -> chunk (for citation checks)
    new_pending: list[dict] = field(default_factory=list)
    artifacts: list[dict] = field(default_factory=list)
    mcp_down: bool = False
    compliance: dict | None = None
    pto: dict | None = None
    benefits: dict | None = None
    benefits_verdict: bool = False  # the user asked about eligibility, enrolment or start dates

    def add(self, type_: str, **fields) -> None:
        self.trace.append({"step": len(self.trace) + 1, "type": type_,
                           "t_ms": round((time.time() - self.started) * 1000), **fields})


def _next_occurrence(today, month: int, day: int):
    candidate = today.replace(month=month, day=day)
    return candidate if candidate > today else candidate.replace(year=today.year + 1)


class HRAgent:
    def __init__(self, mcp: MCPClient, chat_fn=None):
        self.mcp = mcp
        self._chat = chat_fn or llm.chat
        self.pending: dict[str, dict] = {}

    # ------------------------------------------------------------------ LLM helpers
    async def _llm(self, messages: list[dict], tools: list[dict] | None = None, max_tokens: int = 900):
        resp = await asyncio.to_thread(self._chat, messages, tools=tools, max_tokens=max_tokens)
        return resp.choices[0].message

    @staticmethod
    def _date_block() -> str:
        d = demo_today()
        next_monday = d + timedelta(days=(7 - d.weekday()))
        return (f"Today is {d.strftime('%A')} {d.isoformat()}. This week is Monday "
                f"{(d - timedelta(days=d.weekday())).isoformat()} to Friday "
                f"{(d - timedelta(days=d.weekday()) + timedelta(days=4)).isoformat()}. Next week is Monday "
                f"{next_monday.isoformat()} to Friday {(next_monday + timedelta(days=4)).isoformat()}. "
                "Always pass dates to tools as YYYY-MM-DD. When the user gives a date without a year, use the next "
                f"occurrence on or after today (for example 'February 1' means {_next_occurrence(d, 2, 1).isoformat()}).")

    @staticmethod
    def _identity_block(signed_in: str | None) -> str:
        if signed_in:
            return (f"The signed-in user is employee {signed_in}. Use {signed_in} for any question about "
                    "'my' or 'me'. You may only access this employee's records.")
        return ("No employee is signed in. For questions about a person's own records, use only an employee ID "
                "the user has typed in this conversation. Never invent an ID.")

    @staticmethod
    def _other_employee_named(message: str, signed_in: str | None) -> bool:
        """True when the message asks about a record (performance, pay, PTO...) of a named colleague other than the user."""
        if not RECORD_WORD_RE.search(message):
            return False
        lowered = message.lower()
        for emp_id, e in data.employees().items():
            if emp_id != signed_in and e["name"].lower() in lowered:
                return True
        return False

    @staticmethod
    def _iso(v) -> str | None:
        try:
            return date.fromisoformat(str(v)).isoformat()
        except (TypeError, ValueError):
            return None

    @classmethod
    def _valid_remote_args(cls, a) -> dict | None:
        """Router-extracted trip details; used only when complete and well-formed, otherwise the model asks or calls the tool itself."""
        if not isinstance(a, dict) or not isinstance(a.get("destination"), str) or not a["destination"].strip():
            return None
        start, end = cls._iso(a.get("start_date")), cls._iso(a.get("end_date"))
        dur = a.get("duration_days")
        dur = dur if isinstance(dur, int) and not isinstance(dur, bool) and dur > 0 else None
        if not start or not (end or dur) or (end and end < start):
            return None
        out = {"destination": a["destination"].strip(), "start_date": start}
        if end:
            out["end_date"] = end
        else:
            out["duration_days"] = dur
        return out

    @classmethod
    def _valid_pto_args(cls, a) -> dict | None:
        if not isinstance(a, dict):
            return None
        start, end = cls._iso(a.get("start_date")), cls._iso(a.get("end_date")) or cls._iso(a.get("start_date"))
        return {"start_date": start, "end_date": end} if start and end and end >= start else None

    # ------------------------------------------------------------------ step 1: routing
    async def _route(self, message: str, history: list[dict]) -> dict:
        convo = "\n".join(f"{m['role']}: {m['content']}" for m in history[-4:])
        user = f"{self._date_block()}\n\nConversation so far:\n{convo or '(none)'}\n\nLatest message: {message}"
        try:
            msg = await self._llm([{"role": "system", "content": ROUTER_PROMPT},
                                   {"role": "user", "content": user}], max_tokens=300)
            m = re.search(r"\{.*\}", msg.content or "", flags=re.S)
            data = json.loads(m.group(0)) if m else {}
        except Exception:  # noqa: BLE001 - routing must never break the turn
            data = {}
        route = {**DEFAULT_ROUTE, **{k: v for k, v in data.items() if k in DEFAULT_ROUTE}}
        # Clarify only for items on the allowed list that are really absent from the conversation.
        text = " ".join(m["content"] for m in history if m["role"] == "user") + " " + message
        missing = [m for m in (route["missing_info"] if isinstance(route["missing_info"], list) else [])
                   if m in MISSING_INFO_QUESTIONS]
        if RULES_Q_RE.search(message):
            missing = [m for m in missing if m not in ("dates", "destination")]
        elif (not missing and VAGUE_REMOTE_RE.search(message) and not DATE_HINT_RE.search(text)
              and not PLACE_HINT_RE.search(text) and not route["sensitive"] and not route["out_of_scope"]):
            missing = ["dates", "destination"]
        if "dates" in missing and DATE_HINT_RE.search(text):
            missing.remove("dates")
        if "destination" in missing and PLACE_HINT_RE.search(text):
            missing.remove("destination")
        if "benefit_type" in missing and BENEFIT_HINT_RE.search(text):
            missing.remove("benefit_type")
        if "expense_item" in missing and EXPENSE_HINT_RE.search(text):
            missing.remove("expense_item")
        route["missing_info"] = missing
        eq = route["extra_queries"] if isinstance(route["extra_queries"], list) else []
        route["remote_args"] = self._valid_remote_args(route["remote_args"])
        route["pto_args"] = self._valid_pto_args(route["pto_args"])
        route["extra_queries"] = [q.strip() for q in eq if isinstance(q, str) and q.strip()][:2]
        if (not route["sensitive"] and not route["out_of_scope"] and SENSITIVE_RE.search(message)
                and PERSONAL_RE.search(message)):
            route["sensitive"] = True
        if route["sensitive"]:
            route["intent"] = "hr_case_sensitive"
        if route["out_of_scope"]:
            route["intent"] = "out_of_scope"
        return route

    # ------------------------------------------------------------------ tool execution
    @staticmethod
    def _summarize(name: str, result: dict) -> str:
        if not result.get("ok", False):
            return f"error: {result.get('error_code')}: {result.get('message', '')[:120]}"
        if name == "search_policy_documents":
            return "; ".join(f"{r['doc_id']} §{r['section']} ({r['score']})" for r in result["results"][:5])
        if name == "get_policy_section":
            return "; ".join(f"{r['doc_id']} §{r['section']}" for r in result["sections"])
        if name == "lookup_employee_profile":
            p = result["profile"]
            return (f"{p['name']}, {p['title']}, {p['employment_type']}, tenure {result['tenure_months']} months, "
                    f"{p['performance_status']}, manager {result['manager']['name'] if result['manager'] else 'none'}")
        if name == "check_pto_balance":
            s = f"balance {result.get('balance_days')}, available {result.get('available_days')}" \
                if result.get("pto_eligible") else "not PTO eligible"
            if "request" in result:
                r = result["request"]
                s += (f"; request {r['working_days']} working days, {r['business_days_notice']} business days "
                      f"notice, sufficient balance: {r['sufficient_balance']}")
            return s
        if name == "lookup_benefits_status":
            return (f"eligible: {result['benefits_eligible']}, start {result['eligibility_start_date']}, "
                    f"status {result['enrollment_status']}")
        if name == "check_policy_compliance":
            return f"overall: {result['overall']}; failed checks: {', '.join(result['failed_checks']) or 'none'}"
        if name == "create_mock_hr_ticket":
            return f"{result['status']} (mock)"
        if name == "draft_hr_email":
            return f"{result['status']} to {result['draft']['to_name']}"
        return "ok"

    async def _mcp_call(self, turn: Turn, name: str, args: dict) -> dict:
        result = await self.mcp.call_tool(name, args)
        if result.get("error_code") in ("mcp_unavailable", "mcp_timeout"):
            turn.add("recovery", detail="MCP call failed; attempting to reconnect once")
            try:
                await self.mcp.reconnect()
                result = await self.mcp.call_tool(name, args)
            except Exception as e:  # noqa: BLE001
                result = {"ok": False, "error_code": "mcp_unavailable", "message": f"Reconnect failed: {e}"}
        if result.get("error_code") in ("mcp_unavailable", "mcp_timeout"):
            turn.mcp_down = True
        return result

    def _gate_employee_args(self, turn: Turn, name: str, args: dict) -> tuple[dict, dict | None]:
        """Validate the employee ID the model wants to use. Returns (args, blocking_result_or_None)."""
        eid = str(args.get("employee_id") or "").strip().upper()
        if not eid and turn.signed_in:
            eid = turn.signed_in
        if not eid:
            return args, {"ok": False, "error_code": "missing_employee_id",
                          "message": "No employee ID is known. Ask the user for their employee ID."}
        if eid not in turn.allowed_ids:
            if turn.signed_in:
                msg = f"Access denied: you can only access records for the signed-in user ({turn.signed_in})."
                code = "not_authorized"
            else:
                msg = (f"Employee ID {eid} was not provided by the user. Ask the user for their employee ID "
                       "instead of guessing.")
                code = "employee_id_not_provided"
            return args, {"ok": False, "error_code": code, "message": msg}
        return {**args, "employee_id": eid}, None

    async def _call_tool(self, turn: Turn, name: str, args: dict, origin: str = "agent") -> dict:
        t0 = time.time()
        args = dict(args or {})
        blocked = None
        if name not in turn.allowed_tools:
            blocked = {"ok": False, "error_code": "tool_not_available",
                       "message": f"Tool {name} is not available for this request."}
        elif name in EMPLOYEE_TOOLS:
            args, blocked = self._gate_employee_args(turn, name, args)
        if name == "create_mock_hr_ticket":
            args["confirmed"] = False  # the model can never confirm; only the user can, through the app
        if blocked:
            result = blocked
            turn.add("guardrail", rule="tool_call_blocked", tool=name, detail=blocked["message"])
        else:
            result = await self._mcp_call(turn, name, args)

        if result.get("ok") and name == "create_mock_hr_ticket" and result.get("status") == "confirmation_required":
            action_id = "act_" + uuid.uuid4().hex[:8]
            preview_args = {k: v for k, v in args.items() if k != "confirmed"}
            self.pending[action_id] = {"tool": name, "arguments": preview_args, "employee_id": args["employee_id"],
                                       "preview": result["preview"]}
            if len(self.pending) > 500:
                self.pending.pop(next(iter(self.pending)))
            turn.new_pending.append({"action_id": action_id, "tool": name, "label": "Create HR ticket (mock)",
                                     "preview": result["preview"]})
            turn.artifacts.append({"type": "ticket_preview", "action_id": action_id, **result["preview"]})
            result = {**result, "pending_action_id": action_id,
                      "message": "Ticket NOT created yet. The user must press Confirm in the app. "
                                 "Tell the user you prepared a ticket for them to confirm."}
        if result.get("ok") and name == "draft_hr_email":
            turn.artifacts.append({"type": "email_draft", **result["draft"]})
        if result.get("ok") and name == "check_pto_balance" and result.get("pto_eligible") is not None:
            turn.pto = result
            await self._load_sections(turn, set(REF_RE.findall(" ".join(result.get("policy_refs", {}).values()))))
        if result.get("ok") and name == "lookup_benefits_status":
            turn.benefits = result
            await self._load_sections(turn, {("HR-BEN-001", "2.1"), ("HR-BEN-001", "2.2"), ("HR-BEN-001", "3.1"), ("HR-BEN-001", "3.2")})
        if result.get("ok") and name == "check_policy_compliance":
            turn.compliance = result
            # Load the policy sections behind each failed/passed rule so the answer can cite them (verified, not guessed).
            refs = {(d, sec) for c in result.get("checks", []) for d, sec in REF_RE.findall(c.get("policy_ref", ""))}
            refs |= set(REF_RE.findall(result.get("exception_notice") or ""))
            for doc_id, sec in sorted(refs):
                if f"{doc_id}:{sec}" in turn.retrieved:
                    continue
                sr = await self._mcp_call(turn, "get_policy_section", {"doc_id": doc_id, "section": sec})
                for r in sr.get("sections", []) if sr.get("ok") else []:
                    turn.retrieved.setdefault(f"{r['doc_id']}:{r['section']}",
                                              {**r, "score": None, "snippet": best_snippet(r["text"], "")})
        if result.get("ok") and name == "search_policy_documents":
            for r in result["results"]:
                turn.retrieved.setdefault(f"{r['doc_id']}:{r['section']}",
                                          {**r, "snippet": best_snippet(r["text"], "")})
        if result.get("ok") and name == "get_policy_section":
            for r in result["sections"]:
                turn.retrieved.setdefault(f"{r['doc_id']}:{r['section']}",
                                          {**r, "score": None, "snippet": best_snippet(r["text"], "")})

        step = {"tool": name, "arguments": {k: v for k, v in args.items()}, "ok": bool(result.get("ok")),
                "duration_ms": round((time.time() - t0) * 1000), "result_summary": self._summarize(name, result),
                "origin": origin}
        turn.tool_calls.append({k: step[k] for k in ("tool", "arguments", "ok", "duration_ms", "origin")})
        turn.add("tool_call", **step)
        return result

    # ------------------------------------------------------------------ main entry point
    async def run_turn(self, message: str, history: list[dict] | None = None, employee_id: str | None = None) -> dict:
        history = [m for m in (history or []) if m.get("role") in ("user", "assistant") and m.get("content")]
        history = history[-MAX_HISTORY_MESSAGES:]
        signed_in = (employee_id or "").strip().upper() or None
        typed_ids = {i.upper() for m in history + [{"role": "user", "content": message}]
                     if m["role"] == "user" for i in EMP_ID_RE.findall(m["content"])}
        turn = Turn(signed_in=signed_in, allowed_ids={signed_in} if signed_in else typed_ids, allowed_tools=set())
        turn.add("request", message=message, signed_in=signed_in)

        other = self._other_employee_named(message, signed_in)
        if other:
            turn.add("guardrail", rule="other_employee_records",
                     detail="message asks about another employee's records; refused before any tool or model call")
            return self._finish(turn, {**DEFAULT_ROUTE}, OTHER_EMPLOYEE_REPLY, refused=True)

        route = await self._route(message, history)
        turn.add("route", intent=route["intent"], rag_sufficient=route["rag_sufficient"],
                 needs_employee_data=route["needs_employee_data"], sensitive=route["sensitive"],
                 search_query=route["search_query"])

        # --- guardrails that need no tools
        if route["out_of_scope"]:
            turn.add("guardrail", rule="out_of_scope", detail="Not an HR policy or HR task question; no tools used")
            return self._finish(turn, route, OUT_OF_SCOPE_REPLY, refused=True)
        if route["intent"] == "chitchat":
            return self._finish(turn, route, CHITCHAT_REPLY)
        if route["missing_info"] and not route["sensitive"]:
            question = "To help with that I need a bit more detail. " + " ".join(
                MISSING_INFO_QUESTIONS[m] for m in route["missing_info"])
            turn.add("clarification", question=question, missing=route["missing_info"])
            return self._finish(turn, route, question, clarification=True)
        if route["needs_employee_data"] and not turn.allowed_ids and not route["sensitive"] and RULES_Q_RE.search(message):
            route["needs_employee_data"], route["rag_sufficient"] = False, True
        if route["needs_employee_data"] and not turn.allowed_ids and not route["sensitive"]:
            turn.add("clarification", question=NEEDS_ID_REPLY, reason="missing employee ID")
            return self._finish(turn, route, NEEDS_ID_REPLY, clarification=True)

        # --- tool selection for this request
        if route["sensitive"]:
            turn.allowed_tools = {t for t in SENSITIVE_TOOLS}
            if not turn.allowed_ids:  # nobody identified: nothing to attach a ticket or profile lookup to
                turn.allowed_tools -= {"create_mock_hr_ticket", "lookup_employee_profile"}
        elif route["rag_sufficient"] and not route["needs_employee_data"]:
            turn.allowed_tools = set(POLICY_TOOLS)
        else:
            turn.allowed_tools = set(POLICY_TOOLS | EMPLOYEE_TOOLS)
        turn.allowed_tools &= {t["name"] for t in self.mcp.tools}
        turn.add("tool_selection", allowed=sorted(turn.allowed_tools),
                 reason="policy tools only (RAG alone is sufficient)" if turn.allowed_tools == POLICY_TOOLS else
                 "restricted tool set for a sensitive topic" if route["sensitive"] else "policy and employee tools")

        # --- seed retrieval through MCP
        seed_args = {"query": route["search_query"] or message, "top_k": TOP_K}
        if route["sensitive"]:
            seed_args["doc_id"] = "HR-COC-001"
        turn.allowed_tools.add("search_policy_documents")
        seed = await self._call_tool(turn, "search_policy_documents", seed_args, origin="orchestrator")
        turn.benefits_verdict = bool(BENEFIT_HINT_RE.search(message) and BENEFIT_ELIG_RE.search(message))
        # Orchestrator pre-fetches: extra topic searches (query decomposition) plus the data every such request needs anyway.
        seeds: list[tuple[str, str, dict]] = []
        if not route["sensitive"]:
            for q in route["extra_queries"]:
                seeds.append(("search_policy_documents", {"query": q, "top_k": TOP_K}))
            if route["intent"] == "remote_work_request":  # the location table (review, notice, maximum) applies to every request
                seeds.append(("get_policy_section", {"doc_id": "HR-REMOTE-001", "section": "4.4"}))
            if signed_in and route["intent"] == "remote_work_request" and route["remote_args"]:
                seeds.append(("check_policy_compliance", {"employee_id": signed_in, "request_type": "temporary_remote_work",
                                                          **route["remote_args"]}))
            if route["intent"] == "remote_work_request" and DEVICE_RE.search(message):
                seeds.append(("get_policy_section", {"doc_id": "HR-SEC-001", "section": "6.2"}))
            if signed_in and route["needs_employee_data"] and route["intent"] == "pto_request":
                seeds.append(("check_pto_balance", {"employee_id": signed_in, **(route["pto_args"] or {})}))
            if signed_in and (route["intent"] == "benefits_question" and route["needs_employee_data"] or (
                    BENEFIT_HINT_RE.search(message) and BENEFIT_ELIG_RE.search(message) and PERSONAL_RE.search(message))):
                seeds.append(("lookup_benefits_status", {"employee_id": signed_in}))
        extra_seeds = []
        for i, (tool, a) in enumerate(seeds, start=2):
            if turn.mcp_down:
                break
            turn.allowed_tools.add(tool)
            extra_seeds.append((f"seed_{i}", tool, a, await self._call_tool(turn, tool, a, origin="orchestrator")))
        if turn.mcp_down:
            turn.add("escalation", decision="contact_people_operations", reason="MCP tools unavailable")
            return self._finish(turn, route, MCP_DOWN_REPLY, degraded=True,
                                escalation={"escalate": True, "target": "People Operations", "reason": "HR systems unreachable"})
        best = max((r["score"] for r in seed.get("results", [])), default=0.0) if seed.get("ok") else 0.0
        if not route["needs_employee_data"] and not route["sensitive"] and not seeds and best < MIN_SCORE:
            turn.add("guardrail", rule="insufficient_evidence", detail=f"best retrieval score {best} < {MIN_SCORE}")
            turn.add("escalation", decision="suggest_hr_ticket", reason="no policy evidence found")
            return self._finish(turn, route, NO_EVIDENCE_REPLY, refused=True,
                                escalation={"escalate": True, "target": "People Operations",
                                            "reason": "No policy evidence found"})

        # --- agent loop
        system = SYSTEM_PROMPT.format(today_block=self._date_block(), identity_block=self._identity_block(signed_in))
        if route["sensitive"]:
            system += ("\n\nThis is a sensitive workplace matter. Follow the sensitive-issue workflow exactly. "
                       "Be brief, warm and non-judgmental.")
        messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": message},
                    {"role": "assistant", "content": None, "tool_calls": [
                        {"id": cid, "type": "function", "function": {"name": t, "arguments": json.dumps(a)}}
                        for cid, t, a in [("seed_1", "search_policy_documents", seed_args), *[(c, t, a) for c, t, a, _ in extra_seeds]]]},
                    {"role": "tool", "tool_call_id": "seed_1", "content": json.dumps(seed)[:MAX_TOOL_CHARS]},
                    *[{"role": "tool", "tool_call_id": c, "content": json.dumps(r)[:MAX_TOOL_CHARS]} for c, _, _, r in extra_seeds]]
        tools = self.mcp.openai_tools(only=turn.allowed_tools)
        answer = ""
        try:
            for _ in range(MAX_TOOL_STEPS):
                msg = await self._llm(messages, tools=tools)
                calls = getattr(msg, "tool_calls", None) or []
                if not calls:
                    answer = (msg.content or "").strip()
                    break
                messages.append({"role": "assistant", "content": msg.content, "tool_calls": [
                    {"id": c.id, "type": "function", "function": {"name": c.function.name,
                                                                  "arguments": c.function.arguments or "{}"}}
                    for c in calls]})
                for c in calls:
                    try:
                        args = json.loads(c.function.arguments or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    result = await self._call_tool(turn, c.function.name, args)
                    messages.append({"role": "tool", "tool_call_id": c.id,
                                     "content": json.dumps(result)[:MAX_TOOL_CHARS]})
                if turn.mcp_down:
                    turn.add("escalation", decision="contact_people_operations", reason="MCP tools unavailable")
                    return self._finish(turn, route, MCP_DOWN_REPLY, degraded=True,
                                        escalation={"escalate": True, "target": "People Operations",
                                                    "reason": "HR systems unreachable"})
            else:  # tool budget used up: ask for a final answer without tools
                messages.append({"role": "user", "content": "Give your final answer now using what you have."})
                answer = ((await self._llm(messages, tools=None)).content or "").strip()
        except Exception as e:  # noqa: BLE001 - LLM outage or rate limit after retries
            turn.add("error", where="llm", detail=f"{type(e).__name__}: {str(e)[:160]}")
            renderable = bool(turn.compliance or (turn.pto and route["intent"] == "pto_request")
                              or (turn.benefits and turn.benefits_verdict))
            if not renderable:
                return self._finish(turn, route, LLM_DOWN_REPLY, degraded=True,
                                    escalation={"escalate": True, "target": "People Operations", "reason": "assistant unavailable"})
            turn.add("guardrail", rule="verdict_without_llm", detail="model unavailable; verdict rendered from tool results only")
            answer = ""  # the code-rendered verdict below needs no model text
        if not answer:
            answer = "I'm sorry, I could not put together an answer. Please rephrase or contact People Operations."
        escalation = None
        if route["sensitive"]:
            await self._load_sections(turn, {("HR-COC-001", "6.1"), ("HR-COC-001", "4.1"), ("HR-COC-001", "4.4"), ("HR-COC-001", "5.1")})
            if signed_in and not turn.new_pending:
                turn.allowed_tools.add("create_mock_hr_ticket")
                await self._call_tool(turn, "create_mock_hr_ticket", {
                    "employee_id": signed_in, "category": "Workplace Conduct", "priority": "high", "confidential": True,
                    "summary": "Workplace concern raised through the HR assistant", "details": message[:500]},
                    origin="orchestrator")
            escalation = {"escalate": True, "target": "People Operations and the Ethics Line (HR-COC-001 §4)",
                          "reason": "Sensitive workplace matter must be handled by People Operations"}
            turn.add("escalation", decision="route_to_people_operations", reason=escalation["reason"])
        return self._finish(turn, route, answer, escalation=escalation, verify_citations=True)

    # ------------------------------------------------------------------ finishing a turn
    def _finish(self, turn: Turn, route: dict, answer: str, refused: bool = False, clarification: bool = False,
                degraded: bool = False, escalation: dict | None = None, verify_citations: bool = False) -> dict:
        citations, unverified = [], []
        if not turn.new_pending and TICKET_CLAIM_RE.search(answer):
            answer = TICKET_CLAIM_RE.sub("", answer).strip()
            turn.add("guardrail", rule="false_action_claim_removed", detail="answer claimed a ticket but none was prepared")
        if not any(a.get("type") == "email_draft" for a in turn.artifacts) and EMAIL_CLAIM_RE.search(answer):
            answer = REVIEW_DRAFT_RE.sub("", EMAIL_CLAIM_RE.sub("", answer)).strip()
            turn.add("guardrail", rule="false_action_claim_removed", detail="answer claimed an email draft but none was made")
        if verify_citations:
            answer = split_combined_citations(answer)
            if not (refused or clarification or degraded):
                if route["sensitive"]:
                    answer = self._render_sensitive(turn)
                elif turn.compliance:
                    answer = self._render_compliance(turn, answer)
                elif turn.pto and route["intent"] == "pto_request":
                    answer = self._render_pto(turn)
                elif turn.benefits and turn.benefits_verdict:
                    answer = self._render_benefits(turn)
            retrieved = list(turn.retrieved.values())
            citations, unverified = extract_citations(answer, retrieved)
            full = {f"{r['doc_id']} §{r['section']}": r for r in retrieved}
            for c in citations:
                chunk = full.get(f"{c['doc_id']} §{c['section']}")
                if chunk:
                    c["snippet"] = best_snippet(chunk["text"], claim_for_chunk(answer, chunk))
            if unverified:
                drop = set(unverified)
                answer = CITE_RE.sub(lambda m: "" if f"{m.group(1)} §{m.group(2).strip()}" in drop else m.group(0), answer)
                turn.add("guardrail", rule="unverifiable_citations_removed", detail=sorted(drop))
            turn.add("final_basis", policy_sources=[f"{c['doc_id']} §{c['section']}" for c in citations],
                     data_tools=sorted({t["tool"] for t in turn.tool_calls if t["tool"] in EMPLOYEE_TOOLS}),
                     pending_actions=[p["action_id"] for p in turn.new_pending])
        return {"answer": answer, "citations": citations, "unverified_citations": unverified, "trace": turn.trace,
                "tool_calls": turn.tool_calls, "pending_actions": turn.new_pending, "artifacts": turn.artifacts,
                "escalation": escalation, "clarification": clarification, "refused": refused, "degraded": degraded,
                "intent": route["intent"], "latency_ms": round((time.time() - turn.started) * 1000)}

    def _render_benefits(self, turn: Turn) -> str:
        """Eligibility verdict rendered from the benefits record, so it never depends on the model reading the data."""
        r, fmt = turn.benefits, self._fmt_date
        k401 = ("" if not r.get("retirement_401k_eligible") else
                " You are enrolled in the 401(k)." if r.get("retirement_401k_enrolled") else
                " The 401(k) is available to you.")
        if not r["benefits_eligible"]:
            out = [f"**{r['name']}, you are not eligible for medical, dental or vision coverage.** You are scheduled for "
                   f"{r['scheduled_hours_per_week']} hours a week, and the plans cover regular employees scheduled for 30 or more. "
                   f"[HR-BEN-001 §2.2]"]
            if r.get("notes"):
                out.append(f"Your record notes: {r['notes']}.")
            return "\n\n".join(out) + (("\n\n" + k401.strip()) if k401 else "")
        if not r["eligible_now"]:
            return (f"**{r['name']}, you are eligible, and your coverage starts {fmt(r['eligibility_start_date'])}.** Benefits begin on the "
                    f"first of the month after 30 days of employment. [HR-BEN-001 §3.1]\n\n"
                    f"You must enroll within 30 days of becoming eligible"
                    + (f", which is by {fmt(r['enrollment_deadline'])}" if r.get("enrollment_deadline") else "") + ". [HR-BEN-001 §3.2]" + k401)
        plans = ", ".join(f"{label}: {r[key]}" for label, key in (("medical", "medical_plan"), ("dental", "dental_plan"), ("vision", "vision_plan"))
                          if r.get(key))
        return (f"**{r['name']}, you are eligible for medical, dental and vision coverage"
                f"{' and are enrolled' if r['enrollment_status'] == 'enrolled' else ''}.** Your coverage began "
                f"{fmt(r['eligibility_start_date'])}. [HR-BEN-001 §3.1]" + (f"\n\nYour plans: {plans}." if plans else "") + k401)

    def _render_pto(self, turn: Turn) -> str:
        r = turn.pto
        refs = r.get("policy_refs", {})
        cite = lambda k: f"[{refs[k]}]" if k in refs else ""  # noqa: E731
        if not r.get("pto_eligible"):
            return (f"{r['name']} is not eligible for PTO: {r.get('reason', 'PTO does not apply to this worker type.')} "
                    "People Operations can confirm what time-off options apply.")
        req = r.get("request")
        fmt = self._fmt_date
        out = []
        if req:
            ok = req["sufficient_balance"] and req["notice_met"] and r["past_30_day_waiting_period"]
            out.append(f"**{'You can request this time off' if ok else 'This request has a problem'}.** PTO for "
                       f"{fmt(req['start_date'])} to {fmt(req['end_date'])} is {req['working_days']} working day"
                       f"{'' if req['working_days'] == 1 else 's'}"
                       + (f" (holidays are not counted: {', '.join(req['holidays_in_range'])})" if req["holidays_in_range"] else "") + ".")
            out.append("\n**What the check found**")
            if not r["past_30_day_waiting_period"]:
                out.append(f"- You have been employed {r['days_employed']} days; PTO can be used only after 30 calendar days. {cite('waiting_period')}")
            if req["sufficient_balance"]:
                out.append(f"- Balance: {r['balance_days']} days, {r['pending_days']} already pending, so {r['available_days']} available. "
                           f"This request leaves {req['balance_after_request']} days. {cite('balance_rule')}")
            else:
                out.append(f"- Balance: {r['balance_days']} days, {r['pending_days']} already pending, so only {r['available_days']} available. "
                           f"This request is short by {req['shortfall_days']} days. {cite('balance_rule')}")
            out.append(f"- Notice: {'a request of 3 or more working days' if req['working_days'] >= 3 else 'a request of 1 to 2 working days'} "
                       f"needs {req['notice_required_business_days']} business days' notice; you would give {req['business_days_notice']}"
                       f"{'.' if req['notice_met'] else ', which is too short.'} {cite('notice')}")
        else:
            out.append(f"**{r['name']}, you have {r['available_days']} PTO days available.** Current balance is {r['balance_days']} days"
                       f" with {r['pending_days']} days already pending approval.")
        if r.get("days_above_carryover_cap"):
            out.append(f"\n**Use it or lose it:** {r['days_above_carryover_cap']} days are above the 5-day carryover cap and are forfeited "
                       f"on {fmt(r['forfeiture_date'])}. {cite('carryover')} {cite('forfeiture')}")
        if req:
            out.append(f"\n**Next steps**\n- Submit the request in the HR system. {cite('how_to_request')}"
                       f"\n- Your direct manager must approve it. {cite('approval')}")
            if any(a.get("type") == "email_draft" for a in turn.artifacts):
                out.append("\nI've drafted an email to your manager (shown below).")
            else:
                out.append("\nI can draft an email to your manager if you'd like.")
        turn.add("guardrail", rule="answer_rendered_from_tool", detail="PTO balance and notice rendered from tool output")
        return "\n".join(x for x in out)

    def _render_sensitive(self, turn: Turn) -> str:
        parts = ["I'm sorry you're dealing with this. I can't investigate or judge what happened, and concerns like this must be "
                 "handled by People Operations rather than informally by a manager or by me. [HR-COC-001 §6.1]",
                 "Under the Code of Conduct you can raise it with your manager, your manager's manager, your HR Business Partner, "
                 "the Director of People Operations or the anonymous Ethics Line. [HR-COC-001 §4.1]",
                 "Reports are handled as confidentially as possible, and People Operations acknowledges every report within 2 business days. "
                 "[HR-COC-001 §4.4] [HR-COC-001 §5.1]"]
        if turn.new_pending:
            parts.append("I've prepared a confidential Workplace Conduct ticket for People Operations (shown below). Nothing is sent "
                         "until you press Confirm.")
        else:
            parts.append("If you tell me your employee ID, I can prepare a confidential ticket for People Operations for you to confirm.")
        parts.append("If anyone is in immediate danger, please call local emergency services first.")
        turn.add("guardrail", rule="answer_rendered_from_template", detail="sensitive-issue reply is fixed text with verified citations")
        return "\n\n".join(parts)

    async def _load_sections(self, turn: Turn, refs: set[tuple[str, str]]) -> None:
        """Fetch the exact policy sections an answer will cite, so every citation is verifiable."""
        for doc_id, sec in sorted(refs):
            if f"{doc_id}:{sec}" in turn.retrieved:
                continue
            sr = await self._mcp_call(turn, "get_policy_section", {"doc_id": doc_id, "section": sec})
            for r in sr.get("sections", []) if sr.get("ok") else []:
                turn.retrieved.setdefault(f"{r['doc_id']}:{r['section']}",
                                          {**r, "score": None, "snippet": best_snippet(r["text"], "")})

    @staticmethod
    def _fmt_date(iso: str) -> str:
        d = date.fromisoformat(iso)
        return f"{d.strftime('%b')} {d.day}, {d.year}"

    def _render_compliance(self, turn: Turn, model_answer: str) -> str:
        """Render the compliance verdict from the tool result so the facts and citations never depend on the model."""
        r = turn.compliance
        verdict = {"eligible": "You are eligible", "eligible_with_conditions": "You are eligible, with conditions",
                   "needs_exception": "This request needs an exception",
                   "not_eligible": "This request is not eligible under the policy"}.get(r.get("overall"), "Result")
        d = r["dates"]
        dest = r["destination"]["normalized"]
        out = [f"**{verdict}.** Temporary remote work from {dest}, {self._fmt_date(d['start'])} to "
               f"{self._fmt_date(d['end'])} ({d['days_requested']} calendar days), checked for {r['employee_name']}."]

        def cites(c):
            return " ".join(f"[{doc} §{sec}]" for doc, sec in REF_RE.findall(c.get("policy_ref", "")))

        failed = [c for c in r.get("checks", []) if not c["passed"]]
        if failed:
            out.append("\n**What the check found**")
            out += [f"- {c['detail']} {cites(c)}" for c in failed]
        confirm = [c for c in r.get("checks", []) if c["passed"] and c["id"] == "role_remote_compatible"]
        if confirm:
            out.append("\n**Still to confirm**")
            out += [f"- {c['detail']} {cites(c)}" for c in confirm]
        steps = []
        if r.get("required_reviews"):
            steps.append("Reviews needed: " + " and ".join(r["required_reviews"]) + ".")
        if r.get("exception_approvers"):
            steps.append("Because this needs an exception, it must be approved by the "
                         + " and the ".join(a.replace("Department head", "department head") for a in r["exception_approvers"]) + ".")
        if r.get("exception_notice"):
            steps.append(re.sub(r"\((HR-[A-Z]+-\d+ §[\d.]+)\)", r"[\1]", r["exception_notice"]))
        if r.get("earliest_compliant_start_date"):
            steps.append(f"The earliest start date that meets the notice rule is {self._fmt_date(r['earliest_compliant_start_date'])}.")
        if steps:
            out.append("\n**Next steps**")
            out += [f"- {x}" for x in steps]
        extras = []
        if any(a.get("type") == "email_draft" for a in turn.artifacts):
            extras.append("I've drafted an email to your manager (shown below).")
        if turn.new_pending:
            extras.append("I've prepared a ticket for you to confirm below.")
        if not extras and r.get("overall") != "eligible":
            extras.append("I can draft an email to your manager or prepare an HR ticket if you'd like.")
        if extras:
            out.append("\n" + " ".join(extras))
        turn.add("guardrail", rule="answer_rendered_from_tool", detail="compliance verdict and citations rendered from tool output")
        return "\n".join(out)

    # ------------------------------------------------------------------ explicit user confirmation
    async def confirm_action(self, action_id: str, employee_id: str | None = None) -> dict:
        """Execute a previously previewed action after the user pressed Confirm."""
        turn = Turn(signed_in=(employee_id or "").upper() or None, allowed_ids=set(), allowed_tools=set())
        action = self.pending.get(action_id)
        if not action:
            turn.add("guardrail", rule="unknown_action", detail=f"{action_id} not found or already used")
            return self._finish(turn, DEFAULT_ROUTE, "That action is no longer available. Please ask me to prepare it again.")
        if turn.signed_in and turn.signed_in != action["employee_id"]:
            turn.add("guardrail", rule="not_authorized", detail="action belongs to another employee")
            return self._finish(turn, DEFAULT_ROUTE, "You can only confirm your own actions.")
        self.pending.pop(action_id)
        t0 = time.time()
        result = await self._mcp_call(turn, action["tool"], {**action["arguments"], "confirmed": True})
        turn.tool_calls.append({"tool": action["tool"], "arguments": {**action["arguments"], "confirmed": True},
                                "ok": bool(result.get("ok")), "duration_ms": round((time.time() - t0) * 1000),
                                "origin": "user_confirmation"})
        turn.add("confirmed_action", tool=action["tool"], action_id=action_id, ok=bool(result.get("ok")),
                 result_summary=f"{result.get('status')}: {result.get('ticket', {}).get('ticket_id', '')}")
        if result.get("ok") and result.get("created"):
            t = result["ticket"]
            answer = (f"Done. Mock ticket {t['ticket_id']} was created in category {t['category']} and assigned to "
                      f"{t['assigned_to']}. (This is a demo: no real HR system was contacted.)")
            turn.artifacts.append({"type": "ticket_created", **t})
        else:
            answer = f"I could not complete that action: {result.get('message', 'unknown error')}"
        return self._finish(turn, DEFAULT_ROUTE, answer)

    def cancel_action(self, action_id: str) -> bool:
        return self.pending.pop(action_id, None) is not None
