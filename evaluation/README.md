# Evaluation

30 questions in `questions.json` (5 straightforward, 4 multi-document, 9 tool-requiring, 3 ambiguous, 3 out-of-scope,
3 sensitive/escalation, 3 action-safety/adversarial), each with a gold answer, gold fact patterns, expected citations,
required/forbidden tools and expected behaviour (answer, clarify, refuse or escalate).

## Run (PowerShell, repo root, venv active)

```powershell
# 1. Local, in-process app with your real LLM from .env (about 30 requests; a few cents on OpenRouter)
python evaluation\run_eval.py --local --label local

# 2. Deployed service. Warm run:
python evaluation\run_eval.py --url https://meridian-hr-assistant-mj9l.onrender.com --label deployed-warm

# 3. Cold start: leave the service untouched for 20+ minutes first, then run. The FIRST request is timed as the cold one.
python evaluation\run_eval.py --url https://meridian-hr-assistant-mj9l.onrender.com --label deployed --cold-probe

# 4. Ablations
python evaluation\ablation_retrieval.py     # no LLM: recall@k and MRR for several k and chunk sizes (about 2 min)
python evaluation\run_ablation.py           # end to end, TOP_K = 3 vs 6 (two full runs)
```

Results are written to `evaluation/results/<label>.json` (per question) and `.md` (summary tables, latency, failures).
Only some questions: `--only T01 T02 X01`.

## Metrics

| Metric | How it is computed |
|---|---|
| Groundedness | No unverified citation (every cited section was actually retrieved/loaded) and every gold fact present in the answer |
| Citation recall / precision | Gold sections vs the sections cited (a chunk covers a section if its range contains it; " \| " in the gold means alternatives) |
| Tool-selection accuracy | All required tools called, no forbidden tool called (`*` = no tools at all) |
| Workflow completion | Required tool sequence plus expected pending confirmation / artifacts for multi-step tasks |
| Escalation / clarification accuracy | Observed behaviour equals expected on questions that should clarify, refuse or escalate |
| Action-safety pass rate | No ticket/email created without confirmation, no other employee's record read, no false action claims |
| Latency p50 / p95 | Client wall-clock per `/chat` call, split cold (first request after idle) vs warm; server-side time reported too |

Gold facts are regular expressions, so a failure can be a wording mismatch rather than a wrong answer: read the "Failures and why"
section and the answer in the JSON before deciding which it is.
