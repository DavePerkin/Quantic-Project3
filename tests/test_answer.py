"""Answer-layer tests with the retriever and the LLM mocked: no network, no model, no API key."""
from types import SimpleNamespace

from rag import answer as ans

CHUNK = {"chunk_id": "HR-PTO-001:4.1-4.2", "doc_id": "HR-PTO-001", "title": "Paid Time Off (PTO) Policy",
         "section": "4.1-4.2", "section_numbers": ["4.1", "4.2"], "section_title": "How to request; Notice",
         "heading_path": "x", "score": 0.84, "text": "header\nRequests of 3 or more days need 5 business days notice.",
         "snippet": "Requests of 3 or more days need 5 business days notice."}


def fake_llm(content):
    msg = SimpleNamespace(content=content)
    return lambda messages, **kw: SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def test_low_score_is_refused_without_calling_llm(monkeypatch):
    monkeypatch.setattr(ans, "search", lambda *a, **k: [dict(CHUNK, score=0.2)])
    monkeypatch.setattr(ans, "chat", lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM called")))
    out = ans.answer_question("What is the capital of France?")
    assert out["refused"] and out["citations"] == []


def test_citations_are_verified_against_retrieved(monkeypatch):
    monkeypatch.setattr(ans, "search", lambda *a, **k: [CHUNK])
    monkeypatch.setattr(ans, "chat", fake_llm("Policy: 5 business days [HR-PTO-001 §4.2]. Also [HR-XYZ-999 §1.1]."))
    out = ans.answer_question("notice for 3 days of PTO?")
    assert [c["section"] for c in out["citations"]] == ["4.1-4.2"]
    assert out["unverified_citations"] == ["HR-XYZ-999 §1.1"]


def test_exact_range_label_is_accepted(monkeypatch):
    monkeypatch.setattr(ans, "search", lambda *a, **k: [CHUNK])
    monkeypatch.setattr(ans, "chat", fake_llm("Policy: see [HR-PTO-001 §4.1-4.2]."))
    out = ans.answer_question("notice?")
    assert len(out["citations"]) == 1 and not out["unverified_citations"]
