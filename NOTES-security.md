# Night security pass (task 32f76a, 13/12)

## Fixed
- Earlier, live (8b05092): web idle timeout 60 s; claim rate limit uses the last X-Forwarded-For hop; `--no-auth` only for
  localhost names; svelte 5.61.
- Hub API (Docker bridge): no idle timeout (a silent connection held a thread for ever) and a negative Content-Length
  read everything sent, before the 256 kB cap. Now 60 s and 400. Not deployed.

## Checked, nothing to change
- Dependencies: `npm audit` 0, nothing outdated. Python: the core is stdlib; optional `rich`/`textual` have no known
  vulnerability in pip-audit (the only hits were the throwaway venv's own old pip); gi/GTK, tmux, gh come from the OS.
- Secrets (no gitleaks here: regex over `git log --all -p`): hits only in tests/test_connector_tools.py (7fb0091) and
  tests/test_orchestrator.py (61ee404, 9c9caf5), both test fixtures.
- Routes: every web `/api/*` needs the Satela session or the app's signed cookie, except phone routes (device token),
  `/api/phone/pair/claim` (one-time code, rate limit) and `/webhook/whatsapp` (loopback only + HMAC). WebSocket checks
  Origin; uploads and `/api/file` stay inside upload folders; chat links are http(s) only.

## Not fixed, and why
- A web app session lasts 7 days, and logout does not revoke a copied cookie (stateless). `devraid web logout-all` ends
  all of them. Changing it needs a session store: Kleber's call.
- bandit HIGH: SHA1/MD5 only make ids and the WebSocket handshake; `shell=True` runs the configured checks and the
  command Kleber approves (by design).
- bandit MEDIUM: fixed URLs (B310); the hub refuses 0.0.0.0 (B104); `/tmp/devraid-heavy.lock` is 0666 on purpose (two
  users share the queue; the kernel's protected_symlinks covers it); `/tmp` fallback of dictation only without
  XDG_RUNTIME_DIR.
- The page's CSP allows https images, so a message or avatar can make the browser load a remote URL. Kept: avatars use it.
