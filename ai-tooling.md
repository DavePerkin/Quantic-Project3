# AI tooling used

## Tools

| Tool | Used for | Where it appears |
|---|---|---|
| Claude (Anthropic, chat interface) | Planning the project, designing the architecture, writing and reviewing code, writing tests, drafting the synthetic policy documents, building the evaluation set, and drafting documentation | Most of the repository |
| OpenRouter with `meta-llama/llama-3.3-70b-instruct` | The model inside the deployed assistant (routing, tool calling, explanations) | `agent/`, `rag/llm.py` |
| `BAAI/bge-small-en-v1.5` via fastembed | Embeddings for retrieval | `rag/embeddings.py` |
| GitHub Actions, Render | CI/CD and hosting (automation, not AI) | `.github/workflows/ci.yml`, `render.yaml` |

## How AI assistance was used

- **Design:** discussed the architecture and the split of responsibilities between the model and the tools.
- **Code:** AI-generated drafts of the modules were reviewed, run and tested before being committed. Problems found while running them (for example router over-clarification, wrong citations, a case-sensitivity bug that broke CI on Linux, and a leaked key caught by GitHub push protection) were diagnosed and fixed in follow-up changes.
- **Data:** the policy documents and mock employee data are synthetic and were drafted with AI, then checked for consistency with each other.
- **Evaluation:** the question set and gold answers were drafted with AI. Results from real runs were used to find and fix defects; some gold patterns were corrected where they were wrong or too strict, and those changes are described in `design-and-evaluation.md`.
- **Documentation:** drafted with AI from the actual code and results, then reviewed.

## What worked well

- **Fast scaffolding.** The AI assistant produced a working first version of each layer (chunking, retrieval, MCP server, orchestrator, FastAPI app, UI, CI workflow) quickly, which left most of the time for testing and evaluation.
- **Tests alongside code.** Each module was written with unit tests that run without an API key (a scripted fake model stands in for the LLM). The suite grew to 118 tests and caught regressions every time the prompts or guardrails changed.
- **Synthetic data at scale.** The policy documents and mock employee data were drafted with AI and made to cross-refer to each other, which is what made the multi-document and multi-tool questions realistic.
- **Evaluation-driven improvement.** The AI helped build the 30-question evaluation set and runner. The first run scored 73%. Reading the actual failures and fixing the causes, one at a time with a regression test each, raised the deployed system to 97%.
- **Diagnosis from evidence.** When something broke (CI failing in 29 seconds, a 401 from the LLM provider, garbled characters in PowerShell), pasting the real error output into the assistant led to the root cause quickly.

## What did not work well, and how each issue was fixed

AI-generated code and AI-powered behavior both needed checking. These are the problems that actually occurred, how they showed up and what fixed them.

