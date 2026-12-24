"""API tests: the real FastAPI app, real MCP server over stdio, real index, scripted LLM."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_agent import FakeChat

PTO_ROUTE = {"intent": "pto_request", "needs_employee_data": True}
PTO_STEPS = [{"calls": [("check_pto_balance", {"start_date": "2027-02-08", "end_date": "2027-02-10"})]}, {"text": "x"}]


def make_client(route=None, steps=None, **kw):
    return TestClient(create_app(chat_fn=FakeChat(route or PTO_ROUTE, steps or PTO_STEPS), **kw))


def test_health_reports_mcp_index_and_llm():
    with make_client() as c:
        r = c.get("/health")
        assert r.status_code == 200
        h = r.json()
        assert h["status"] == "ok" and h["mcp"]["connected"] and h["mcp"]["tools"] >= 5
        assert h["index"]["ready"] and h["index"]["documents"] >= 5 and h["index"]["chunks"] > 50
        assert {"configured", "model"} <= set(h["llm"])


def test_tools_endpoint_lists_discovered_mcp_tools():
    with make_client() as c:
        names = {t["name"] for t in c.get("/tools").json()["tools"]}
        assert {"search_policy_documents", "check_pto_balance", "check_policy_compliance", "create_mock_hr_ticket",
                "draft_hr_email", "lookup_employee_profile"} <= names


def test_employees_and_ui_are_served():
    with make_client() as c:
        emps = c.get("/employees").json()["employees"]
        assert any(e["employee_id"] == "E002" for e in emps)
        page = c.get("/")
        assert page.status_code == 200 and "Meridian Works HR Assistant" in page.text
        assert c.get("/static/app.js").status_code == 200


def test_chat_returns_answer_citations_and_trace():
    with make_client() as c:
        r = c.post("/chat", json={"message": "PTO notice and balance for Feb 8-10?", "employee_id": "e002"})
        assert r.status_code == 200
        j = r.json()
        assert "You can request this time off" in j["answer"] and j["citations"] and j["citations"][0]["snippet"]
        assert [t["tool"] for t in j["tool_trace"]][:2] == ["search_policy_documents", "check_pto_balance"]
        assert j["tool_trace"][1]["arguments"]["employee_id"] == "E002" and j["latency_ms"] > 0


def test_chat_input_validation():
    with make_client() as c:
        assert c.post("/chat", json={"message": ""}).status_code == 422
        assert c.post("/chat", json={"message": "hi", "employee_id": "bad"}).status_code == 422
        assert c.post("/chat", json={"message": "hi", "employee_id": "E999"}).status_code == 404
        assert c.post("/chat", json={"message": "x" * 2001}).status_code == 422
        assert c.post("/chat", json={"message": "hi", "history": [{"role": "system", "content": "x"}]}).status_code == 422


def test_ticket_flow_preview_then_confirm_then_cancel():
    route = {"intent": "hr_case_sensitive", "sensitive": True, "needs_employee_data": True}
    with make_client(route, [{"text": "x"}] * 4) as c:
        j = c.post("/chat", json={"message": "My manager keeps making comments about my accent", "employee_id": "E009"}).json()
        assert j["pending_actions"] and j["escalation"] and "created" not in j["answer"].lower()
        action = j["pending_actions"][0]["action_id"]
        wrong = c.post("/confirm", json={"action_id": action, "employee_id": "E002"}).json()
        assert "only confirm your own" in wrong["answer"]                      # another user cannot confirm it
        done = c.post("/confirm", json={"action_id": action, "employee_id": "E009"}).json()
        assert any(a["type"] == "ticket_created" for a in done["artifacts"]) and "Done." in done["answer"]
        again = c.post("/confirm", json={"action_id": action, "employee_id": "E009"}).json()
        assert "no longer available" in again["answer"]                         # single use
        j2 = c.post("/chat", json={"message": "My manager keeps making comments about my accent", "employee_id": "E009"}).json()
        assert c.post("/cancel", json={"action_id": j2["pending_actions"][0]["action_id"]}).json() == {"cancelled": True}


def test_rate_limit_returns_429():
    with make_client(rate_limit_per_minute=2) as c:
        codes = [c.post("/chat", json={"message": "What's the best pizza place nearby?"}).status_code for _ in range(3)]
        assert codes[-1] == 429 and codes[0] == 200


def test_json_responses_declare_utf8():
    with make_client() as c:
        assert "charset=utf-8" in c.get("/health").headers["content-type"]
        r = c.post("/chat", json={"message": "PTO notice and balance for Feb 8-10?", "employee_id": "E002"})
        assert "charset=utf-8" in r.headers["content-type"] and "§" in r.text


def test_status_page_is_served_and_reads_the_json_endpoints():
    with TestClient(create_app(chat_fn=lambda *a, **k: None)) as c:
        r = c.get("/status")
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert 'fetch("/health?format=json"' in r.text and 'fetch("/tools?format=json"' in r.text
        assert "Uptime" not in r.text and "uptime_seconds" not in r.text and "<table" not in r.text  # the numbers live on /health, not here


def test_health_is_json_for_tools_and_graphical_for_browsers():
    with TestClient(create_app(chat_fn=lambda *a, **k: None)) as c:
        j = c.get("/health")  # no Accept: text/html, as CI, curl and Render send
        assert "application/json" in j.headers["content-type"] and j.json()["mcp"]["connected"] is True
        b = c.get("/health", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
        assert b.status_code == 200 and "text/html" in b.headers["content-type"] and "uptime_seconds" in b.text and "<table" not in b.text
        forced = c.get("/health?format=json", headers={"Accept": "text/html"})
        assert "application/json" in forced.headers["content-type"] and forced.json()["status"] == "ok"
        assert c.get("/health", headers={"Accept": "application/json"}).json()["index"]["documents"] >= 1


def test_tools_is_json_for_programs_and_a_table_for_browsers():
    with TestClient(create_app(chat_fn=lambda *a, **k: None)) as c:
        j = c.get("/tools")
        assert "application/json" in j.headers["content-type"] and len(j.json()["tools"]) >= 5 and j.json()["transport"]
        b = c.get("/tools", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
        assert "text/html" in b.headers["content-type"] and "<table" in b.text and 'fetch("/tools?format=json"' in b.text
        assert "application/json" in c.get("/tools?format=json", headers={"Accept": "text/html"}).headers["content-type"]
