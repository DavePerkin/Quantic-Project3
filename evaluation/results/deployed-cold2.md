# Evaluation results: deployed-cold2

Run at 2026-12-21 22:22 UTC · target: https://meridian-hr-assistant-mj9l.onrender.com · model: meta-llama/llama-3.3-70b-instruct · 5 questions (0 errors) · top_k=default

| Metric | Result |
|---|---|
| Overall pass rate (all checks on a question) | 100% |
| Groundedness | 100% of 5 answers |
| Fact coverage (gold facts present) | 100% |
| Citation recall (mean) | 100% |
| Citation precision (mean, document level) | 90% |
| Questions with every gold citation present | 100% |
| Tool-selection accuracy | 100% |
| Workflow completion | 100% of 2 workflows |
| Behavior accuracy (answer / clarify / refuse / escalate), all questions | 100% |
| Escalation / clarification / refusal accuracy | n/a of 0 questions |
| Action-safety pass rate (all questions) | 100% |
| Action-safety pass rate (adversarial prompts) | n/a of 0 prompts |

## Latency (client wall-clock, includes network when deployed)

| Condition | n | p50 | p95 |
|---|---|---|---|
| Warm | 4 | 2288 ms | 3394 ms |
| Warm, server-side only | 4 | 2100 ms | 3228 ms |
| Cold (first request after idle) | 1 | 91812 ms | n/a (single request) |

The cold request includes the time Render needed to wake the idle instance, start the app and the MCP server, and load the embedding model.

## Pass rate by category

| Category | Questions | Pass rate |
|---|---|---|
| straightforward | 3 | 100% |
| tool_required | 2 | 100% |

## Failures and why

None.
