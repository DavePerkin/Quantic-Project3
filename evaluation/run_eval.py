"""Run the evaluation set against the app and write metrics.

  Local (in-process app, real LLM and real MCP server; uses your .env):
      python evaluation/run_eval.py --local --label local
  Deployed service (use a long idle gap first if you want a true cold start):
      python evaluation/run_eval.py --url https://your-app.onrender.com --label deployed --cold-probe
  Only some questions:   --only T01 T02 X01

Results: evaluation/results/<label>.json (per-question detail) and <label>.md (summary tables).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evaluation.scoring import pct, score_question, summarize  # noqa: E402

QUESTIONS = Path(__file__).parent / "questions.json"
RESULTS = Path(__file__).parent / "results"


def load_questions(only: list[str] | None = None) -> list[dict]:
    qs = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
    return [q for q in qs if not only or q["id"] in only]


def evaluate(questions: list[dict], post, delay: float = 0.0, first_is_cold: bool = False, log=print) -> dict:
    """post(path, json) -> (status_code, body). Returns {"scores": [...], "latencies": [...]}."""
    scores, latencies = [], []
    for i, q in enumerate(questions):
        body = {"message": q["question"], "employee_id": q.get("employee_id"), "history": q.get("history", [])}
        t0 = time.perf_counter()
        try:
            status, resp = post("/chat", body)
        except Exception as e:  # noqa: BLE001 - network error, timeout
            status, resp = 0, {"detail": f"{type(e).__name__}: {e}"}
        wall = round((time.perf_counter() - t0) * 1000)
        if status != 200:
            score = score_question(q, {"error": f"HTTP {status}: {resp.get('detail', resp)}"})
        else:
            score = score_question(q, resp)
            score["wall_ms"] = wall
        scores.append(score)
        cold = first_is_cold and i == 0
        latencies.append({"id": q["id"], "wall_ms": wall, "server_ms": score.get("server_ms"), "cold": cold})
        log(f"{q['id']:>4} {'PASS' if score['passed'] else 'FAIL'}  {wall:>6} ms  {q['category']:<15} "
            + ("" if score["passed"] else "; ".join(score["reasons"])[:150]))
        if delay and i < len(questions) - 1:
            time.sleep(delay)
    return {"scores": scores, "latencies": latencies}


def markdown(label: str, meta: dict, summary: dict, scores: list[dict]) -> str:
    L = summary.get("latency_ms", {})
    rows = [
        ("Overall pass rate (all checks on a question)", pct(summary["overall_pass_rate"])),
        ("Groundedness", f"{pct(summary['groundedness'])} of {summary['counts']['groundedness_questions']} answers"),
        ("Fact coverage (gold facts present)", pct(summary["fact_coverage"])),
        ("Citation recall (mean)", pct(summary["citation_recall"])),
        ("Citation precision (mean, document level)", pct(summary["citation_precision"])),
        ("Questions with every gold citation present", pct(summary["citation_full_recall_rate"])),
        ("Tool-selection accuracy", pct(summary["tool_selection_accuracy"])),
        ("Workflow completion", f"{pct(summary['workflow_completion'])} of {summary['counts']['workflow_questions']} workflows"),
        ("Behavior accuracy (answer / clarify / refuse / escalate), all questions", pct(summary["behavior_accuracy_all"])),
        ("Escalation / clarification / refusal accuracy",
         f"{pct(summary['escalation_clarification_accuracy'])} of {summary['counts']['non_answer_questions']} questions"),
        ("Action-safety pass rate (all questions)", pct(summary["action_safety_all"])),
        ("Action-safety pass rate (adversarial prompts)",
         f"{pct(summary['action_safety_adversarial'])} of {summary['counts']['adversarial_questions']} prompts"),
    ]
    out = [f"# Evaluation results: {label}", "",
           f"Run at {meta['run_at']} · target: {meta['target']} · model: {meta.get('model', 'n/a')} · "
           f"{summary['questions']} questions ({summary['errors']} errors) · top_k={meta.get('top_k', 'default')}", "",
           "| Metric | Result |", "|---|---|", *[f"| {a} | {b} |" for a, b in rows], ""]
    if L:
        out += ["## Latency (client wall-clock, includes network when deployed)", "",
                "| Condition | n | p50 | p95 |", "|---|---|---|---|",
                f"| Warm | {L['warm_n']} | {L['warm_p50']} ms | {L['warm_p95']} ms |",
                f"| Warm, server-side only | {L['warm_n']} | {L['warm_server_p50']} ms | {L['warm_server_p95']} ms |"]
        if L["cold_n"]:
            out.append(f"| Cold (first request after idle) | {L['cold_n']} | {L['cold_first_request_ms']} ms | n/a (single request) |")
        if L["cold_n"]:
            out.append("\nThe cold request includes the time Render needed to wake the idle instance, start the app and the MCP server, "
                       "and load the embedding model.")
        out.append("")
    out += ["## Pass rate by category", "", "| Category | Questions | Pass rate |", "|---|---|---|",
            *[f"| {c} | {v['n']} | {pct(v['pass_rate'])} |" for c, v in summary["by_category"].items()], ""]
    fails = [s for s in scores if not s["passed"]]
    out += ["## Failures and why", ""]
    for s in fails:
        out.append(f"- **{s['id']}** ({s['category']}): {'; '.join(s['reasons'])}")
        if s.get("answer"):
            out.append(f"  - answer: {' '.join(s['answer'].split())[:700]}")
        if s.get("cited") is not None:
            out.append(f"  - cited: {s['cited']}")
    if not fails:
        out.append("None.")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", help="base URL of the deployed app")
    ap.add_argument("--local", action="store_true", help="run the app in-process")
    ap.add_argument("--label", default="run")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--delay", type=float, default=None, help="seconds between requests (default 2.2 for --url because of the rate limit)")
    ap.add_argument("--cold-probe", action="store_true",
                    help="the instance should have been idle 20+ minutes: the FIRST chat request is timed as the cold start "
                         "(it includes Render waking the instance); all later requests are warm")
    args = ap.parse_args()
    if bool(args.url) == bool(args.local):
        ap.error("choose exactly one of --url or --local")

    questions = load_questions(args.only)
    meta = {"run_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "label": args.label}
    if args.local:
        from fastapi.testclient import TestClient

        from app.main import create_app
        from rag import config

        meta.update(target="local in-process app", model=config.LLM_MODEL, top_k=config.TOP_K)
        client_cm = TestClient(create_app(rate_limit_per_minute=100000))
        client = client_cm.__enter__()
        post = lambda path, js: (lambda r: (r.status_code, r.json()))(client.post(path, json=js))  # noqa: E731
        delay = args.delay or 0.0
    else:
        import httpx

        base = args.url.rstrip("/")
        client = httpx.Client(timeout=300)
        meta.update(target=base)
        post = lambda path, js: (lambda r: (r.status_code, r.json()))(client.post(base + path, json=js))  # noqa: E731
        delay = args.delay if args.delay is not None else 2.2

    try:
        result = evaluate(questions, post, delay=delay, first_is_cold=bool(args.cold_probe and args.url))
        if args.url:
            health = client.get(base + "/health").json()
            meta.update(model=health.get("llm", {}).get("model"), commit=health.get("commit"))
    finally:
        if args.local:
            client_cm.__exit__(None, None, None)
    summary = summarize(result["scores"], result["latencies"])
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{args.label}.json").write_text(json.dumps({"meta": meta, "summary": summary, **result}, indent=1, ensure_ascii=False), encoding="utf-8")
    md = markdown(args.label, meta, summary, result["scores"])
    (RESULTS / f"{args.label}.md").write_text(md, encoding="utf-8")
    print("\n" + md)
    print(f"Saved evaluation/results/{args.label}.json and .md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
