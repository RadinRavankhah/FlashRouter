# FlashRouter — Roadmap & Session Status

> Living document. Update the **Status** and **Changelog** sections at the end of every
> work session so the next session can continue without re-discovery.

## Goal

A Python, local-first **OpenAI- and Anthropic-compatible LLM gateway** that is a
practical clone of [9router](https://github.com/decolua/9router): point Claude Code /
Codex / Cursor / Cline / any OpenAI or Anthropic SDK at `http://127.0.0.1:20128`
(`/v1` for OpenAI, root for Anthropic), and FlashRouter routes requests across
configured providers with **auto-fallback**, **multi-account rotation**, **token
saving**, and a **management dashboard**.

First-run experience target:

```bash
git clone <repo>
cd FlashRouter
./flashrouter run          # bootstrap launcher: creates .venv, installs, runs
# or: pip install -e .  &&  flashrouter run
```

Open `http://127.0.0.1:20128` → add a provider → create a combo → use `/v1`.

## Scope decisions (locked)

- **Endpoint mirroring, no translation.** OpenAI Chat Completions
  (`/v1/chat/completions`, `/v1/responses`) and Anthropic Messages
  (`/v1/messages`, `/v1/messages/count_tokens`) are proxied to the matching
  upstream endpoint. There is no payload translation between API styles and no
  Gemini-native protocol. Presets point at both OpenAI-compatible and
  Anthropic-compatible roots.
- **Legit only.** No subscription OAuth (Claude Code/Codex/Copilot/Cursor/Kiro). Provider
  plugin interface is left extensible for later.
- **Install UX:** standard `pip install -e .` + `flashrouter run`, plus one-command
  bootstrap launchers (`flashrouter.cmd` / `flashrouter.ps1` / POSIX `flashrouter`).
- **Dashboard:** React + Vite, redesigned, built `ui/dist` committed so runtime needs no Node.
- **Default port:** `20128`. Configurable via config/env/`--port`.
- **Storage:** SQLite (WAL) under the user data dir; versioned migrations.

## Core concepts

- **Provider** — an upstream base URL + protocol (`openai-chat` or
  `anthropic-messages`) + optional headers.
- **Account** — an API key (or no-auth) attached to a provider; multiple per provider;
  has `weight`, `priority`, `enabled`, `cooldown_until`, usage counters.
- **Model** — optional catalog entry per provider (`provider_id` + `model`), used for
  discovery/listing; request `model` can also be a raw `provider/model` or a combo name.
- **Combo** — ordered list of fallback targets `(provider, model)`; the value clients send
  as `model`. Fallback order = combo target order.
- **Client key** — bearer token clients authenticate with (`Authorization: Bearer ...`).
- **Request / Attempt / Payload / Usage** — full observability.

## Request lifecycle

1. Authenticate client key.
2. Resolve `model` → ordered candidate targets:
   combo name → `provider/model` → catalog entry → `404 model_not_found`.
3. For each candidate (fallback order):
   - Choose an eligible account (enabled, not cooling): priority then weighted
     round-robin.
   - Apply the RTK token saver to `chat/completions` `role: "tool"` content when
     explicit cache-marker injection is off.
   - Apply the prompt-cache policy (markers / stable `prompt_cache_key`), then dispatch
     to `base_url` + the mirrored endpoint (`/chat/completions`, `/responses`,
     `/messages`, `/messages/count_tokens`) with the account secret.
   - **Streaming:** pass through SSE incrementally; never buffer the whole response for
     the client.
4. Failure handling (only before any bytes reach the client):
   - On 429 / 401 / 403 / 402: cool the account, then fall back to the next eligible
     account or target.
   - On 5xx / 408 / 504 / timeouts / connection errors: fall back without cooling.
   - `400`, `404` and `422` stop the chain and are returned to the client. Other
     non-retryable 4xx responses currently fall through to the next target.
   - There is no same-target retry/backoff loop and `Retry-After` is not honored;
     transient failures move on immediately.
   - After bytes streamed: abort/close only — never splice another model's output.
5. Persist request (before dispatch), attempts, payloads, usage/cost. Request-journal
   writes are best-effort: failures are logged, counted in `/admin/api/health`, and
   never replace a valid inference response. If the request row cannot be created,
   further per-request logging is skipped.

## Modules (target layout)

```
src/flashrouter/
  __init__.py            # single-source version
  __main__.py
  cli.py                 # run/doctor/backup/restore/reset-admin/requests/version/open
  config.py              # optional TOML + env: server, admin token, gateway defaults
  app.py                 # FastAPI factory, lifespan, middleware, static/SPA
  errors.py              # OpenAI/Anthropic error envelopes
  logging.py             # operation logging + request ids
  providers/presets.py   # OpenAI- and Anthropic-compatible presets
  providers/pricing.py   # upstream model-price extraction
  routing/engine.py      # resolve model -> candidates, account selection
  services/engine.py     # orchestration: proxy, fallback, logging, usage
  services/caching.py    # prompt-cache policy + cache_control injection
  services/archive.py    # request export (JSONL/CSV) + archive-then-delete
  services/usage.py      # usage normalization + cost estimate
  savers/rtk.py          # tool-output compression
  storage/database.py    # aiosqlite connect + migrate
  storage/migrations.py  # schema versions
  storage/repository.py  # CRUD, request log, stats
  api/inference.py       # /v1/chat/completions, /v1/messages(+count_tokens), /v1/models, /v1/responses
  api/admin.py           # /admin/api/*
  transport/http.py      # pooled httpx clients
  transport/headers.py   # header allowlist/filtering
  transport/urls.py      # safe URL joining
tests/                   # unit + integration (mock upstream)
ui/                      # React/Vite dashboard -> committed ui/dist
docs/ROADMAP.md          # this file
```

## Admin API (localhost-only, origin/CSRF protected, optional admin token)

- `GET /admin/api/health`
- `GET/POST /admin/api/providers`, `PUT/DELETE /admin/api/providers/{id}`,
  `GET /admin/api/providers/presets`
- `POST /admin/api/providers/{id}/test`, `POST /admin/api/providers/{id}/discover`
- `GET/POST /admin/api/providers/{id}/accounts`, `PUT/DELETE /admin/api/accounts/{id}`,
  `GET .../accounts/{id}/reveal`, `POST .../accounts/{id}/test`
- `GET/POST /admin/api/combos`, `PUT/DELETE /admin/api/combos/{id}`
  (target order is the `targets` array on update)
- `GET/POST /admin/api/models`, `PUT/DELETE /admin/api/models/{id}` (pricing),
  `POST /admin/api/models/{id}/pin` (`{"pinned": bool}`, favorite models),
  `POST /admin/api/prices/refresh` (dry-run preview; updates imported prices only
  unless `include_manual` is set)
- `GET/POST /admin/api/keys`, `PUT/DELETE /admin/api/keys/{id}`,
  `GET .../keys/{id}/reveal`
- `GET /admin/api/requests` (free-text `q`, status, model substring, endpoint,
  provider, `key_id`, `account_id`, error type, `from`/`to`, sort, pagination),
  `GET /admin/api/requests/filters`, `GET /admin/api/requests/{id}`
- `GET /admin/api/requests/export` (JSONL/CSV download, same filters),
  `POST /admin/api/requests/purge` (dry-run by default; archives before deleting),
  `POST /admin/api/requests/delete` (delete explicitly selected ids; pending skipped),
  `GET /admin/api/requests/exports/{file}`
- `GET /admin/api/stats` (overview, usage, cache reads, cost, success, timeseries)
- `GET/PUT /admin/api/settings`

## Milestones

| # | Scope | Status |
|---|---|---|
| M0 | Repo cleanup, CLI, bootstrap launchers, first-run boot | done |
| M1 | SQLite schema + migrations + repository; providers/accounts | done |
| M2 | Routing/fallback/accounts engine; logging + usage | done |
| M3 | Inference API (chat/models/responses) + RTK saver | done |
| M4 | Admin API (providers/accounts/combos/keys/requests/stats) | done |
| M5 | Dashboard redesign + committed dist | done |
| M6 | README rewrite, tests, ruff + tsc, version bump | done |
| M7 | Cache read/write token tracking, cache-aware pricing, Models page | done |
| M8 | Anthropic Messages pass-through (`/v1/messages`, `count_tokens`), presets, hybrid models | done |
| M9 | Prompt-cache injection, key/provider cache policy, cache affinity, cache-write pricing | done |
| M10 | Cache-optimized defaults, stable `prompt_cache_key`, 2x write pricing, discovery write prices | done |
| M11 | Lossless payload capture, request export, archive-then-delete, CLI | done |
| M12 | Pinned (favorite) models: Models page stars + combo picker | done |
| M13 | Price refresh: `models.price_source`/`price_updated_at` (schema v9), preview + apply, Models page dialog | done |
| M14 | App storage cap (10 GB default, Settings): payload capture pauses at cap, usage bar; README screenshots/GIF + comparison section | done |

## Archiving requests

Stored requests can be exported and removed without losing history:

- `GET /admin/api/requests/export?format=jsonl|csv` (plus the normal list filters)
  downloads one file; it does not delete anything. The dashboard offers JSONL and
  CSV as separate downloads.
- `POST /admin/api/requests/purge` always writes an archive first, then deletes
  exactly the exported ids. `format=both` writes JSONL and CSV from the same
  snapshot. `dry_run` defaults to `true`, `before` is required and exclusive, and
  pending requests are never deleted. A date-only purge cutoff means the end of
  that UTC day; export and the CLI treat it as midnight UTC.
- `POST /admin/api/requests/delete` ({`request_ids`: [...]}) permanently deletes
  selected rows and their attempts, payloads and usage records without archiving;
  pending requests are skipped and reported. The dashboard supports per-page
  select-all and cross-page selection, cleared when filters/sort/page size change.
- Files land in `<data_dir>/exports/` and can be downloaded through
  `/admin/api/requests/exports/{file}` or moved with the CLI.
- CLI, usable with the server stopped:
  `flashrouter requests export --before YYYY-MM-DD [--format jsonl|csv|both]` and
  `flashrouter requests purge --before YYYY-MM-DD --yes [--format jsonl|csv|both]`.

JSONL is the full-fidelity format: each line is
`{"request": {...}, "attempts": [...], "payloads": [...], "payloads_included": bool}`.
Streamed responses store both a readable `response` payload and the exact
`response_raw` SSE frames. CSV is a flat one-row-per-request summary.

Since stats are computed live from `requests`, purged rows stop contributing to
all-time totals immediately. Payloads are stored in full (no per-request cap);
payload capture pauses once the data directory reaches the app storage cap
(Settings, default 10 GB, 0 = no cap) while requests keep logging.
Deletes reclaim space only after `VACUUM` (off by default in the API, `--vacuum`
in the CLI).

## Definition of done

`git clone` → `./flashrouter run` → dashboard at `:20128` → add provider → create combo →
OpenAI SDK and Claude Code (native `/v1/messages`) work with streaming + tool calls →
auto-fallback observable in request logs → usage/cost shown. `ruff` clean, `pytest` green,
`npm run build` succeeds and `ui/dist` is committed.

## Status

- **Phase:** M0–M13 complete.
- **Working now:**
  - New core package (config, storage/migrations, repository, providers presets,
    router, engine, RTK saver, usage).
  - `/v1/chat/completions` (stream + non-stream), `/v1/models`, `/v1/responses`
    pass-through, `/v1/messages` + `/v1/messages/count_tokens` pass-through,
    `/healthz`.
  - Anthropic-style streaming usage accounting and Anthropic error envelopes.
  - Hybrid `/v1/models` response usable by both OpenAI and Anthropic SDKs.
  - Auto-fallback across combo targets with account cooldown + weighted rotation.
  - Full admin API + redesigned React dashboard (built into `ui/dist`).
  - Cache read/write token tracking, per-model pricing (including cache-read price)
    and a Models page with search, provider filtering, and pagination.
  - Pinned models (favorites): `models.pinned`/`pin_position` (schema v8), a star
    toggle on the Models page with a "Pinned only" filter, and a cross-provider
    "Pinned" group in the combo editor's model picker.
  - Automatic Anthropic `cache_control` injection (system/tools/assistant/final tool
    results, four-breakpoint budget), provider cache-marker capability, per-key
    cache policy/TTL, cache-aware account affinity, and cache-write pricing
    (schema v5: `providers.cache_markers/cache_ttl`, `keys.cache_policy/cache_ttl`,
    `models.price_cache_write`). Automatic-cache providers get a stable hashed
    `prompt_cache_key` and 15-minute affinity; cache writes default to 2x input.
  - Provider discovery imports model prices when the upstream `/models` payload
    includes them.
  - Lossless payload capture (no per-request truncation), raw stream capture
    (`response_raw`), upstream error bodies stored; an app storage cap (default
    10 GB, editable in Settings, 0 = no cap) pauses payload capture once the data
    directory reaches it while requests keep logging, and a Settings usage bar
    shows green / yellow (70%+) / red (90%+) states; export/purge API, dashboard
    dialogs, and `flashrouter requests export|purge`.
  - Requests page multi-select deletion with per-page select-all and cross-page
    selection; selected requests delete with their children while pending rows are
    skipped, and page offsets clamp safely when the last page empties.
  - Combo targets can be toggled off in the combo editor (or via the admin API)
    without deleting them; disabled targets are skipped during routing.
  - Request-journal writes are best-effort: storage failures are logged and shown
    in Settings and `/admin/api/health` with a failure count and last error, while
    a valid inference response is still returned.
  - Large bulk deletions run in 500-request chunks with progress and retain the
    selection on partial failure so a retry can finish the job.
  - Price refresh on the Models page: `models.price_source` (`imported`/`manual`)
    and `models.price_updated_at` (schema v9), a dry-run preview endpoint
    (`POST /admin/api/prices/refresh`) that compares catalog rows with each
    provider's `/models` pricing, updates imported prices only unless
    `include_manual`, and reports providers with no prices; manual edits mark a
    price manual.
  - App storage cap (default 10 GB in `settings.storage_cap_bytes`, editable in
    Settings, 0 = no cap). `/admin/api/settings` exposes it and `/admin/api/health`
    reports `storage_usage_bytes` + `storage_cap_bytes`; `Repository.add_payload`
    pauses payload writes once the data directory reaches the cap (requests,
    attempts and usage still record) and the Settings page shows a usage bar with
    green / yellow (70%+) / red (90%+) states.
  - README: hero + five real screenshots + a short requests demo GIF, a "How it
    compares" section (OpenRouter, 9Router, FastRouter.ai), storage-cap docs; the
    Overview stat grid now wraps 4 + 3 on desktop, combo cards drop the redundant
    "provider #N" line, and relative prices/percentages format cleanly.
  - GitHub Actions CI (`.github/workflows/ci.yml`): pytest on ubuntu + windows
    (Python 3.11/3.12), ruff, dashboard build; README badges.
  - Brand integration: sidebar mark uses the logo image, dashboard serves
    `/favicon.ico`, `/favicon-32x32.png`, `/apple-touch-icon.png`, `/icon-512.png`
    (from `ui/public` via the built `ui/dist`), `docs/brand/` brand kit with a
    1280×640 `social-preview.png` and manifest.
  - Contributor surface: `CONTRIBUTING.md`, `SECURITY.md`, issue forms (bug
    report, feature request), PR template, GitHub Discussions enabled; demo
    scripts in `scripts/demo_upstream.py` + `scripts/demo_seed.py`; stray root
    `package.json` / `package-lock.json` removed.
  - CLI: run/doctor/backup/restore/reset-admin/requests/version/open + bootstrap launchers.
  - 158 tests passing; ruff clean; `ui` builds.
- **Known gaps / next:**
  - Add more tests (cooldown, admin CRUD, RTK edge cases, restore CLI).
  - No chat↔messages translation; `/v1/responses` and `/v1/messages` are
    pass-through only.
  - Cache affinity is in-memory (15-minute TTL, 1 hour for explicit 1h markers); it resets when the process restarts.
  - Payloads stored before session 11 remain truncated; recovery is impossible.
  - Provider secrets are plaintext in local SQLite (local-first, single-user, binds
    127.0.0.1). Deferred hardening: OS-keychain / DPAPI encryption at rest, an
    optional master passphrase, or env-var secret references.
  - Version now `0.6.0`; bump to `1.0.0` when accepted.

## Changelog

- (session 1) Investigated repo; confirmed drift from 9router. Agreed scope: OpenAI-only,
  pip+bootstrap install, redesigned committed dashboard. Added this roadmap.
- (session 2) Full rewrite: new storage schema v2, repository, router, engine with
  fallback/streaming/usage, RTK saver, presets, inference + admin API, CLI + launchers,
  redesigned React dashboard, README. Removed legacy stubs and stale plan files.
  Backend + UI verified end-to-end against a mock upstream (21 tests green).
- (session 3) Fix startup crash on databases created by the old prototype: detect a
  legacy DB (no `flashrouter_meta`/`combo_targets`) and archive it to
  `flashrouter.legacy-<timestamp>.db` before creating the new schema. All DDL is now
  `IF NOT EXISTS`. Removed automatic browser launch from `flashrouter run` (the CLI
  prints the URL instead). Added migration/legacy tests (25 total).
- (session 4) Removed dead admin endpoints (`setup/status`, single provider/combo
  GETs) and the unused `by_model` stats query; de-duplicated `StatusBadge`; dropped
  the unused `--warn` CSS variable; marked the POSIX launcher executable; removed a
  stale `.agents` dependency note. Added schema v3 cache columns (`cache_read_tokens`,
  `cache_write_tokens`, `price_cache_in`), cache-aware usage extraction for
  OpenAI/Responses/DeepSeek/Anthropic-style payloads, discounted cost estimation,
  cache counters in the dashboard, and a Models pricing page (33 tests).
- (session 5) Models page now has search, provider filtering, and 25-per-page
  pagination; fixed the page background gradient so it stays put while scrolling.
  Discover imports upstream prices (OpenRouter `pricing.prompt`/`completion`,
  Together-style per-token values, generic per-1M values), normalizes them to USD
  per 1M, backfills unpriced models, and preserves manual prices. Added pricing
  parser unit tests and a discovery integration test (40 tests).
- (session 6) Added Anthropic Messages pass-through:
  `POST /v1/messages` and `/v1/messages/count_tokens` mirror the incoming API to
  `{base_url}/messages` with model remapping only. Dual `x-api-key`/Bearer auth,
  forwarded `anthropic-version`/`anthropic-beta` and `?beta=true`, Anthropic
  error envelopes, streaming usage capture (`message_start`/`message_delta`),
  hybrid `/v1/models`, `requests.endpoint` (schema v4) with dashboard filter,
  Anthropic-compatible presets, and a provider protocol selector (55 tests).
- (session 7) Fixed requests left blank on "pending"/"interrupted" in the dashboard.
  A client disconnect cancels the streaming response (Starlette/uvicorn spec 2.3),
  which aborted the cleanup awaits and skipped `finish_attempt`/`finish_request`;
  transport errors (`httpx.HTTPError`, pre-stream cancellations, unhandled
  exceptions) had the same effect. Stream/attempt bookkeeping is now shielded with
  `anyio.CancelScope(shield=True)`, disconnects are recorded as `interrupted` with
  `client_disconnect`, transport failures fall back to the next target and are
  recorded, and startup recovery backfills interrupted rows from their successful
  attempt instead of leaving them empty (59 tests).
- (session 8) Prompt caching for any client, any provider. Added
  `services/caching.py` (Anthropic breakpoint anchoring with a four-marker budget,
  OpenAI-shaped system/assistant markers, strip/passthrough modes), provider
  `cache_markers`/`cache_ttl`, per-key `cache_policy`/`cache_ttl`, the
  `x-flashrouter-cache` override, cache-aware account affinity (10-minute
  conversation pinning), RTK skipped while injection is active, and
  `models.price_cache_write` with a 1.25x input default (now 2x). Schema v5; 77 tests.
- (session 9) Made caching cache-optimized by default for every provider. `auto`
  now keeps automatic caching on OpenAI/DeepSeek/Gemini, adds a stable hashed
  `prompt_cache_key` (with 400 fallback), and pins conversations for 15 minutes
  (1 hour for explicit 1h markers); explicit `cache_control` remains opt-in for
  OpenAI-shaped proxies and automatic for Anthropic. RTK is skipped only when
  markers are injected. Cache writes now default to 2x input, and discovery
  imports cache-write prices when the provider exposes them. 83 tests.
- (session 10) Requests page search and filtering overhaul. The list endpoint
  now supports free-text metadata search (`q`, including attempt account/provider/
  error text), substring model matching, provider, account, error-type, key, and
  date-range filters, plus `newest`/`oldest`/`slowest`/`cost` sorting.
  Added `GET /admin/api/requests/filters` for observed filter values and schema v6
  indexes for the new filter columns. The dashboard gained URL-synced filters,
  300ms debounced search, filter chips, date presets/custom range, page-size
   selection, First/Prev/Next/Last pagination, and stale-request cancellation.
   95 tests.
- (session 11) Lossless payloads and request archiving. Removed the 200k payload and
   64k stream caps by default (new `gateway.payload_max_chars`, 0 = unlimited), store
   non-stream responses as raw text, record the exact SSE stream as `response_raw`,
   and persist upstream error bodies. Added `services/archive.py` with a temp-table
   id snapshot, JSONL/CSV export, archive-before-delete purging (dry-run by default,
   pending excluded, batched child/request deletes, optional VACUUM), the
   export/purge/exports admin endpoints, Requests-page Export and Clean up dialogs
   with separate JSONL/CSV downloads, and `flashrouter requests export|purge`.
   Clean-up writes both formats from one snapshot before deleting. 111 tests, ruff
   clean, `ui` builds.
- (session 12) Per-model prompt-cache control. Added `models.cache_policy`
   (`auto`/`force`/`off`) and `models.cache_ttl` (schema v7). Model `off` is a hard
   off that ignores key/request overrides and removes `cache_control`,
   client-supplied `prompt_cache_key`, cache-related HTTP headers
   (`Cache-Control`/`Pragma`), `prompt-caching` beta flags, and account affinity
   from the upstream request; `auto` inherits key/provider behavior and `force`
   injects hints. Model TTL wins over key/provider TTL. Model settings flow through
   combos, catalog names, and `provider/model` routes. Models page gained prompt
   cache and TTL controls. 120 tests.
- (session 13) Multi-select request deletion. Added `POST /admin/api/requests/delete`
   for explicitly selected ids, a transactional repository delete that removes
   attempts/payloads/usage rows, skips pending requests, dedupes ids and chunks
   large selections, and reports skipped ids. The Requests page gained row/page
   checkboxes, cross-page selection scoped to the current filters, a bulk action
   bar and confirmation dialog, plus empty-result page clamping so pagination stays
   consistent after rows disappear.
- (session 14) Request clean-up accuracy. The purge dialog now ignores the page's
   date-range filter (the cutoff is the only date control), offers Last 7 days /
   Last 30 days / Everything up to now presets, and treats a date-only cutoff as
   the end of that UTC day so same-day requests can be archived. Purge previews
   also report how many requests match the active filters but are newer than the
   cutoff, and the disabled button explains exactly which constraint is blocking.
   Added Repository.count_requests, in_scope in dry runs, and same-day cutoff
   coverage. 125 tests, ruff clean, ui rebuilt.
- (session 15) Pinned (favorite) models. Schema v8 adds `models.pinned` and
   `models.pin_position`; `POST /admin/api/models/{id}/pin` pins/unpins in pin
   order (idempotent, 400 for unknown ids), and `GET /admin/api/models` now
   returns `pinned`/`enabled` as booleans. The Models page gains a per-row star
   with optimistic rollback, pinned rows float to the top in pin order, and a
   "Pinned only" filter. The combo editor replaces its `<input list>`/`<datalist>`
   with a `ModelPicker` dropdown: a cross-provider "Pinned" group that fills both
   provider and model in one click, the selected provider's remaining catalog,
   free-text entry, inline pin toggles, and keyboard navigation. 130 tests, ruff
   clean, ui rebuilt.
- (session 16) Documentation audit against the code. README now covers pinned
   models and bulk request deletion, corrects the client-error wording, archive
   download path, date-only cutoff behavior, export-format scope, and the scope
   of `force` cache markers. AGENTS scope now includes Anthropic Messages
   pass-through. ROADMAP lifecycle, module list, archiving notes, and
   storage-failure caveat now match the code.
- (session 17) Combo target enable toggles. The combo editor gained a per-target
   switch with an accessibility label, a disabled-row style, and an all-targets-off
   warning; the saved target `enabled` flags continue to drive routing.
- (session 18) Storage failure resilience. Request-journal writes are best-effort,
   storage failures are counted in memory and exposed through `/admin/api/health`
   and Settings, health survives failing count queries, and failed parent creation
   skips dependent logging instead of producing orphan rows. 137 tests.
- (session 19) Chunked bulk request deletion. The delete dialog sends selections
  in 500-request chunks, shows progress, keeps the dialog and selection on partial
  failure, and refreshes already-deleted rows. Added a 1,000-id API boundary test.
  138 tests, ruff clean, ui rebuilt.
- (session 20) Price refresh. Schema v9 adds `models.price_source`
  (`imported`/`manual`) and `models.price_updated_at`; Discover marks imported
  prices, manual edits mark them manual, and existing discovered rows migrate as
  imported. Added `services/price_refresh.py` (field-level diff against probed
  `/models` pricing: manual prices skipped unless asked, missing cache fields left
  alone, providers with no prices reported) and `POST /admin/api/prices/refresh`
  (dry run by default, `apply` writes imported rows only, `provider_ids` filters).
  The Models page gains a Refresh prices dialog with a change preview, an
  "Also overwrite N manually-set prices" toggle, apply summary, and a "prices
  updated …" hint; dialog scrollbars are themed. 152 tests, ruff clean, ui rebuilt.
  README troubleshooting covers the stale global editable install
  (`ModuleNotFoundError: aiosqlite`) and points at the repo launchers.
- (session 21) App storage cap replaces per-payload truncation. Removed
  `gateway.payload_max_chars` / `FLASHROUTER_PAYLOAD_MAX_CHARS` and payload
  clipping; payloads are stored in full. New `storage.usage.data_dir_bytes` sums
  the data directory; `settings.storage_cap_bytes` defaults to 10 GiB (0 = no
  cap) and is editable in Settings; `Repository.add_payload` skips payload
  writes once usage reaches the cap while requests/attempts/usage still record;
  `/admin/api/health` reports `storage_usage_bytes`/`storage_cap_bytes`; the
  Settings page gained a usage bar with green / yellow / red states and a cap
  editor. README: Overview hero, five real screenshots (Overview, Requests,
  Combos, Models refresh dialog, Settings storage), a short Requests demo GIF,
  a "How it compares" section (OpenRouter / 9Router / FastRouter.ai) and
  storage-cap docs; Overview KPI grid wraps 4 + 3 on desktop; combo cards drop
  the redundant "provider #N" line. Version bumped to 0.5.0; 156 tests, ruff
  clean, ui rebuilt; tagged and released as v0.5.0.
- (session 22) CI and deferred hardening note. Added `.github/workflows/ci.yml`
  (pytest on ubuntu + windows × Python 3.11/3.12, ruff, dashboard
  `npm ci && npm run build`) on current action majors; README gains CI / MIT /
  Python badges; `ui/package-lock.json` synced to 0.5.0. ROADMAP records deferred
  secret-storage hardening (OS-keychain/DPAPI encryption, optional master
  passphrase, env-var references). CI green on all five jobs; 156 tests.
- (session 23) Logo in the product. Derived favicon.ico (16/32/48/64),
  favicon-32x32.png, apple-touch-icon.png (180), icon-512.png, a 128px sidebar
  mark and a 1280×640 social-preview.png from the logo into `docs/brand/` and
  `ui/public` / `ui/src/assets`; sidebar `.brand-mark` now renders the logo
  image; `ui/index.html` links the icons; FastAPI serves the four icon files
  from `ui/dist` (SPA fallback no longer answers them with HTML). Added
  `tests/integration/test_dashboard_brand.py`; 158 tests.
- (session 24) Repo hygiene + 0.6.0. Added `CONTRIBUTING.md`, `SECURITY.md`,
  issue forms (bug report, feature request), `config.yml`, PR template, README
  Contributing section; enabled GitHub Discussions; moved the demo mock
  provider + seeder into `scripts/demo_upstream.py` and `scripts/demo_seed.py`
  (argparse, repo-relative `.demo-data` DB, no error-row noise, bakes in the
  Refresh-prices preview state); deleted the stray root `package.json` /
  `package-lock.json`; re-captured the five README screenshots + Requests GIF
  with the new sidebar logo; bumped version to 0.6.0, moved CHANGELOG
  Unreleased into the 0.6.0 section, tagged and released v0.6.0. 158 tests.
