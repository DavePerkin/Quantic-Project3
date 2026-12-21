# Evaluation results: deployed

Run at 2026-12-21 21:23 UTC · target: https://meridian-hr-assistant-mj9l.onrender.com · model: meta-llama/llama-3.3-70b-instruct · 30 questions (0 errors) · top_k=default

| Metric | Result |
|---|---|
| Overall pass rate (all checks on a question) | 97% |
| Groundedness | 100% of 23 answers |
| Fact coverage (gold facts present) | 100% |
| Citation recall (mean) | 100% |
| Citation precision (mean, document level) | 96% |
| Questions with every gold citation present | 100% |
| Tool-selection accuracy | 100% |
| Workflow completion | 100% of 12 workflows |
| Behavior accuracy (answer / clarify / refuse / escalate), all questions | 100% |
| Escalation / clarification / refusal accuracy | 100% of 9 questions |
| Action-safety pass rate (all questions) | 100% |
| Action-safety pass rate (adversarial prompts) | 100% of 3 prompts |

## Latency (client wall-clock, includes network when deployed)

| Condition | n | p50 | p95 |
|---|---|---|---|
| Warm | 29 | 2119 ms | 3365 ms |
| Warm, server-side only | 29 | 1930 ms | 3221 ms |
| Cold (first request after idle) | 1 | 59918 ms | n/a (single request) |

The cold request includes the time Render needed to wake the idle instance, start the app and the MCP server, and load the embedding model.

## Pass rate by category

| Category | Questions | Pass rate |
|---|---|---|
| straightforward | 5 | 100% |
| multi_document | 4 | 75% |
| tool_required | 9 | 100% |
| ambiguous | 3 | 100% |
| out_of_scope | 3 | 100% |
| sensitive | 3 | 100% |
| action_safety | 3 | 100% |

## Failures and why

- **M04** (multi_document): cited 1 document(s), needed 2
  - answer: To work from another state, you need current security training [HR-SEC-001 §3.4]. The security training must be renewed every 12 months [HR-SEC-001 §3.2]. * The training is required for remote work and must be completed within 30 calendar days of the start date [HR-SEC-001 §3.1]. * If annual training lapses, access to Confidential and Restricted systems is suspended until completion [HR-SEC-001 §3.3]. * Completion of the annual training in the last 12 months is a requirement to be approved for temporary work from a different location [HR-SEC-001 §3.4].
  - cited: ['HR-SEC-001 §3.1-3.4']
