# Meridian Works HR Assistant

An agentic HR assistant for a fictional company, **Meridian Works**. Employees ask questions in a chat UI. The assistant answers from the company's policy documents with citations, calls tools exposed over the **Model Context Protocol (MCP)** to look up the employee's own records and check requests against the rules, and can prepare mock HR tickets and email drafts, but only after the employee confirms. It runs as a FastAPI web app, is deployed on Render's free tier, and is tested and deployed by GitHub Actions.

All people, policies and data are synthetic. Nothing here is real HR advice and no real system is touched.

- **Live app:** https://meridian-hr-assistant-mj9l.onrender.com (free tier: the first request after idle takes 1 to 1.5 minutes, see [Cold starts](#cold-starts-on-the-free-tier))
- **Health check:** https://meridian-hr-assistant-mj9l.onrender.com/health (graphical in a browser, JSON for tools; add `?format=json` to force JSON) and https://meridian-hr-assistant-mj9l.onrender.com/status (service status overview and MCP tool list)
- **Design, tool schemas, guardrails and evaluation:** [design-and-evaluation.md](design-and-evaluation.md)
- **Deployment details:** [deployed.md](deployed.md) · **AI tooling used:** [ai-tooling.md](ai-tooling.md)

## What it does

| Capability | How |
|---|---|
| Answers HR questions with citations | RAG over 14 policy documents (Markdown, HTML and PDF). Citations look like `[HR-PTO-001 §4.2]` and each one is checked against the passages actually retrieved |
| Looks up employee facts | MCP tools: profile, PTO balance, benefits status |
| Checks requests against the rules | MCP tools: `check_pto_balance` (notice, balance, holidays, carryover) and `check_policy_compliance` (temporary remote work: tenure, standing, training, 30-day limit, destination rules) |
| Takes mock actions safely | MCP tools: `create_mock_hr_ticket` (preview first, creates only after the user confirms), `draft_hr_email` (draft only, nothing is sent) |
| Asks when it must | Clarifying questions for missing dates or destination, a missing employee ID, or an ambiguous request |
| Escalates | Sensitive issues (harassment, threats, safety) get a fixed, carefully worded reply that points to the right people and offers a confidential ticket |
| Refuses | Out-of-scope questions, other employees' records, and prompt-injection attempts |

## Architecture

```mermaid
flowchart LR
    U[Browser chat UI] -->|POST /chat| API[FastAPI app]
    API --> ORCH[Agent orchestrator]
    ORCH -->|route, guardrails| LLM[(LLM via OpenRouter<br/>llama-3.3-70b-instruct)]
    ORCH -->|MCP client, stdio| MCP[MCP server<br/>8 tools]
    MCP --> RAG[(Chroma vector index<br/>14 policy docs, 214 chunks)]
    MCP --> DATA[(mock_data JSON<br/>employees, PTO, benefits, tickets)]
    API -->|GET /health| MCP
```

The MCP server runs as a child process of the web app (stdio transport) and is also runnable as a standalone HTTP service. The agent follows a **"the LLM orchestrates, the tools decide"** pattern: the model chooses tools and writes the explanation, but eligibility verdicts, balances and dates come from tool output and are rendered in code, so the model cannot contradict them. Details are in [design-and-evaluation.md](design-and-evaluation.md).

## Repository layout

```
app/            FastAPI app (main.py) and the static chat UI (static/)
agent/          Orchestrator, MCP client, prompts, citation checking
mcp_server/     MCP server (server.py), tool logic (tools.py, compliance.py), mock data access
rag/            Chunking, embeddings, Chroma index, retrieval, answer helpers
corpus/         14 synthetic policy documents (md, html, pdf)
mock_data/      Synthetic employees (E001-E016), PTO, benefits, tickets, offices, holidays
evaluation/     30-question evaluation set, runner, scoring, ablations, results/
tests/          118 automated tests (no API key needed)
scripts/        build_index.py, run_agent.py, ask.py, call_tool.py, check_llm.py, wait_for_health.py
.github/workflows/ci.yml   Tests, MCP discovery check, deploy
render.yaml     Render blueprint
```

The MCP code lives in `mcp_server/` (not `mcp/`) so it cannot shadow the installed `mcp` package.

## Quick start (Windows PowerShell)

Requires Python 3.12 or 3.13.

