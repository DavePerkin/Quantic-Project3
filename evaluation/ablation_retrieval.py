"""Retrieval ablation (no LLM needed, no API cost).

Measures, for every question flagged "retrieval_eval" in questions.json, whether the gold policy section appears in the top-k
retrieved chunks (recall@k) and how high (MRR). Variants:
  * top-k:        k = 1, 3, 5, 6, 8      (same index)
  * chunk size:   MAX_CHUNK_WORDS = 120, 350 (current default), 800   (each builds a temporary index)

  python evaluation/ablation_retrieval.py            # writes evaluation/results/ablation_retrieval.json and .md
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KS = [1, 3, 5, 6, 8]
CHUNK_SIZES = [120, 350, 800]
RESULTS = Path(__file__).parent / "results"


def worker() -> None:
    """Runs inside a subprocess whose env selects the chunk size and index location."""
    from evaluation.run_eval import load_questions
    from evaluation.scoring import parse_gold, section_covers
    from rag.index import build_index, search

    stats = build_index()
    qs = [q for q in load_questions() if q.get("retrieval_eval")]
    per_k = {k: {"hits": 0, "rr": 0.0} for k in KS}
    detail = []
    for q in qs:
        gold = [alt for entry in q["expected_citations"] for alt in parse_gold(entry)]
        res = search(q.get("retrieval_query") or q["question"], k=max(KS))
        rank = next((i + 1 for i, r in enumerate(res)
                     if any(r["doc_id"] == d and section_covers(r["section"], s) for d, s in gold)), None)
        detail.append({"id": q["id"], "rank": rank})
        for k in KS:
            if rank and rank <= k:
                per_k[k]["hits"] += 1
                per_k[k]["rr"] += 1 / rank
    n = len(qs)
    print(json.dumps({"n": n, "chunks": stats.get("chunks"), "detail": detail,
                      "recall": {k: round(v["hits"] / n, 3) for k, v in per_k.items()},
                      "mrr": {k: round(v["rr"] / n, 3) for k, v in per_k.items()}}))


def run_variant(words: int) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, MAX_CHUNK_WORDS=str(words), CHROMA_DIR=tmp,
                   MIN_CHUNK_WORDS=str(min(60, words // 2)), OVERLAP_WORDS=str(min(40, words // 4)))
        p = subprocess.run([sys.executable, __file__, "--worker"], env=env, capture_output=True, text=True, cwd=ROOT)
        if p.returncode:
            raise SystemExit(f"variant {words} failed:\n{p.stderr[-1500:]}")
        return json.loads(p.stdout.strip().splitlines()[-1])


def main() -> int:
    if "--worker" in sys.argv:
        worker()
        return 0
    out = {}
    for w in CHUNK_SIZES:
        print(f"chunk size {w} words ...", flush=True)
        out[w] = run_variant(w)
    lines = ["# Retrieval ablation", "",
             f"{out[CHUNK_SIZES[0]]['n']} questions with a known gold section. "
             "Recall@k = share of questions whose gold section is among the top k chunks; MRR = mean reciprocal rank of the first gold hit.", "",
             "| Max chunk words | Chunks | " + " | ".join(f"R@{k}" for k in KS) + " | " + " | ".join(f"MRR@{k}" for k in KS) + " |",
             "|---|---|" + "---|" * (2 * len(KS))]
    for w, r in out.items():
        mark = " (default)" if w == 350 else ""
        lines.append(f"| {w}{mark} | {r['chunks']} | " + " | ".join(f"{r['recall'][str(k)]:.2f}" for k in KS) + " | "
                     + " | ".join(f"{r['mrr'][str(k)]:.2f}" for k in KS) + " |")
    misses = [d["id"] for d in out[350]["detail"] if not d["rank"] or d["rank"] > 5]
    lines += ["", f"Questions whose gold section is not in the default top-5: {', '.join(misses) or 'none'}."]
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "ablation_retrieval.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    (RESULTS / "ablation_retrieval.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
