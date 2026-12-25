# Changelog

## 0.6.0 — 2026-12-25

### Added
- Brand assets and in-product logo: a `docs/brand/` kit derived from the logo
  (`favicon.ico` 16/32/48/64, `favicon-32x32.png`, `apple-touch-icon.png`,
  `icon-512.png`, a 1280×640 `social-preview.png` and a manifest); the README
  header (centered logo, title, badges, tagline) and the dashboard sidebar mark
  now use the logo; `/favicon.ico`, `/favicon-32x32.png`,
  `/apple-touch-icon.png` and `/icon-512.png` are linked from the SPA and
  served from `ui/dist` instead of falling through to the HTML fallback.
- GitHub Actions CI (`.github/workflows/ci.yml`): pytest on ubuntu + windows
  with Python 3.11 and 3.12, ruff, and the dashboard build
  (`npm ci && npm run build`); README gains CI, MIT and Python badges.
- Contributor docs: `CONTRIBUTING.md`, `SECURITY.md`, issue forms (bug report,
  feature request), a PR template, and GitHub Discussions enabled.
- `scripts/demo_upstream.py` + `scripts/demo_seed.py` — the mock provider and
  seeder used for README screenshots, writing to a gitignored `.demo-data/`.
- README screenshots and the Requests demo GIF re-captured with the new logo.

### Changed
- Deferred secret-storage hardening (OS-keychain/DPAPI encryption, optional master
  passphrase, env-var references) is recorded in the roadmap as a later step.
- Removed the stray root `package.json` / `package-lock.json` (empty leftovers
  from tooling).

## 0.5.0 — 2026-12-25

### Added
- **Refresh prices** on the Models page: previews field-level price changes from
  each provider's `/models` and updates imported prices only (manual prices are
  kept unless you opt in). New `POST /admin/api/prices/refresh` (dry run by
  default) and `services/price_refresh.py`.
- **App storage cap**: total data-directory usage (database, payloads, exports,
  backups) is capped at **10 GB** by default; change it in **Settings → Storage &
  health** (0 = no cap). When the cap is reached, new payload capture pauses while
  requests, attempts and usage keep recording.
- **Storage usage bar** in Settings with green / yellow (70%+) / red (90%+)
  states, plus the cap editor.
- README: Overview hero, five real screenshots (Overview, Requests, Combos,
  Models refresh dialog, Settings storage), a short Requests demo GIF, and a
  "How it compares" section (OpenRouter, 9Router, FastRouter.ai).

### Changed
- Payloads are stored in full — the per-payload `gateway.payload_max_chars` cap
  and `FLASHROUTER_PAYLOAD_MAX_CHARS` env var were removed in favour of the
  storage cap.
- Schema v9: `models.price_source` (`imported` / `manual`) and
  `models.price_updated_at`; Discover marks imported prices, editing a model
  marks it manual, and existing discovered rows migrate as imported.
- `/admin/api/settings` reports and accepts `storage_cap_bytes`;
  `/admin/api/health` reports `storage_usage_bytes` and `storage_cap_bytes`.
- Overview stat cards wrap 4 + 3 on desktop; combo cards no longer print the
  redundant `provider #N` line; storage percentages below 0.1% show `<0.1%`.

## 0.4.0 — 2026-12-01

- OpenAI Chat Completions and Anthropic Messages endpoints at one local address,
  combos with ordered fallback, multi-account rotation, auto-fallback.
- Prompt-cache marker injection and account affinity, cache read/write token
  accounting and cache-aware cost estimates.
- Searchable request/attempt log with full payload capture, JSONL/CSV export,
  archive-then-delete clean-up, and multi-select request deletion.
- Pinned models, per-model prompt-cache policy, RTK token saver for tool output,
  React dashboard committed as `ui/dist`, 138 tests.

## Earlier

0.1.0–0.3.x were the initial local gateway prototype and dashboard rewrite; see
`docs/ROADMAP.md` for the session-by-session history.