```powershell
git clone https://github.com/DavePerkin/Quantic-Project3.git
cd Quantic-Project3
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env        # then edit .env and add your LLM_API_KEY
python scripts\build_index.py      # chunks the corpus and builds the vector index (downloads the embedding model once)
python -m pytest -q                # 118 tests, no API key needed
uvicorn app.main:app --port 8000   # open http://127.0.0.1:8000
```

On macOS or Linux, activate the environment with `source .venv/bin/activate` and use `cp` instead of `Copy-Item`; everything else is the same.

In the UI, choose an employee in the drop-down (for example **E002 Marcus Lee**) and try the example prompts. Without an employee selected, the assistant answers general policy questions and asks for an ID when a question needs personal records.

## Environment variables

Set these in `.env` locally and in the Render dashboard when deployed. **Never commit keys.** `.env` is git-ignored and `.env.example` holds placeholders only.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `LLM_API_KEY` | yes | none | OpenRouter (or any OpenAI-compatible) API key |
| `LLM_BASE_URL` | yes | none | `https://openrouter.ai/api/v1` |
| `LLM_MODEL` | yes | none | `meta-llama/llama-3.3-70b-instruct` |
| `LLM_TEMPERATURE` | no | `0` | Sampling temperature |
| `LLM_SEED` | no | `42` | Seed passed to the model where supported |
| `TOP_K` | no | `5` | Chunks returned per policy search |
| `MIN_SCORE` | no | `0.55` | Minimum similarity for a passage to count as evidence |
| `MAX_CHUNK_WORDS`, `MIN_CHUNK_WORDS`, `OVERLAP_WORDS` | no | `350`, `60`, `40` | Chunking (rebuild the index after changing) |
| `EMBED_MODEL` | no | `BAAI/bge-small-en-v1.5` | fastembed model (ONNX, CPU) |
| `EMBED_THREADS` | no | `1` | Embedding threads (keep low on the free tier) |
| `FASTEMBED_CACHE_PATH` | no | library default | Where the embedding model is stored (`./.cache/fastembed` on Render) |
| `CHROMA_DIR`, `CORPUS_DIR`, `MOCK_DATA_DIR` | no | repo folders | Data locations |
| `MOCK_TODAY` | no | mock data `as_of` (2026-12-21) | Fixed "today" for the demo so date maths is reproducible |
| `RATE_LIMIT_PER_MIN` | no | `30` | Per-IP request limit on `/chat` |
| `MCP_TRANSPORT` | no | `stdio` | `stdio` or `streamable-http` for the standalone server |
| `MCP_HOST`, `MCP_PORT` | no | `127.0.0.1`, `8001` | Standalone MCP server address |
| `MCP_SERVER_URL` | no | none | If set, the web app connects to a remote MCP server instead of starting one |
| `MCP_CALL_TIMEOUT` | no | `30` | Seconds before an MCP tool call times out |
| `PYTHON_VERSION` | Render | `3.12.8` | Python version on Render |
| `MALLOC_ARENA_MAX` | Render | `2` | Lower memory use on the 512 MB free tier |

## Running pieces on their own

```powershell
python scripts\check_llm.py                          # confirms the key, URL and model work
python scripts\ask.py "How many PTO days can I carry over?"   # RAG only, no tools
python scripts\call_tool.py --list                   # list the MCP tools
python scripts\call_tool.py check_pto_balance employee_id=E002 start_date=2026-12-28 end_date=2026-12-30
python scripts\run_agent.py --employee E002          # chat with the full agent in the terminal
python -m mcp_server.server                          # MCP server over stdio
$env:MCP_TRANSPORT="streamable-http"; $env:MCP_PORT="8001"; python -m mcp_server.server   # MCP server over HTTP
```

## API

| Endpoint | Purpose |
|---|---|
| `GET /` | Chat UI |
| `GET /status` | Graphical overview: is each part up (web app, MCP server, policy index, LLM), plus the names of the MCP tools discovered at runtime; refreshed every 10 seconds |
| `POST /chat` | `{"message", "employee_id"?, "history"?}` returns `answer`, `citations` (document, section, snippet), `tool_trace`, `pending_actions`, `artifacts`, `escalation`, `clarification`, `latency_ms` |
| `POST /confirm` | `{"action_id", "employee_id"}` confirms a prepared mock ticket |
| `POST /cancel` | Cancels a prepared action |
| `GET /health` | Status, version, commit, uptime, MCP connectivity (tool count, ping time), index size, LLM configuration. Returns JSON (503 if MCP or the index is down). A browser that asks for HTML gets the graphical status page instead; `?format=json` always returns JSON |
| `GET /tools` | MCP tool names and descriptions discovered at runtime. JSON for programs; a browser gets a readable table; `?format=json` always returns JSON |
| `GET /employees` | Employee list for the UI drop-down |

