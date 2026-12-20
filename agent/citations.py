"""Helpers to turn a retrieved chunk into a short supporting snippet for a citation."""
from __future__ import annotations

import re

STOP = set("a an the and or of to in on for is are be it this that with as at by from can i my me you your do does "
           "what how when which if not no yes will may must should would".split())


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") else w


def _words(text: str) -> set[str]:
    toks = re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))
    return {_stem(w) for w in toks if w not in STOP and (len(w) > 1 or w.isdigit())}


def sentences(chunk_text: str) -> list[str]:
    body = chunk_text.split("\n", 1)[1] if "\n" in chunk_text else chunk_text
    parts = re.split(r"(?<=[.!?])\s+|\n+", body)
    return [p.strip(" -|") for p in parts if len(p.strip(" -|")) > 15]


def claim_for_label(answer: str, label: str) -> str:
    """The sentence (or line) in the answer that carries the given citation label."""
    for piece in re.split(r"(?<=[.!?])\s+(?!\[)|\n+", answer):
        if label in piece:
            return piece
    return answer


def best_snippet(chunk_text: str, claim: str, limit: int = 300) -> str:
    """Pick the chunk sentence(s) that overlap most with the claim being cited."""
    sents = sentences(chunk_text)
    if not sents:
        return " ".join(chunk_text.split())[:limit]
    target = _words(claim)
    scored = sorted(range(len(sents)), key=lambda i: (-len(_words(sents[i]) & target), i))
    i = scored[0]
    snippet = sents[i]
    if len(snippet) < 120 and i + 1 < len(sents):
        snippet += " " + sents[i + 1]
    snippet = " ".join(snippet.split())
    return snippet if len(snippet) <= limit else snippet[:limit].rstrip() + "..."


_CITE = re.compile(r"\[(HR-[A-Z]+-\d{3})\s*§\s*([^\]]+?)\]")


def claim_for_chunk(answer: str, chunk: dict) -> str:
    """The sentence in the answer that cites this specific chunk (matched by section, not just document)."""
    nums = chunk.get("section_numbers", []) or []

    def cited(doc: str, sec: str) -> bool:
        sec = sec.strip()
        return (doc == chunk["doc_id"] and (sec == chunk["section"] or sec in chunk["section"].split("-")
                or sec in nums or any(n.startswith(sec + ".") for n in nums)))

    for line in answer.split("\n"):  # one claim per line in rendered answers; long model paragraphs fall back to sentences
        pieces = [line] if len(line) <= 320 else re.split(r"(?<=[.!?])\s+(?!\[)", line)
        for piece in pieces:
            if any(cited(d, sec) for d, sec in _CITE.findall(piece)):
                return piece
    return answer
