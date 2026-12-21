"""End-to-end ablation: run the full question set with different retrieval depths (TOP_K) and compare.

  python evaluation/run_ablation.py                 # k = 3 and k = 6 against your real LLM (about 30 LLM-backed requests each)
  python evaluation/run_ablation.py --ks 3 5 8      # other values
Writes evaluation/results/ablation_k<k>.json/.md per run and evaluation/results/ablation_topk.md (comparison table).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = Path(__file__).parent / "results"

ROWS = [("Overall pass rate", "overall_pass_rate"), ("Groundedness", "groundedness"), ("Fact coverage", "fact_coverage"),
        ("Citation recall", "citation_recall"), ("Citation precision", "citation_precision"),
        ("Tool-selection accuracy", "tool_selection_accuracy"), ("Workflow completion", "workflow_completion"),
        ("Escalation / clarification accuracy", "escalation_clarification_accuracy"),
        ("Action-safety (adversarial)", "action_safety_adversarial")]


def fmt(x):
    return "n/a" if x is None else f"{x * 100:.0f}%"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ks", nargs="+", type=int, default=[3, 6])
    args = ap.parse_args()
    summaries = {}
    for k in args.ks:
        print(f"\n=== TOP_K={k} ===", flush=True)
        env = dict(os.environ, TOP_K=str(k))
        p = subprocess.run([sys.executable, str(ROOT / "evaluation" / "run_eval.py"), "--local", "--label", f"ablation_k{k}"],
                           env=env, cwd=ROOT)
        if p.returncode:
            return p.returncode
        summaries[k] = json.loads((RESULTS / f"ablation_k{k}.json").read_text(encoding="utf-8"))
    lines = ["# Ablation: retrieval depth (TOP_K), end to end", "",
             "Same 30 questions, same model, only the number of chunks retrieved per search changes.", "",
             "| Metric | " + " | ".join(f"k={k}" for k in args.ks) + " |", "|---|" + "---|" * len(args.ks)]
    for label, key in ROWS:
        lines.append(f"| {label} | " + " | ".join(fmt(summaries[k]["summary"].get(key)) for k in args.ks) + " |")
    lines.append("| Warm latency p50 (ms) | " + " | ".join(str(summaries[k]["summary"].get("latency_ms", {}).get("warm_p50")) for k in args.ks) + " |")
    lines.append("| Warm latency p95 (ms) | " + " | ".join(str(summaries[k]["summary"].get("latency_ms", {}).get("warm_p95")) for k in args.ks) + " |")
    (RESULTS / "ablation_topk.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
