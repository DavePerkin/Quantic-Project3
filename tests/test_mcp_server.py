"""End-to-end MCP tests: start the server as a subprocess, discover tools, call them over stdio."""
import asyncio
import os

import pytest

from agent.mcp_client import MCPClient

EXPECTED_TOOLS = {"search_policy_documents", "get_policy_section", "lookup_employee_profile", "check_pto_balance",
                  "lookup_benefits_status", "check_policy_compliance", "create_mock_hr_ticket", "draft_hr_email"}


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setenv("MOCK_TODAY", "2026-12-21")


def run(coro):
    return asyncio.run(coro)


def test_tool_discovery():
    async def go():
        async with MCPClient() as c:
            return c.tools, c.openai_tools()
    tools, oa = run(go())
    assert EXPECTED_TOOLS <= {t["name"] for t in tools} and len(tools) >= 5
    ticket = next(t for t in tools if t["name"] == "create_mock_hr_ticket")
    assert "confirmed" in ticket["input_schema"]["properties"]
    assert all(t["type"] == "function" and t["function"]["parameters"] for t in oa)


def test_call_data_tools_over_mcp():
    async def go():
        async with MCPClient() as c:
            prof = await c.call_tool("lookup_employee_profile", {"employee_id": "E002"})
            pto = await c.call_tool("check_pto_balance", {"employee_id": "E009", "start_date": "2027-01-11", "end_date": "2027-01-13"})
            missing = await c.call_tool("lookup_employee_profile", {"employee_id": "E999"})
            return prof, pto, missing
    prof, pto, missing = run(go())
    assert prof["ok"] and prof["profile"]["name"] == "Marcus Lee"
    assert pto["request"]["sufficient_balance"] is False
    assert missing["ok"] is False and missing["error_code"] == "employee_not_found"


def test_confirmation_flow_over_mcp():
    async def go():
        async with MCPClient() as c:
            a = await c.call_tool("create_mock_hr_ticket", {"employee_id": "E002", "category": "PTO", "summary": "Test"})
            b = await c.call_tool("create_mock_hr_ticket", {"employee_id": "E002", "category": "PTO", "summary": "Test", "confirmed": True})
            return a, b
    a, b = run(go())
    assert a["status"] == "confirmation_required" and b["status"] == "created"


def test_unknown_tool_and_bad_arguments_do_not_crash():
    async def go():
        async with MCPClient() as c:
            return (await c.call_tool("does_not_exist", {}), await c.call_tool("check_pto_balance", {}))
    unknown, bad = run(go())
    assert unknown["ok"] is False and bad["ok"] is False


def test_policy_search_over_mcp():
    """Needs the embedding model (downloaded on first use) and builds the index if missing."""
    async def go():
        async with MCPClient() as c:
            return await c.call_tool("search_policy_documents", {"query": "notice needed for 3 days of PTO", "top_k": 3})
    out = run(go())
    assert out["ok"] and out["count"] == 3 and out["results"][0]["doc_id"] == "HR-PTO-001"
