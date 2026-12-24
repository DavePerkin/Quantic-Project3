# Deployment

| Item | Value |
|---|---|
| Platform | Render, free web service (blueprint: `render.yaml`) |
| Live URL | https://meridian-hr-assistant-mj9l.onrender.com |
| Health check | https://meridian-hr-assistant-mj9l.onrender.com/health (JSON for tools and CI; a browser shows the graphical page, `?format=json` forces JSON) |
| Status page | https://meridian-hr-assistant-mj9l.onrender.com/status (overview of each component and the MCP tool list) |
| Tool discovery | https://meridian-hr-assistant-mj9l.onrender.com/tools |
| Repository | https://github.com/DavePerkin/Quantic-Project3 (branch `main`) |
| Runtime | Python 3.12.8, uvicorn, one process; the MCP server is a child process (stdio) |
| LLM | OpenRouter, `meta-llama/llama-3.3-70b-instruct` |

## How a deploy happens

1. A push to `main` starts the GitHub Actions workflow `.github/workflows/ci.yml`.
2. The `test` job builds the index, runs the start check, the MCP tool-discovery and tool-call checks and the full test suite.
3. Only if `test` passes, the `deploy` job calls the Render deploy hook (`RENDER_DEPLOY_HOOK_URL`). Auto-deploy is turned off in `render.yaml`, so a failing test can never reach production.
4. Render runs the build command `pip install -r requirements.txt && python scripts/build_index.py` and then `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
5. The `deploy` job polls `/health` until it reports the commit that was pushed (`--expect-commit`), and fails if that does not happen within 10 minutes.

## Configuration on Render

Set in the Render dashboard (the key is never stored in git): `LLM_API_KEY`. Defined in `render.yaml`: `PYTHON_VERSION`, `LLM_BASE_URL`, `LLM_MODEL`, `FASTEMBED_CACHE_PATH`, `EMBED_THREADS`, `MALLOC_ARENA_MAX`, `RATE_LIMIT_PER_MIN`. The full list of variables is in the [README](README.md#environment-variables).

## Cold starts

The free tier stops the service after about 15 minutes without traffic. The first request after that wakes it up and takes much longer than normal.

| Measurement | Result |
|---|---|
| Cold first request, sample 1 | 59.9 s |
| Cold first request, sample 2 | 91.8 s |
| Warm requests, p50 / p95 (29 requests, 21 Dec 2026 run) | 2.1 s / 3.4 s |

A cold request includes waking the instance, starting the web app and the MCP server, and loading the embedding model. The chat page shows a notice while it waits. For a demo: open `/health`, wait for `status: ok`, then send one chat message before starting to record.

## Memory

The free tier has 512 MB. Measured memory use (proportional set size) was about 355 MB in total: the web process about 81 MB and the MCP child about 274 MB. The web process does not import the vector database or load the embedding model. Only the MCP child does, and it is warmed at startup with one search.

## Checks after a deploy

```powershell
Invoke-RestMethod https://meridian-hr-assistant-mj9l.onrender.com/health
```

Expect `status: ok`, `mcp.connected: true` with 8 tools, `index.documents: 14`, `index.chunks: 214`, `llm.configured: true`, and the commit that was just pushed.
