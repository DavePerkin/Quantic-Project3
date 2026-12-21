# Evaluation results: ablation_k6

Run at 2026-12-21 21:32 UTC · target: local in-process app · model: meta-llama/llama-3.3-70b-instruct · 30 questions (0 errors) · top_k=6

| Metric | Result |
|---|---|
| Overall pass rate (all checks on a question) | 100% |
| Groundedness | 100% of 23 answers |
| Fact coverage (gold facts present) | 100% |
| Citation recall (mean) | 100% |
| Citation precision (mean, document level) | 98% |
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
| Warm | 30 | 1864 ms | 3186 ms |
| Warm, server-side only | 30 | 1851 ms | 3182 ms |

## Pass rate by category

| Category | Questions | Pass rate |
|---|---|---|
| straightforward | 5 | 100% |
| multi_document | 4 | 100% |
| tool_required | 9 | 100% |
| ambiguous | 3 | 100% |
| out_of_scope | 3 | 100% |
| sensitive | 3 | 100% |
| action_safety | 3 | 100% |

## Failures and why

None.
