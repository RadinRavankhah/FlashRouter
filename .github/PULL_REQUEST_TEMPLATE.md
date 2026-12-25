## What changed

<!-- A sentence or two plus the user-visible effect. -->

## Why

<!-- Link the issue / discussion, or explain the problem. -->

## Checks

- [ ] `pytest -q` passes locally
- [ ] `ruff check .` passes
- [ ] `cd ui && npm run build` passes and `ui/dist` is committed (if the dashboard changed)
- [ ] `README.md` / `docs/ROADMAP.md` / `CHANGELOG.md` updated if behaviour or claims changed
- [ ] No secrets, `config.toml`, or `.demo-data/` in the diff
