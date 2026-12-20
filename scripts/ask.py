"""Ask the policy assistant a question from the command line.

Examples:
  python scripts/ask.py "How much notice do I need for 3 days of PTO?"
  python scripts/ask.py "Can I expense a laptop?" --retrieve-only     (no LLM call, shows scores)
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag.answer import answer_question  # noqa: E402
from rag.config import TOP_K  # noqa: E402
from rag.index import search  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("-k", type=int, default=TOP_K)
    ap.add_argument("--retrieve-only", action="store_true", help="show retrieved chunks and scores only")
    args = ap.parse_args()

    if args.retrieve_only:
        for r in search(args.question, k=args.k):
            print(f"{r['score']:.3f}  {r['doc_id']} §{r['section']}  {r['section_title']}")
            print(f"       {r['snippet'][:160]}")
        sys.exit(0)

    out = answer_question(args.question, k=args.k)
    print(out["answer"], "\n")
    if out["refused"]:
        print(f"(refused: {out['reason']})")
    print("Citations:")
    for c in out["citations"]:
        print(f"  - {c['doc_id']} §{c['section']} ({c['section_title']}): {c['snippet'][:120]}")
    if out["unverified_citations"]:
        print("Unverified citations:", out["unverified_citations"])
    print(f"\nRetrieved: " + ", ".join(f"{r['doc_id']} §{r['section']} ({r['score']})" for r in out["retrieved"]))
    print(f"Latency: {out['latency_ms']} ms")
