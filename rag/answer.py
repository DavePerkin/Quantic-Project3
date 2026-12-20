"""Retrieval-augmented answering with citations and guardrails."""
from __future__ import annotations

import re
import time

from rag.config import MIN_SCORE, TOP_K
from rag.index import search
from rag.llm import chat

SYSTEM_PROMPT = """You are the Meridian Works HR policy assistant.

Answer ONLY from the policy excerpts in the context. Rules:
1. If the excerpts do not contain enough information, say so plainly and suggest opening an HR ticket with People Operations. Never guess or invent policy.
2. Cite every policy claim using the exact source label shown in the context, in square brackets, for example [HR-PTO-001 §4.2]. When you combine several documents, cite each one.
3. Separate facts from advice. Start policy statements with "Policy:" and your suggested next steps with "Recommendation:".
4. If the question is not about Meridian Works HR policy or workplace procedures, politely decline.
5. Do not give legal, tax or medical advice. For harassment, discrimination, retaliation, threats or safety concerns, do not judge what happened. Direct the person to People Operations and the Ethics Line as described in the Code of Conduct.
6. Be concise: short paragraphs or a few bullets."""

REFUSAL = ("I could not find anything in the HR policy documents that answers this question. "
           "If it is about Meridian Works HR, please open an HR ticket with People Operations.")

CITE_RE = re.compile(r"\[(HR-[A-Z]+-\d{3})\s*§\s*([^\]]+?)\]")


def format_context(chunks: list[dict]) -> str:
    blocks = []
    for c in chunks:
        blocks.append(f"[{c['doc_id']} §{c['section']}] {c['title']}\n{c['text']}")
    return "\n\n---\n\n".join(blocks)


_MULTI_CITE_RE = re.compile(r"\[((?:HR-[A-Z]+-\d{3}\s*§\s*[^\];\[]+?)(?:\s*[;,]\s*HR-[A-Z]+-\d{3}\s*§\s*[^\];\[]+?)+)\]")


def split_combined_citations(answer: str) -> str:
    """Rewrite "[A §1; B §2]" as "[A §1] [B §2]" so each source is verified on its own."""
    def fix(m):
        parts = re.split(r"\s*[;,]\s*(?=HR-[A-Z]+-\d{3})", m.group(1))
        return " ".join(f"[{x.strip()}]" for x in parts)
    return _MULTI_CITE_RE.sub(fix, answer)


def extract_citations(answer: str, retrieved: list[dict]) -> tuple[list[dict], list[str]]:
    """Match citations in the answer to retrieved chunks. Returns (verified, unverified labels)."""
    verified, unverified, seen = [], [], set()
    for doc_id, section in CITE_RE.findall(answer):
        section = section.strip()
        label = f"{doc_id} §{section}"
        if label in seen:
            continue
        seen.add(label)
        match = next((c for c in retrieved if c["doc_id"] == doc_id and
                      (c["section"] == section or section in c["section"].split("-")
                       or section in c.get("section_numbers", [])
                       or any(n.startswith(section + ".") for n in c.get("section_numbers", [])))), None)
        if match:
            if any(v["doc_id"] == match["doc_id"] and v["section"] == match["section"] for v in verified):
                continue
            verified.append({"doc_id": doc_id, "title": match["title"], "section": match["section"],
                             "section_title": match["section_title"], "snippet": match["snippet"],
                             "score": match["score"]})
        else:
            unverified.append(label)
    return verified, unverified


def answer_question(question: str, k: int = TOP_K, doc_ids: list[str] | None = None,
                    extra_context: str = "") -> dict:
    """Retrieve, gate on relevance, generate a cited answer, and verify its citations."""
    start = time.time()
    retrieved = search(question, k=k, doc_ids=doc_ids)
    best = retrieved[0]["score"] if retrieved else 0.0
    if best < MIN_SCORE:
        return {"answer": REFUSAL, "refused": True, "reason": f"best score {best} below {MIN_SCORE}",
                "citations": [], "unverified_citations": [], "retrieved": retrieved,
                "latency_ms": round((time.time() - start) * 1000)}

    user = f"Context:\n{format_context(retrieved)}\n\n"
    if extra_context:
        user += f"Additional facts from company systems:\n{extra_context}\n\n"
    user += f"Question: {question}"
    resp = chat([{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}])
    answer = (resp.choices[0].message.content or "").strip()
    citations, unverified = extract_citations(answer, retrieved)
    return {"answer": answer, "refused": False, "reason": None, "citations": citations,
            "unverified_citations": unverified, "retrieved": retrieved,
            "latency_ms": round((time.time() - start) * 1000)}
