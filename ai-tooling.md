# AI tooling used

> **Template for you to complete.** This file should be your own record of how you used AI tools. Edit the entries below so they match what you actually did, and remove this note.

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

## What I checked myself

*(Write this in your own words. For example: which parts you ran and read, what you changed, how you verified the results, and what you would not trust without checking.)*

## Prompts and data safety

- No real employee data, credentials or company documents were used. All data is synthetic.
- API keys live only in a git-ignored `.env` file and in Render's environment settings. A key that was committed by mistake was caught by GitHub push protection, removed from history before it was pushed, and rotated.
