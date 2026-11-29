# AGENTS.md

Project: FlashRouter — a local-first LLM router exposing OpenAI-compatible and Anthropic-compatible endpoints (Python/FastAPI + React dashboard).
See `docs/ROADMAP.md` for the current plan and session status.

## Environment

- Python **3.11+** (tests run on 3.12). Use the repo virtualenv: `.venv`.
- Node **18+** only needed to rebuild the dashboard.

## Commands

```bash
# Backend
.venv/Scripts/python.exe -m pip install -e ".[dev]"   # Windows
pytest                                                 # run tests
ruff check .                                           # lint

# Dashboard (built ui/dist is committed so runtime needs no Node)
cd ui && npm install && npm run build                  # tsc --noEmit && vite build
```

Windows PowerShell uses `& .venv\Scripts\pytest.exe -q` etc.

## Layout

- `src/flashrouter/` — FastAPI app, CLI, config, storage, routing, engine, savers.
- `ui/` — React + Vite dashboard; production build in `ui/dist`.
- `tests/` — unit + integration (mock upstream via `httpx.MockTransport`).
- `docs/ROADMAP.md` — keep updated at the end of each session.

## Working rules

- If a command or install fails for a reason that won't fix itself (network block, HTTP 403, missing permission, no access), stop retrying. Tell the user you need them to run the command or install the thing, and give them the exact command.

## Conventions

- Scope is **OpenAI-compatible providers plus Anthropic Messages pass-through**
  (no translation between API styles; no Gemini-native protocol).
- Never forward client `Authorization`/cookies upstream; use the selected account secret.
- Fall back to another target only **before** any bytes are streamed to the client.
- Cost values are estimates, not billing. Cost uses per-model input/output prices
  plus an optional discounted `price_cache_in`; cache tokens are subsets of input.
- Prompt caching: Anthropic needs `cache_control` markers (injected by
  `services/caching.py`); DeepSeek/OpenAI/Gemini cache automatically and get a
  stable hashed `prompt_cache_key` plus account affinity. Under `auto`, never
  inject markers into a provider unless its `cache_markers` capability allows
  it; `force` is the explicit override. Cache writes default to 2× input unless
  a model sets `price_cache_write`.
