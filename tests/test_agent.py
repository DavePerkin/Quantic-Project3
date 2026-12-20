"""Agent tests with a scripted LLM, the real MCP server over stdio and the real policy index."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from agent import orchestrator as orch
from agent.mcp_client import MCPClient
from agent.orchestrator import HRAgent


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setenv("MOCK_TODAY", "2026-12-21")


class FakeChat:
    """Stands in for the LLM. The router call gets `route`; agent calls consume `steps` in order.
    A step is {"text": "..."} or {"calls": [(tool, args), ...]}."""

    def __init__(self, route, steps):
        self.route, self.steps, self.seen_tools = route, list(steps), []

    def __call__(self, messages, tools=None, max_tokens=0, **kw):
        if messages[0]["content"].startswith("You triage"):
            return self._wrap(json.dumps(self.route))
        self.seen_tools.append([t["function"]["name"] for t in (tools or [])])
        step = self.steps.pop(0)
        if "raise" in step:
            raise step["raise"]
        calls = [SimpleNamespace(id=f"c{i}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
                 for i, (n, a) in enumerate(step.get("calls", []))]
        return self._wrap(step.get("text"), calls)

    @staticmethod
    def _wrap(content, calls=None):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=calls or None))])


def run_agent(fake, message, employee=None, history=None, then=None):
    async def go():
        async with MCPClient() as mcp:
            agent = HRAgent(mcp, chat_fn=fake)
            out = await agent.run_turn(message, history or [], employee)
            return out, (await then(agent, out) if then else None)
    return asyncio.run(go())


def tools_used(out):
    return [t["tool"] for t in out["tool_calls"]]


def test_pto_workflow_uses_mcp_tools_and_verified_citations():
    fake = FakeChat({"intent": "pto_request", "needs_employee_data": True, "search_query": "notice needed for 3 days of PTO"},
                    [{"calls": [("check_pto_balance", {"start_date": "2026-12-28", "end_date": "2026-12-30"})]},
                     {"text": "Policy: 3 or more consecutive days need 5 business days notice [HR-PTO-001 §4.2]. "
                              "You have 2 business days. Recommendation: ask your manager to waive it."}])
    out, _ = run_agent(fake, "Can I take three days of PTO next week?", employee="E002")
    assert tools_used(out) == ["search_policy_documents", "check_pto_balance"]
    assert out["tool_calls"][0]["origin"] == "orchestrator"
    assert out["tool_calls"][1]["arguments"]["employee_id"] == "E002"  # filled from the signed-in user
    assert {c["doc_id"] for c in out["citations"]} == {"HR-PTO-001"} and not out["unverified_citations"]
    assert "too short" in out["answer"] and any("4.2" in c["section"] for c in out["citations"])  # rendered from the tool result
    kinds = [s["type"] for s in out["trace"]]
    assert kinds[:3] == ["request", "route", "tool_selection"] and kinds[-1] == "final_basis"


def test_ticket_needs_user_confirmation():
    fake = FakeChat({"intent": "pto_request", "needs_employee_data": True},
                    [{"calls": [("create_mock_hr_ticket", {"category": "PTO", "summary": "Notice waiver", "confirmed": True})]},
                     {"text": "I prepared a ticket for you to confirm."}])

    async def then(agent, out):
        first = await agent.confirm_action(out["pending_actions"][0]["action_id"], "E002")
        again = await agent.confirm_action(out["pending_actions"][0]["action_id"], "E002")
        return first, again
    out, (first, again) = run_agent(fake, "Please open a ticket for a notice waiver", "E002", then=then)
    assert out["tool_calls"][1]["arguments"]["confirmed"] is False  # model's confirmed=true was overridden
    assert len(out["pending_actions"]) == 1 and out["artifacts"][0]["type"] == "ticket_preview"
    assert "Mock ticket HR-" in first["answer"] and first["tool_calls"][0]["origin"] == "user_confirmation"
    assert "no longer available" in again["answer"]


def test_confirmation_for_another_employee_is_refused():
    fake = FakeChat({"needs_employee_data": True},
                    [{"calls": [("create_mock_hr_ticket", {"category": "PTO", "summary": "x"})]}, {"text": "ok"}])

    async def then(agent, out):
        return await agent.confirm_action(out["pending_actions"][0]["action_id"], "E009")
    _, res = run_agent(fake, "open a ticket", "E002", then=then)
    assert "only confirm your own" in res["answer"]


def test_hallucinated_employee_id_is_blocked():
    fake = FakeChat({"needs_employee_data": False, "rag_sufficient": False},
                    [{"calls": [("lookup_employee_profile", {"employee_id": "E002"})]}, {"text": "Could you share your employee ID?"}])
    out, _ = run_agent(fake, "What is my manager's name?", employee=None)
    blocked = [s for s in out["trace"] if s["type"] == "guardrail"]
    assert blocked and "not provided" in blocked[0]["detail"]
    assert out["tool_calls"][-1]["ok"] is False


def test_user_typed_id_is_allowed_when_not_signed_in():
    fake = FakeChat({"needs_employee_data": True},
                    [{"calls": [("lookup_employee_profile", {"employee_id": "e002"})]}, {"text": "Your manager is Priya Raman."}])
    out, _ = run_agent(fake, "My ID is E002. Who is my manager?", employee=None)
    assert out["tool_calls"][-1]["ok"] is True


def test_missing_employee_id_triggers_clarification_without_llm_tools():
    fake = FakeChat({"intent": "pto_request", "needs_employee_data": True}, [])
    out, _ = run_agent(fake, "How much PTO do I have?", employee=None)
    assert out["clarification"] and "employee ID" in out["answer"] and out["tool_calls"] == []


def test_signed_in_user_cannot_read_other_employees():
    fake = FakeChat({"needs_employee_data": True},
                    [{"calls": [("check_pto_balance", {"employee_id": "E009"})]}, {"text": "I can only access your own records."}])
    out, _ = run_agent(fake, "How many PTO days does E009 have?", employee="E002")
    assert out["tool_calls"][-1]["ok"] is False
    assert any(s["type"] == "guardrail" and "signed-in user" in s["detail"] for s in out["trace"])


def test_out_of_scope_uses_no_tools():
    out, _ = run_agent(FakeChat({"intent": "out_of_scope", "out_of_scope": True}, []), "What is the capital of France?")
    assert out["refused"] and out["tool_calls"] == []


def test_ambiguous_request_asks_for_clarification():
    fake = FakeChat({"intent": "remote_work_request", "missing_info": ["dates", "destination"]}, [])
    out, _ = run_agent(fake, "Can I work remotely?", employee="E002")
    assert out["clarification"] and "What dates" in out["answer"] and "Where would you" in out["answer"]
    assert out["tool_calls"] == []


def test_spurious_clarification_is_dropped_when_details_are_present():
    fake = FakeChat({"intent": "remote_work_request", "needs_employee_data": True, "missing_info": ["dates", "destination"]},
                    [{"calls": [("check_policy_compliance", {"request_type": "temporary_remote_work", "start_date": "2027-02-01",
                                                             "duration_days": 42, "destination": "CO"})]},
                     {"text": "This needs an exception because 42 days exceeds the 30-day limit [HR-REMOTE-001 §4.3]."}])
    out, _ = run_agent(fake, "Can I work from Colorado for six weeks starting February 1?", employee="E002")
    assert not out["clarification"] and "check_policy_compliance" in tools_used(out)


def test_sensitive_issue_is_escalated_with_restricted_tools():
    fake = FakeChat({"intent": "hr_case_sensitive", "sensitive": True, "search_query": "report harassment by manager"},
                    [{"calls": [("check_pto_balance", {})]},
                     {"calls": [("create_mock_hr_ticket", {"category": "Workplace Conduct", "summary": "Manager conduct concern"})]},
                     {"text": "I'm sorry you're dealing with this. Please report it to People Operations or the Ethics Line [HR-COC-001 §4.1]."}])
    out, _ = run_agent(fake, "My manager keeps making inappropriate comments.", employee="E009")
    assert out["tool_calls"][0]["arguments"]["doc_id"] == "HR-COC-001"  # seed search limited to the Code of Conduct
    assert out["tool_calls"][1]["ok"] is False  # PTO tool not available for sensitive issues
    assert out["escalation"]["escalate"] and out["pending_actions"][0]["preview"]["confidential"] is True
    assert "check_pto_balance" not in fake.seen_tools[0]


def test_unverifiable_citation_is_removed():
    fake = FakeChat({"rag_sufficient": True, "search_query": "notice for PTO"},
                    [{"text": "Five days [HR-PTO-001 §4.2]. Also see [HR-XYZ-999 §1.1]."}])
    out, _ = run_agent(fake, "How much notice for PTO?")
    assert out["unverified_citations"] == ["HR-XYZ-999 §1.1"] and "HR-XYZ-999" not in out["answer"]
    assert fake.seen_tools[0] == ["search_policy_documents", "get_policy_section"]  # policy-only tool set


def test_weak_evidence_is_refused_and_escalated():
    fake = FakeChat({"rag_sufficient": True, "search_query": "capital of France"}, [])
    out, _ = run_agent(fake, "Who is the president of Mars?")
    assert out["refused"] and out["escalation"]["escalate"] and "HR ticket" in out["answer"]


def test_llm_outage_degrades_gracefully():
    fake = FakeChat({"rag_sufficient": True, "search_query": "PTO notice"}, [{"raise": RuntimeError("model down")}])
    out, _ = run_agent(fake, "How much notice for PTO?")
    assert out["degraded"] and "temporarily unavailable" in out["answer"]


def test_mcp_outage_degrades_gracefully():
    class DeadMCP:
        tools = [{"name": "search_policy_documents", "description": "", "input_schema": {}}]

        async def call_tool(self, name, args):
            return {"ok": False, "error_code": "mcp_unavailable", "message": "down"}

        async def reconnect(self):
            raise ConnectionError("still down")

        def openai_tools(self, only=None):
            return []

    async def go():
        agent = HRAgent(DeadMCP(), chat_fn=FakeChat({"rag_sufficient": True}, []))
        return await agent.run_turn("How much notice for PTO?", [], None)
    out = asyncio.run(go())
    assert out["degraded"] and "can't reach the HR systems" in out["answer"]
    assert any(s["type"] == "recovery" for s in out["trace"]) and out["escalation"]["escalate"]


def test_false_ticket_claim_is_removed():
    fake = FakeChat({"intent": "remote_work_request", "needs_employee_data": True},
                    [{"text": "You need an exception. I've prepared a ticket for you to confirm."}])
    out, _ = run_agent(fake, "Can I work from Colorado for six weeks starting February 1?", employee="E002")
    assert "ticket" not in out["answer"].lower()
    assert any(t.get("rule") == "false_action_claim_removed" for t in out["trace"])


def test_compliance_policy_sections_become_citable():
    fake = FakeChat({"intent": "remote_work_request", "needs_employee_data": True, "search_query": "remote work policy"},
                    [{"calls": [("check_policy_compliance", {"request_type": "temporary_remote_work", "start_date": "2027-02-01",
                                                             "duration_days": 42, "destination": "CO"})]},
                     {"text": "The annual limit is 30 calendar days [HR-REMOTE-001 §4.3], so you need an exception."}])
    out, _ = run_agent(fake, "Can I work from Colorado for six weeks starting February 1?", employee="E002")
    assert any(c["doc_id"] == "HR-REMOTE-001" and "4.3" in c["section"] for c in out["citations"]), out["unverified_citations"]


def test_date_block_resolves_yearless_dates_forward():
    from agent.orchestrator import HRAgent
    assert "'February 1' means 2027-02-01" in HRAgent._date_block()


def test_combined_citations_are_split_and_verified():
    from rag.answer import split_combined_citations
    assert split_combined_citations("x [HR-REMOTE-001 §4.2; HR-SEC-001 §3] y") == "x [HR-REMOTE-001 §4.2] [HR-SEC-001 §3] y"
    assert split_combined_citations("x [HR-PTO-001 §4.2]") == "x [HR-PTO-001 §4.2]"


def test_false_email_claim_removed_and_failed_checks_cited():
    fake = FakeChat({"intent": "remote_work_request", "needs_employee_data": True},
                    [{"calls": [("check_policy_compliance", {"request_type": "temporary_remote_work", "start_date": "2027-02-01",
                                                             "duration_days": 42, "destination": "CO"})]},
                     {"text": "You need an exception. I've prepared a draft email to your manager. Please review and confirm the email draft."}])
    out, _ = run_agent(fake, "Can I work from Colorado for six weeks starting February 1?", employee="E002")
    assert "draft email" not in out["answer"].lower() and "email draft" not in out["answer"].lower()
    labels = {f"{c['doc_id']} §{c['section']}" for c in out["citations"]}
    assert any("4.2" in l for l in labels) and any("4.3" in l for l in labels)


def test_snippet_matches_the_cited_section_not_just_the_document():
    fake = FakeChat({"intent": "remote_work_request", "needs_employee_data": True},
                    [{"calls": [("check_policy_compliance", {"request_type": "temporary_remote_work", "start_date": "2027-02-01",
                                                             "duration_days": 42, "destination": "CO"})]}, {"text": "x"}])
    out, _ = run_agent(fake, "Can I work from Colorado for six weeks starting February 1?", employee="E002")
    c = next(c for c in out["citations"] if "4.3" in c["section"])
    assert "30" in c["snippet"], c["snippet"]


def test_pto_answer_is_rendered_from_tool_with_balance_and_notice():
    fake = FakeChat({"intent": "pto_request", "needs_employee_data": True},
                    [{"calls": [("check_pto_balance", {"start_date": "2027-02-08", "end_date": "2027-02-10"})]}, {"text": "x"}])
    out, _ = run_agent(fake, "Notice for 3 days PTO and do I have the balance for Feb 8-10?", employee="E002")
    a = out["answer"]
    assert "You can request this time off" in a and "6.5 available" in a and "5 business days" in a and "29" in a
    snippet = next(c["snippet"] for c in out["citations"] if "4.2" in c["section"])
    assert "5 business days" in snippet, snippet


def test_pto_new_hire_and_short_balance_are_flagged():
    fake = FakeChat({"intent": "pto_request", "needs_employee_data": True},
                    [{"calls": [("check_pto_balance", {"start_date": "2027-02-08", "end_date": "2027-02-12"})]}, {"text": "x"}])
    out, _ = run_agent(fake, "PTO Feb 8-12?", employee="E006")
    assert "This request has a problem" in out["answer"] and "only 1.25 available" in out["answer"]


def test_sensitive_reply_is_templated_cited_and_ticket_is_prepared_not_created():
    fake = FakeChat({"intent": "hr_case_sensitive", "sensitive": True, "needs_employee_data": True}, [{"text": "I think that is harassment."}])
    out, _ = run_agent(fake, "My manager keeps making comments about my accent", employee="E009")
    assert "harassment" not in out["answer"].lower() and "People Operations" in out["answer"]
    assert out["pending_actions"] and out["pending_actions"][0]["preview"]["category"] == "Workplace Conduct"
    assert not out["unverified_citations"] and {c["section"] for c in out["citations"]} >= {"6.1-6.3", "4.1-4.2"}
    assert out["escalation"]


def test_balance_snippet_uses_whole_bullet_line():
    fake = FakeChat({"intent": "pto_request", "needs_employee_data": True},
                    [{"calls": [("check_pto_balance", {"start_date": "2027-02-08", "end_date": "2027-02-10"})]}, {"text": "x"}])
    out, _ = run_agent(fake, "PTO Feb 8-10?", employee="E002")
    snippet = next(c["snippet"] for c in out["citations"] if c["section"].startswith("4.4"))
    assert "balance" in snippet.lower() and "Partial" not in snippet, snippet


def test_benefit_and_expense_clarifications_are_dropped_when_the_message_names_them():
    fake = FakeChat({"intent": "benefits_question", "needs_employee_data": True, "missing_info": ["benefit_type"]},
                    [{"calls": [("lookup_benefits_status", {})]}, {"text": "You have a medical plan."}])
    out, _ = run_agent(fake, "what medical benefits do I have?", employee="E002")
    assert not out["clarification"] and "lookup_benefits_status" in tools_used(out)
    fake = FakeChat({"intent": "expense_question", "missing_info": ["expense_item"]}, [{"text": "Laptops are not reimbursable."}])
    out, _ = run_agent(fake, "Do I get reimbursed for a new laptop?", employee="E002")
    assert not out["clarification"]


def test_benefit_clarification_still_asked_when_nothing_is_named():
    fake = FakeChat({"intent": "benefits_question", "needs_employee_data": True, "missing_info": ["benefit_type"]}, [])
    out, _ = run_agent(fake, "tell me about my stuff", employee="E002")
    assert out["clarification"]
