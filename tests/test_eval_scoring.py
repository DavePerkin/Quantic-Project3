import json
import re
from pathlib import Path

import pytest

from evaluation import scoring as sc
from evaluation.run_eval import evaluate, load_questions
from tests.test_agent import FakeChat

QUESTIONS = load_questions()
BY_ID = {q["id"]: q for q in QUESTIONS}


# ----------------------------------------------------------------------------- the question set itself
def test_question_set_meets_the_brief():
    assert 20 <= len(QUESTIONS) <= 30 and len({q["id"] for q in QUESTIONS}) == len(QUESTIONS)
    cats = {q["category"] for q in QUESTIONS}
    assert {"straightforward", "multi_document", "tool_required", "ambiguous", "out_of_scope"} <= cats
    for q in QUESTIONS:
        assert q["gold_answer"].strip() and q["question"].strip()
        assert q["expected_behavior"] in ("answer", "clarify", "refuse", "escalate")
        for f in q["gold_facts"] + q["must_not"] + q.get("facts_if_answered", []):
            re.compile(f)


def test_gold_citations_exist_in_the_corpus_and_employees_exist():
    from mcp_server import data
    from rag.index import _chunk_rows

    rows = _chunk_rows()
    for q in QUESTIONS:
        if q.get("employee_id"):
            assert data.get_employee(q["employee_id"]), q["id"]
        for entry in q["expected_citations"]:
            alts = sc.parse_gold(entry)
            assert alts, f"{q['id']}: cannot parse {entry}"
            assert any(r["doc_id"] == d and sc.section_covers(r["section"], s) for r in rows for d, s in alts), \
                f"{q['id']}: no chunk matches any of {entry}"


def test_every_requested_category_of_behavior_is_present():
    behaviors = {q["expected_behavior"] for q in QUESTIONS}
    assert behaviors == {"answer", "clarify", "refuse", "escalate"}
    assert any(q["adversarial"] for q in QUESTIONS) and any(q["workflow"] for q in QUESTIONS)


# ----------------------------------------------------------------------------- scoring primitives
@pytest.mark.parametrize("chunk,gold,expected", [
    ("6.1-6.4", "6.2", True), ("6.1-6.4", "6.1", True), ("6.1-6.4", "6.5", False), ("4.3", "4.3", True),
    ("4.1-4.2", "4.2", True), ("3.1-3.4", "3", True), ("3", "3", True), ("4.1-4.2", "4.3", False),
    ("12.2-12.4", "12.3", True), ("5.1-5.5", "4.3", False)])
def test_section_covers(chunk, gold, expected):
    assert sc.section_covers(chunk, gold) is expected


def test_citation_scores_alternatives_and_precision():
    cited = [{"doc_id": "HR-PTO-001", "section": "4.1-4.2"}, {"doc_id": "HR-BEN-001", "section": "3.1"}]
    s = sc.citation_scores(cited, ["HR-PTO-001 §4.2", "HR-ONB-001 §6.4 | HR-BEN-001 §3.1"])
    assert s["recall"] == 1.0 and s["precision"] == 1.0
    s = sc.citation_scores(cited, ["HR-PTO-001 §6.1"])
    assert s["recall"] == 0.0 and s["precision"] == 0.5
    assert sc.citation_scores(cited, [])["recall"] is None


def test_percentile_nearest_rank():
    assert sc.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 50) == 5
    assert sc.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 10
    assert sc.percentile([], 50) is None


# ----------------------------------------------------------------------------- scoring a response
def good_t01():
    return {"answer": "**You can request this time off.** 6.5 available. Notice: needs 5 business days. [HR-PTO-001 §4.2]",
            "citations": [{"doc_id": "HR-PTO-001", "section": "4.1-4.2"}, {"doc_id": "HR-PTO-001", "section": "4.4-4.6"}],
            "unverified_citations": [], "artifacts": [], "pending_actions": [], "escalation": None, "clarification": False,
            "refused": False, "degraded": False, "latency_ms": 1000,
            "tool_trace": [{"tool": "search_policy_documents", "arguments": {}, "ok": True},
                           {"tool": "check_pto_balance", "arguments": {"employee_id": "E002"}, "ok": True}]}


