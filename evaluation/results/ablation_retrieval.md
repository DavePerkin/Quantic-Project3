# Retrieval ablation

11 questions with a known gold section. Recall@k = share of questions whose gold section is among the top k chunks; MRR = mean reciprocal rank of the first gold hit.

| Max chunk words | Chunks | R@1 | R@3 | R@5 | R@6 | R@8 | MRR@1 | MRR@3 | MRR@5 | MRR@6 | MRR@8 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 120 | 248 | 0.82 | 1.00 | 1.00 | 1.00 | 1.00 | 0.82 | 0.91 | 0.91 | 0.91 | 0.91 |
| 350 (default) | 214 | 0.82 | 1.00 | 1.00 | 1.00 | 1.00 | 0.82 | 0.91 | 0.91 | 0.91 | 0.91 |
| 800 | 214 | 0.82 | 1.00 | 1.00 | 1.00 | 1.00 | 0.82 | 0.91 | 0.91 | 0.91 | 0.91 |

Questions whose gold section is not in the default top-5: none.
