# Security policy

FlashRouter is a local-first, single-user tool. It binds to `127.0.0.1` by
default and stores everything (providers, encrypted-not secrets, requests) in a
local SQLite database. That design shapes what counts as a vulnerability.

## Supported versions

The latest `0.x` release (currently 0.6.x) receives security fixes. Older
pre-release versions are not supported.

## Reporting a vulnerability

Please **do not** open a public issue for security problems. Use GitHub's
private vulnerability reporting:

1. Go to the repository's **Security** tab → **Report a vulnerability**, or
   open https://github.com/RadinRavankhah/FlashRouter/security/advisories/new
2. Include the affected version (sidebar or `flashrouter --version`), your OS,
   a minimal reproduction, and the impact you believe it has.

You'll get a best-effort acknowledgement, usually within a few days. Please
give us a chance to ship a fix before publishing details.

## Known design choices (not vulnerabilities by themselves)

- **Provider secrets are stored in plaintext in the local SQLite file** (as is
  the gateway's own data). Anyone who can read your user profile can read them.
  Encrypting secrets at rest is a deferred hardening item — see
  [docs/ROADMAP.md](docs/ROADMAP.md). Don't share your data directory or
  database backups.
- **The admin API uses a single optional shared token** (`FLASHROUTER_ADMIN_TOKEN`
  / `[admin] token`) plus CSRF checks — it is not multi-user authentication.
  Keep the bind address on `127.0.0.1`; if you expose it, put it behind your
  own auth/proxy and TLS.
- **Localhost is trusted by default** when no admin token is set. Other users
  on the same machine (or malware running as you) are outside the threat model.
- **Cost figures are estimates** from the prices you configure, not billing.

## Good reports look like

- SSRF / arbitrary file read through provider URLs, headers, exports, or
  backup/restore paths
- Admin API auth / CSRF bypasses, or anything that leaks provider secrets to a
  client or upstream
- Prompt/payload leakage to a different provider or account than intended
- Crash / disk-exhaustion vectors reachable from the gateway endpoints