```powershell
$base = "https://meridian-hr-assistant-mj9l.onrender.com"
Invoke-RestMethod "$base/health"
$body = @{ message = "Can I take PTO from December 28 to December 30?"; employee_id = "E002" } | ConvertTo-Json
Invoke-RestMethod "$base/chat" -Method Post -ContentType "application/json" -Body $body
```

Equivalent with curl:

```bash
curl -s https://meridian-hr-assistant-mj9l.onrender.com/health
curl -s -X POST https://meridian-hr-assistant-mj9l.onrender.com/chat -H "Content-Type: application/json" \
  -d '{"message":"Can I take PTO from December 28 to December 30?","employee_id":"E002"}'
```

## MCP tools

| Tool | Kind | What it does |
|---|---|---|
| `search_policy_documents` | read, RAG | Semantic search over the policy documents. Returns excerpts with document, section and score |
| `get_policy_section` | read, RAG | Full text of one section |
| `lookup_employee_profile` | read, mock data | Title, manager, type, tenure, state, standing, security training date |
| `check_pto_balance` | read, mock data | Balance, pending requests, working days in a range, notice given, whether the balance covers it |
| `lookup_benefits_status` | read, mock data | Eligibility, start date, enrollment deadline, elected plans |
| `check_policy_compliance` | read, rules engine | Checks a temporary remote work request and returns pass/fail per rule with policy references |
| `create_mock_hr_ticket` | mock action | Returns a preview. Creates a ticket only with `confirmed=true`, set after the user clicks Confirm |
| `draft_hr_email` | mock action | Produces a draft for the user to review. Nothing is sent |

Full input schemas are in [design-and-evaluation.md](design-and-evaluation.md#mcp-tools).

## Cold starts on the free tier

Render's free web service spins down after about 15 minutes without traffic. The next request has to start the service, start the MCP server and load the embedding model. Measured cold first requests were **60 s and 92 s**; warm requests take about 2 s (p50) and 3.4 s (p95). The chat page shows a notice while the service wakes up. Before a demo, open `/health` and wait until it returns `status: ok`, then send one chat message to warm everything.

## CI/CD

`.github/workflows/ci.yml` runs on every push and pull request:

1. **test**: installs dependencies, builds the index, starts the app and waits for `/health` (the start check), confirms that at least 5 tools are discovered over MCP, runs the MCP discovery and tool-call tests, then the full test suite.
2. **deploy** (only on pushes to `main`, and only if `test` passed): calls the Render deploy hook, then polls the live `/health` until it reports the exact commit that was pushed.

Repository secrets: `RENDER_DEPLOY_HOOK_URL` (secret) and `RENDER_APP_URL`. If they are not set, the deploy job skips with a message instead of failing.

## Evaluation

30 questions with gold answers, scored automatically for groundedness, citation accuracy, tool selection, workflow completion, escalation and clarification accuracy, action safety and latency (cold vs warm), plus ablations for retrieval depth and chunk size.

```powershell
python evaluation\run_eval.py --local --label local                       # in-process, real LLM
python evaluation\run_eval.py --url https://meridian-hr-assistant-mj9l.onrender.com --label deployed --cold-probe
python evaluation\ablation_retrieval.py                                   # no LLM needed
python evaluation\run_ablation.py                                         # TOP_K 3 vs 6, end to end
```

Results and methodology: [evaluation/README.md](evaluation/README.md), [evaluation/results/](evaluation/results/) and [design-and-evaluation.md](design-and-evaluation.md).

## Safety and limits

- Mock actions only. Tickets are created only after an explicit confirmation, and emails are drafts that are never sent.
- An employee can only reach their own records. A request that names another employee's record is refused before any model or tool call.
- Policy statements are cited, and citations that were not actually retrieved are removed and flagged.
- The model is told never to claim an action it did not take, and code removes such claims.
- Free-tier limits: rate limit of 30 requests per minute per IP, at most 4 concurrent turns, inputs capped at 2000 characters.