| # | Problem | How it showed up | Fix |
|---|---|---|---|
| 1 | **The assistant asked unnecessary questions.** The routing model asked for dates or an employee ID on general policy questions ("how many days can I carry over?", "what notice do I need for Ireland?"), and for "medical benefits" it asked "which benefit?" | Wrong clarifications in the terminal, the UI and the first evaluation run (S01, M01 to M03) | The router now lists exactly what is missing, regular-expression checks confirm it is really missing, and rules questions never trigger a request for dates or an ID |
| 2 | **The model claimed actions it had not taken**, such as "I've prepared a ticket" or "I've drafted an email" | Seen in manual testing with no tool call in the trace | Code removes such claims when no tool ran. Tickets are previews until the user clicks Confirm, and the orchestrator forces `confirmed=false` on model calls |
| 3 | **Wrong, duplicate or invented citations** | Citations to sections that were not retrieved, combined citations like `[A §1; B §2]`, snippets that did not support the claim | Every citation is checked against the passages actually retrieved or loaded, combined citations are split, and each snippet is matched to the line that supports the claim |
| 4 | **The model ignored tool results or skipped tools.** It said "unable to verify your eligibility" with the benefits record in front of it, told a part-time employee they could enroll, and answered the Colorado request without running the compliance check | Evaluation failures T05, T06 and T07 | Moved decisions into code: the orchestrator pre-fetches the records and runs the checks, and the verdict text is rendered from tool output. The model explains, but it no longer decides |
| 5 | **The model guessed the wrong year** for "February 1" | Wrong dates in compliance checks | The prompt now includes today's date and states the next occurrence of a date that has no year |
| 6 | **The model copied example text into a tool argument.** The destination became the text of the tool's own schema description | Garbled output found by the deployed evaluation | The tool now rejects any destination that is not a single place |
| 7 | **Router unreliability on safety-critical wording.** A report of a threat was treated as a normal question once | Evaluation failure E03 | A code check for first-person threat and harassment wording always marks the message as sensitive, whatever the router says |
| 8 | **Generated code used an API that does not exist in the installed library.** The MCP server used `FastMCP`, but the installed SDK version provides `MCPServer` | Import error on first run | Checked the installed package and corrected the import and transport calls |
| 9 | **Windows versus Linux.** The folder was tracked in git as `Scripts/` but the workflow called `scripts/`. Windows ignores case, the Linux CI runner does not | CI failed in 29 seconds with exit code 2 | Found it with `git ls-files`, renamed the folder in git in two steps, and CI went green |
| 10 | **A real API key was committed in `.env.example`** | GitHub push protection blocked the push | Replaced it with placeholders, amended the commit before anything was pushed, verified with `git grep`, and rotated the key. Another key that had been pasted into a chat was also revoked. Keys now live only in a git-ignored `.env` and in Render's settings |
| 11 | **Free LLM models were unreliable** (404 and 429 errors) | Failures during early tests | Switched to a low-cost paid model with a small credit and a spending cap |
| 12 | **Memory limit.** The first design would not comfortably fit in the 512 MB free tier | Estimated memory use during design | The web process no longer imports the vector database or loads the embedding model. Only the MCP child process does, and it is warmed at startup. Measured use is about 355 MB |
| 13 | **Characters garbled in PowerShell.** `§` appeared as `Â§` | Seen in `Invoke-RestMethod` output | The API now sends `Content-Type: application/json; charset=utf-8` |
| 14 | **The first draft of the corpus was close to the minimum length** (about 30 to 35 pages against a 30-page minimum) | Measured the word count before finishing | Added three more policy documents (performance, safety, offboarding) and re-ran the evaluation to confirm there was no loss in quality |
| 15 | **AI-drafted gold answers were sometimes wrong or too strict** | Several failures turned out to be wrong gold data, not wrong behavior | Read the real answers before deciding. Corrected the gold data where it was wrong and listed every change in `design-and-evaluation.md`, instead of quietly relaxing the checks |
| 16 | **Run-to-run variation.** The same question could pass in one run and fail in the next | Pass rate moved by a few points between identical runs | Did not tune to a single lucky run. Reported results from several runs and listed the remaining weak question (M01) as a known limitation |

### Lessons

- Treat model output as untrusted input: verify citations, claims of actions and tool arguments in code.
- Put decisions that must be right (eligibility, numbers, dates, confirmations) in code, and use the model for understanding and explanation.
- Run the generated code and read the failures. Most problems were found by running the code and the evaluation, not by reading it.
- Keep secrets out of the repository from the start and assume anything pasted into a chat is exposed.

## Fully manual checks

- A free LLM model simply was not available.  I searched for free models and added them to the code, but in every case, the model had been removed (even though it was still liste3d as avaialbe) or it was throttled to the point it was unavaialbe.  The fix was to use an inexpensive model from Meta. 
- There were no issues setting up RAG, MCP, or the agents.  
- Issues were noted when running the tests for accuracy and accountability to business rules.  The project was tested over 30 times with differnet breaks for adjustments and retesting.  MOst notabably, the issues were often:
    - initial tests showed frequest failures to follow the rules.  With 30+ questions devised, the intial runs were less then 50% on target 
    - updates to the rules fixed some responses but then failed on responses that previously passed. 
    - A review of the questions revealed some contradicitons qhich may have been partily responsible.  These were fixed to be less ambigious. 
    - Fixes to the rules had to be reviewed manually to ensure that the new set of rules would not undo anything that had previously passed. Unless the repsonse uncovered a real issue, in which case it remained. 

## Prompts and data safety

- No real employee data, credentials or company documents were used. All data is synthetic.
- API keys live only in a git-ignored `.env` file and in Render's environment settings. A key that was committed by mistake was caught by GitHub push protection, removed from history before it was pushed. The key was removed and reset.  
