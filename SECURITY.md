# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 2.0.x | ✅ |
| 1.0.x | ✅ |

## Reporting a vulnerability

Please report security issues privately via GitHub's **Security → Report a
vulnerability** advisory form on
[github.com/mrdineshpathro/InstaTrace](https://github.com/mrdineshpathro/InstaTrace/security/advisories/new).

Include:

- affected version (`instatrace --version`),
- operating system and Python version,
- a minimal reproduction (no real usernames, exports or API keys),
- impact and suggested fix if you have one.

Do not open a public issue for exploitable problems. You can expect an initial
response within seven days.

## Scope

In scope:

- credential/API-key leakage (config handling, reports, logs, HTML),
- path traversal (usernames, archive extraction, report filenames),
- unsafe deserialisation or command execution from imported data or plugins,
- SSRF or request-redirect abuse in URL handling,
- XSS in the generated HTML report or web dashboard,
- bypass of dashboard authentication or download path confinement,
- prompt-injection or provenance bypass in the optional local AI layer,
- dependency vulnerabilities reachable through normal use.

Out of scope:

- Instagram or search-engine rate limiting / CAPTCHA responses,
- the accuracy or availability of publicly indexed data,
- the behaviour of third-party plugins installed by the user,
- issues that require the attacker to already control the local machine or the
  user's API keys.

## Security design notes

- **No credential collection.** InstaTrace never asks for and never stores
  Instagram passwords, session cookies, tokens or 2FA codes.
- **No Instagram authentication.** No Instagram login endpoint, password,
  cookie or session token is ever used; no private content is requested. The
  dashboard's own token protects local/remote access to collected data.
- **Dashboard access control.** Loopback binds are local-only by default.
  Non-loopback binds require a token generated with `secrets.token_urlsafe`,
  compared in constant time, delivered via bearer/header/query or an
  HMAC-derived HttpOnly SameSite=Lax cookie. `/api/*` and WebSockets are
  protected; only login, health, auth-status and static assets are public.
- **Browser hardening.** Strict CSP (`default-src 'self'`, no inline script),
  `X-Frame-Options: DENY`, nosniff, no-referrer, Permissions-Policy and
  `Cache-Control: no-store` on API responses. All dynamic text is escaped in JS.
- **Key handling.** API keys are read from environment variables first. When
  written to `config/config.toml` the file is created with mode `0600` and keys
  are masked in `instatrace config --show` output and reports.
- **Local-only data.** Reports are written to the user's disk; the tool has no
  telemetry and no upload path.
- **Input validation.** Usernames are validated (`^[A-Za-z0-9._]{1,30}$` with
  additional dot rules); path components are sanitised before files are created.
- **Archive safety.** ZIP imports reject absolute paths, `..` traversal, failed
  CRC entries and archives above the 512 MiB safety limit.
- **HTML escaping.** Jinja2 autoescaping plus `tojson` for embedded data; no
  untrusted HTML is inserted into the dashboard.
- **Atomic writes.** Report files are written to a temporary file and renamed,
  so interruption cannot leave a partially trusted report.
- **Network hygiene.** HTTPS only, bounded timeouts, global rate limiting,
  exponential backoff and no automatic credential/cookie forwarding.
- **Local AI only, and never trusted.** The optional v3 engine talks to the
  Ollama endpoint configured by the user (loopback or private-network only,
  localhost by default), with proxy environment variables ignored. It never starts/downloads models, never runs
  inference in the background and never sends data to a cloud service. Search
  titles, snippets and queries are treated as untrusted third-party data,
  stripped of control characters, length-bounded and fenced as evidence.
- **AI provenance is code-enforced.** The model cannot return URLs that become
  findings. Findings are matched by local evidence IDs, `source_url` is copied
  from SQLite, findings without a source are rejected, uncited notes are
  dropped and unsupported answers are marked. AI cannot upgrade verification
  beyond local URL/title/snippet limits.
- **Plugins run with your privileges.** Only install plugin files you trust;
  this is documented in the README and in `modules/README.md`.

## Hardening recommendations

- Prefer environment variables over storing keys in files.
- Keep `config/config.toml`, `database/` and `results/` out of version control
  (already ignored).
- Run scans inside a dedicated virtualenv or container when working with client
  data.
- Delete result folders containing personal data when the engagement ends.
- Review `modules/` before running the CLI after pulling changes.
- Keep the dashboard on `127.0.0.1` unless you need remote access. If you expose
  it, use `--host 0.0.0.0` so a token is enforced, place it behind a TLS reverse
  proxy, and never share the token in screenshots or logs.
- Treat uploaded exports and result folders as sensitive personal data; delete
  them when the engagement ends.
- Treat AI findings as leads. Verify against the cited original source URL and
  do not present a model summary as evidence in a professional report. Keep
  Ollama bound to localhost unless you deliberately secure a remote endpoint.
