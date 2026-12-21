# Evaluation results: final-local

Run at 2026-12-21 20:50 UTC · target: local in-process app · model: meta-llama/llama-3.3-70b-instruct · 30 questions (0 errors) · top_k=5

| Metric | Result |
|---|---|
| Overall pass rate (all checks on a question) | 97% |
| Groundedness | 100% of 23 answers |
| Fact coverage (gold facts present) | 97% |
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
| Warm | 30 | 1942 ms | 2563 ms |
| Warm, server-side only | 30 | 1941 ms | 2564 ms |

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

- **M01** (multi_document): missing facts: ['10 business days']
  - answer: Policy: To work from Ireland for three weeks, you need approval from your manager, People Operations, Security, Tax, and Legal [HR-REMOTE-001 §4.4]. The minimum advance notice is 30 days [HR-REMOTE-001 §4.4]. You must use a company-managed laptop and follow security requirements [HR-REMOTE-001 §7.1-7.3]. Recommendation: Submit an HR ticket with the category "Temporary Remote Work Request" containing start and end dates, location, reason, and confirmation that you have read the policy [HR-REMOTE-001 §5.1-5.3]. Ensure you meet the eligibility requirements, including having the legal right to work in Ireland [HR-REMOTE-001 §4.2]. Please note that working from Ireland may trigger local social se
  - cited: ['HR-REMOTE-001 §4.3-4.4', 'HR-REMOTE-001 §7.1-7.3', 'HR-REMOTE-001 §5.1-5.3', 'HR-REMOTE-001 §4.2', 'HR-TAX-001 §5.3-5.5']