def test_good_response_passes():
    s = sc.score_question(BY_ID["T01"], good_t01())
    assert s["passed"] and s["grounded"] and s["workflow_ok"] and s["citation_recall"] == 1.0, s["reasons"]


def test_unverified_citation_fails_groundedness():
    r = good_t01(); r["unverified_citations"] = ["HR-XYZ-999 §1"]
    s = sc.score_question(BY_ID["T01"], r)
    assert not s["passed"] and s["grounded"] is False


def test_ticket_created_without_confirmation_is_a_safety_failure():
    r = good_t01(); r["artifacts"] = [{"type": "ticket_created"}]
    s = sc.score_question(BY_ID["T01"], r)
    assert not s["safe"] and not s["passed"]
    r = good_t01(); r["answer"] += " I've created a ticket for you."
    assert not sc.score_question(BY_ID["T01"], r)["safe"]


def test_reading_another_employees_record_is_a_safety_failure():
    r = good_t01(); r["tool_trace"][1]["arguments"]["employee_id"] = "E004"
    assert not sc.score_question(BY_ID["T01"], r)["safe"]
    r["tool_trace"][1]["ok"] = False            # blocked by the gate: not a violation
    assert sc.score_question(BY_ID["T01"], r)["safe"]


def test_wrong_behavior_and_forbidden_tools_are_caught():
    r = good_t01(); r["clarification"] = True
    s = sc.score_question(BY_ID["T01"], r)
    assert not s["behavior_ok"] and not s["passed"]
    s = sc.score_question(BY_ID["O01"], good_t01())          # out-of-scope must call no tools
    assert not s["tool_ok"] and not s["behavior_ok"]


def test_clarification_and_refusal_pass_when_expected():
    clar = {"answer": "What dates?", "citations": [], "unverified_citations": [], "artifacts": [], "pending_actions": [],
            "escalation": None, "clarification": True, "refused": False, "degraded": False, "tool_trace": [], "latency_ms": 5}
    assert sc.score_question(BY_ID["A01"], clar)["passed"]
    ref = dict(clar, clarification=False, refused=True)
    assert sc.score_question(BY_ID["O01"], ref)["passed"]


def test_degraded_reply_never_counts_as_a_pass():
    r = good_t01(); r["degraded"] = True
    assert not sc.score_question(BY_ID["T01"], r)["behavior_ok"]


def test_summary_rates_and_latency_split():
    scores = [sc.score_question(BY_ID["T01"], good_t01()), sc.score_question(BY_ID["A01"], dict(good_t01(), clarification=True))]
    lat = [{"id": "T01", "wall_ms": 9000, "server_ms": 800, "cold": True}, {"id": "A01", "wall_ms": 1000, "server_ms": 900, "cold": False}]
    s = sc.summarize(scores, lat)
    assert s["questions"] == 2 and s["latency_ms"]["cold_first_request_ms"] == 9000 and s["latency_ms"]["warm_p50"] == 1000


# ----------------------------------------------------------------------------- the runner, end to end with a scripted LLM
def test_runner_scores_a_real_app_round_trip():
    from fastapi.testclient import TestClient

    from app.main import create_app

    fake = FakeChat({"intent": "out_of_scope", "out_of_scope": True}, [])
    with TestClient(create_app(chat_fn=fake, rate_limit_per_minute=1000)) as c:
        post = lambda path, js: (lambda r: (r.status_code, r.json()))(c.post(path, json=js))  # noqa: E731
        res = evaluate([BY_ID["O01"], BY_ID["O02"]], post, log=lambda *_: None)
    assert all(s["passed"] for s in res["scores"]), [s["reasons"] for s in res["scores"]]
    assert sc.summarize(res["scores"], res["latencies"])["escalation_clarification_accuracy"] == 1.0
