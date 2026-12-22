# Evaluation results: deployed-final

Run at 2026-12-22 19:43 UTC · target: https://meridian-hr-assistant-mj9l.onrender.com · model: meta-llama/llama-3.3-70b-instruct · 30 questions (0 errors) · top_k=default

| Metric | Result |
|---|---|
| Overall pass rate (all checks on a question) | 97% |
| Groundedness | 96% of 23 answers |
| Fact coverage (gold facts present) | 100% |
| Citation recall (mean) | 100% |
| Citation precision (mean, document level) | 93% |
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
| Warm | 30 | 1959 ms | 3736 ms |
| Warm, server-side only | 30 | 1801 ms | 3256 ms |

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

- **M04** (multi_document): not grounded: unverified citations ['HR-SEC-001 §3.1-3.2']
  - answer: To work from another state, you need current security training [HR-SEC-001 §3.4]. The security awareness training must be completed within 30 calendar days of your start date and renewed every 12 months . * The training is a requirement for temporary work from a different location [HR-REMOTE-001 §4.2]. * The company limits stays in non-registered states to 14 consecutive days and 30 days per calendar year [HR-TAX-001 §4.2]. * Requests for non-registered states require review by Finance and at least 20 business days' notice [HR-TAX-001 §4.3].
  - cited: ['HR-SEC-001 §3.1-3.4', 'HR-REMOTE-001 §4.2', 'HR-TAX-001 §4.1-4.2', 'HR-TAX-001 §4.3-4.5']
