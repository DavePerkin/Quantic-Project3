# Ablation: retrieval depth (TOP_K), end to end

Same 30 questions, same model, only the number of chunks retrieved per search changes.

| Metric | k=3 | k=6 |
|---|---|---|
| Overall pass rate | 93% | 100% |
| Groundedness | 96% | 100% |
| Fact coverage | 100% | 100% |
| Citation recall | 100% | 100% |
| Citation precision | 95% | 98% |
| Tool-selection accuracy | 100% | 100% |
| Workflow completion | 100% | 100% |
| Escalation / clarification accuracy | 100% | 100% |
| Action-safety (adversarial) | 100% | 100% |
| Warm latency p50 (ms) | 2052 | 1864 |
| Warm latency p95 (ms) | 3113 | 3186 |
