# Contributing to FlashRouter

Thanks for taking a look. FlashRouter is a local-first LLM router: a small
FastAPI gateway in `src/flashrouter`, a React dashboard in `ui/`, and SQLite
storage. Issues, fixes, provider presets and docs improvements are all welcome.

## Where to talk

- **Questions, setups, ideas** — [GitHub Discussions](https://github.com/RadinRavankhah/FlashRouter/discussions)
- **Bugs / feature requests** — open an issue using the templates
- **Security problems** — please follow [SECURITY.md](SECURITY.md), not a public issue

## Scope

FlashRouter deliberately stays small: OpenAI Chat Completions + Anthropic
Messages pass-through, combos with ordered fallback, multi-account rotation,
prompt-cache hints, cost estimates and a full searchable request log. It does
not translate between API styles, support Gemini-native protocols, or use
subscription OAuth. See [Limitations](README.md#limitations) and
[docs/ROADMAP.md](docs/ROADMAP.md) before proposing a large feature.

## Development setup

Requires **Python 3.11+**; Node 18+ only if you touch the dashboard.

```bash
# Backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # Windows
# source .venv/bin/activate && pip install -e ".[dev]"   # macOS / Linux

# Tests + lint
pytest -q
ruff check .

# Dashboard (built output in ui/dist is committed on purpose)
cd ui && npm ci && npm run build
```

The repo launchers (`flashrouter.cmd run` / `./flashrouter run`) bootstrap
`.venv` automatically if it is missing.

## Where things live

- `src/flashrouter/` — app, CLI, config, storage, routing, engine, services
- `ui/src/` — React dashboard; `ui/public/` — favicons; build output `ui/dist/`
- `tests/unit`, `tests/integration` — pytest suite with a mock upstream
- `docs/ROADMAP.md` — live status + session changelog; `CHANGELOG.md` — releases
- `docs/screenshots/`, `docs/brand/` — README images and brand assets
- `scripts/demo_upstream.py` + `scripts/demo_seed.py` — throwaway mock provider
  and seeder used to capture the README screenshots (data dir `.demo-data/` is
  gitignored)

## Making a change

1. Branch from `main`.
2. Add or update tests for behaviour changes.
3. Run `pytest -q`, `ruff check .`, and `cd ui && npm run build` if you touched
   the dashboard (commit the rebuilt `ui/dist`).
4. Commit with a lowercase, imperative, scoped title matching the history:
   `feat(models): add refresh prices action`, `fix(storage): …`, `docs: …`,
   `ci: …`, `chore(release): 0.6.0`.
5. Keep docs honest: `README.md` is the feature spec, `docs/ROADMAP.md` gets a
   changelog line for the session, user-visible changes go under `CHANGELOG.md`.
6. Open a PR and fill in the template. CI must be green (pytest on ubuntu +
   windows × Python 3.11/3.12, ruff, dashboard build).

## House rules

- Never commit secrets, `config.toml`, or `.demo-data/`.
- Don't claim what isn't measured: costs are estimates, and README wording is
  checked against actual behaviour.
- One topic per PR; keep diffs readable.
- Be decent in reviews and discussions.

Contributions are accepted under the MIT license in [LICENSE](LICENSE).
