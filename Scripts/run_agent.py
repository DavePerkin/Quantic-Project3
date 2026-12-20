"""Chat with the HR agent in the terminal (uses the real LLM and the real MCP server).

  python scripts/run_agent.py --employee E002
  python scripts/run_agent.py --employee E002 "Can I take three days of PTO next week?"

In the chat, type  /confirm <action_id>  to confirm a prepared ticket, and  /quit  to leave.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.mcp_client import MCPClient  # noqa: E402
from agent.orchestrator import HRAgent  # noqa: E402


def show(out: dict, verbose: bool) -> None:
    print("\n" + out["answer"] + "\n")
    for c in out.get("citations", []):
        print(f"  [{c['doc_id']} §{c['section']}] {c['snippet'][:140]}")
    for a in out.get("artifacts", []):
        if a["type"] == "email_draft":
            print(f"\n  EMAIL DRAFT (not sent)\n  To: {a['to_name']} <{a['to']}>\n  Subject: {a['subject']}\n"
                  + "\n".join("  " + line for line in a["body"].splitlines()))
    for p in out.get("pending_actions", []):
        print(f"\n  PENDING: {p['label']}: {json.dumps(p['preview'])}\n  -> type /confirm {p['action_id']} to create it")
    if out.get("escalation"):
        print(f"\n  ESCALATION: {out['escalation']['target']}: {out['escalation']['reason']}")
    print("\n  Trace:")
    for s in out["trace"]:
        if s["type"] == "tool_call":
            args = json.dumps(s["arguments"])
            print(f"   {s['step']:>2}. tool {s['tool']} {args if verbose else args[:90]}  ->  {s['result_summary'][:110]}"
                  f"  ({s['duration_ms']} ms)")
        elif s["type"] != "request":
            detail = {k: v for k, v in s.items() if k not in ("step", "type", "t_ms")}
            print(f"   {s['step']:>2}. {s['type']}: {json.dumps(detail)[:150]}")
    print(f"  Total: {out['latency_ms']} ms")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--employee", help="signed-in employee ID, e.g. E002")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    async with MCPClient() as mcp:
        agent = HRAgent(mcp)
        history: list[dict] = []
        pending_q = args.question
        while True:
            q = pending_q or input("\nyou> ").strip()
            pending_q = None
            if q in ("/quit", "/exit", ""):
                break
            if q.startswith("/confirm"):
                out = await agent.confirm_action(q.split()[-1], args.employee)
            else:
                out = await agent.run_turn(q, history, args.employee)
                history += [{"role": "user", "content": q}, {"role": "assistant", "content": out["answer"]}]
            show(out, args.verbose)
            if args.question and not sys.stdin.isatty():
                break
            if args.question and pending_q is None and not out.get("pending_actions"):
                break


if __name__ == "__main__":
    asyncio.run(main())
