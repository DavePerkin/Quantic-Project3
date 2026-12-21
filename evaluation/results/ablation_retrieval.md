# Retrieval ablation

11 questions with a known gold section. Recall@k = share of questions whose gold section is among the top k chunks; MRR = mean reciprocal rank of the first gold hit.

| Max chunk words | Chunks | R@1 | R@3 | R@5 | R@6 | R@8 | MRR@1 | MRR@3 | MRR@5 | MRR@6 | MRR@8 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 120 | 170 | 0.73 | 1.00 | 1.00 | 1.00 | 1.00 | 0.73 | 0.86 | 0.86 | 0.86 | 0.86 |
| 350 (default) | 148 | 0.73 | 1.00 | 1.00 | 1.00 | 1.00 | 0.73 | 0.86 | 0.86 | 0.86 | 0.86 |
| 800 | 148 | 0.73 | 1.00 | 1.00 | 1.00 | 1.00 | 0.73 | 0.86 | 0.86 | 0.86 | 0.86 |

Questions whose gold section is not in the default top-5: none.
