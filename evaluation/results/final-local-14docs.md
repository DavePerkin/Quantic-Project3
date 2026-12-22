# Evaluation results: final-local-14docs

Run at 2026-12-22 19:39 UTC · target: local in-process app · model: meta-llama/llama-3.3-70b-instruct · 30 questions (0 errors) · top_k=5

| Metric | Result |
|---|---|
| Overall pass rate (all checks on a question) | 97% |
| Groundedness | 96% of 23 answers |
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
| Warm | 30 | 2106 ms | 3425 ms |
| Warm, server-side only | 30 | 2098 ms | 3417 ms |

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

- **M03** (multi_document): not grounded: unverified citations ['HR-BEN-001 §3']
  - answer: You can first use PTO after 30 days of employment, which would be December 16, up to your accrued balance [HR-ONB-001 §10.1]. Your insurance starts on January 1, the first of the month after 30 days of employment [HR-ONB-001 §10.2]. You must finish security training within 30 calendar days of your start date [HR-SEC-001 §3.1]. Key points: * PTO accrues from the first month but may be used only after 30 days of employment [HR-ONB-001 §6.4] * Benefits start on the first of the month after 30 days of employment * Access to Confidential and Restricted systems may be limited until security training is complete [HR-SEC-001 §3.1]
  - cited: ['HR-ONB-001 §10.1-10.4', 'HR-SEC-001 §3.1-3.4', 'HR-ONB-001 §6.1-6.4']
