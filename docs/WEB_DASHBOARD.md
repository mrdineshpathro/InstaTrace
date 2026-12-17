# InstaTrace web dashboard (v3.0)

InstaTrace 3.0 adds an optional local AI analyst to the v2 FastAPI dashboard. It runs
the **same scanner, SQLite database, reports and exports** as the terminal, so
nothing from v1 is replaced or migrated away. The browser is only a front end:
all collection happens on your machine, under the same rate limits and ethics
rules.

```
┌──────────────────────────────────────────────────────────────────────┐
│  Public or explicitly authorized data only.                          │
│  No Instagram login, cookies, CAPTCHA bypassing or private content.  │
└──────────────────────────────────────────────────────────────────────┘
```

## Start it

```bash
instatrace web                 # http://127.0.0.1:8080
instatrace web --open          # also open the default browser
instatrace web --port 9000
instatrace web --host 0.0.0.0  # remote access; a token is generated
```

The terminal prints a boxed banner containing the dashboard address, reports
directory, database path and authentication state before uvicorn starts:

```
  ==================================================================
  INSTATRACE OSINT v7.0.0 — WEB DASHBOARD
  ==================================================================
  Local address : http://127.0.0.1:8080
  Reports       : /home/you/InstaTrace/results
  Database      : /home/you/InstaTrace/database/instatrace.db
  Authentication: disabled (localhost only)
  Stop          : Ctrl+C
  ==================================================================
```

`instatrace` (the interactive menu) also prints the dashboard URL in its banner.
Menu option **13** starts the dashboard without leaving the menu; the `web` and
hidden `serve` commands are aliases.

The default bind is **127.0.0.1:8080**. Configuration and environment fallbacks:

| Setting | CLI | Config `[web]` | Environment |
| --- | --- | --- | --- |
| Host | `--host` | `host` | `INSTATRACE_WEB_HOST` |
| Port | `--port` | `port` | `INSTATRACE_WEB_PORT` |
| Token | `--token` | `token` | `INSTATRACE_WEB_TOKEN` |
| Open browser | `--open` | `open_browser` | `INSTATRACE_WEB_OPEN_BROWSER` |

If the resolved host is not loopback, `instatrace web` **always** requires an
access token. When none is supplied, a random URL-safe token is generated,
printed once and saved as `web.token` in `config/config.toml` (mode `0600`).
Loopback binds stay frictionless by default; setting a token explicitly protects
localhost too.

## Authentication

Supported credentials, in order:

1. `Authorization: Bearer <token>` — scripts and API clients.
2. `X-InstaTrace-Token: <token>` — convenient for curl.
3. `?token=<token>` — for one-off links and WebSocket handshakes.
4. The login form, which sets an HMAC-derived, HttpOnly `instatrace_session`
   cookie for 12 hours.

`GET /login` is public, as are `/healthz`, `/api/auth/status`, `/favicon.ico`
and `/static/*`. Everything else, including every `/api/*` route and the
WebSocket, is denied with `401`/redirect when authentication is enabled. Use
**Lock dashboard** in the sidebar or `/logout` to clear the cookie.

The token is never written to reports. API keys are masked in `GET /api/settings`
and blank fields in `PUT /api/settings` leave the stored key unchanged.

## Views

| View | What it contains |
| --- | --- |
| **Overview** | New-scan form, dork preview, live scan panel, event log, current statistics, recent scans, authorized import form |
| **Results** | Search, facet filters, sorting, pagination, duplicate-aware metrics, source links, verification badges, per-scan downloads |
| **Scan history** | Every local scan with status, engine, URL/verification counts; open, pause, resume, cancel, HTML download and ZIP bundle |
| **Queries** | The exact dork, engine, module, status, result count and timestamp of every executed query |
| **Comments** | Authorized comment imports (confirmed) separated from publicly indexed snippets (leads), plus import provenance |
| **AI engine** | Ollama status, model selection, offline analysis, source-cited findings, false-positive/duplicate review, summaries, notes, natural-language questions and dork suggestions |
| **AI models** | Dedicated model settings page: enable/disable AI, endpoint, model, timeout, context, output, batch, CPU threads, GPU layers and unload control |
| **Settings** | Rate limit, concurrency, timeouts, retries, default depth, TLS, proxy, providers, API keys, access token |
| **Update center** | Installed/latest versions, channel, release notes, download size, signed-update progress, settings, history, backups and Check/Download/Install/Restart/Rollback |
| **Version & updates** | App/developer/Python/platform/database metadata, capabilities and system monitor; update controls live in Update center |

Dark and light themes are selectable at the bottom of the sidebar. The choice is
stored in `localStorage`; no preference leaves the browser. Layout is responsive
from a narrow Termux phone screen up to a desktop.

## Scans and live progress

Enter a handle (`example`, `@example` or a profile URL), pick modules, search
engines, depth and report formats, then **Start scan**.

- `POST /api/scans` validates the username, expands modules and starts an
  `asyncio` task through `ScanManager`.
- The dashboard opens `WS /api/ws/jobs/{job_id}`. The server first sends a
  `snapshot` with the job and the last 40 events, then streams
  `started`, `stage`, `query`, `manual`, `progress`, `reports`, `state`,
  `finished`, `failed` and `cancelled` events. An idle socket receives a `ping`
  every 20 seconds. If the socket drops, the UI reconnects and also falls back to
  polling.
- **Pause** halts before the next query checkpoint; **Resume** continues the same
  in-memory job; **Cancel** preserves partial evidence, writes a cancelled report
  and note, and stops the background task. A paused scan is also resumable after
  a server restart, from the history table.
- Only one managed job per username may run at a time (`409` otherwise).

Scans started in the browser are normal InstaTrace scans: they appear in
`instatrace history`, write the same result folders, and can be regenerated with
`instatrace report`.

## Results, duplicates and confidence

`GET /api/scans/{id}/results` accepts:

| Parameter | Values |
| --- | --- |
| `q` | Free text across URL, title, snippet, query, engine, owner and source URLs |
| `category` | `profile`, `post`, `reel`, `igtv`, `hashtag`, `external`, … |
| `verification` | `confirmed`, `probable`, `unverified` |
| `origin` | `search`, `import:liked`, `import:comments`, … |
| `module` | `profile`, `posts`, `reels`, `mentions`, `comments`, … |
| `status` | URL status such as `unknown`, `live`, `unavailable` |
| `sort` / `direction` | `first_seen`, `last_seen`, `confidence`, `category`, `verification`, `status`, `url`; `asc`/`desc` |
| `page` / `page_size` | 1-based page, 1–500 rows |

Repeated filters are accepted (e.g. two `category` values). The response includes
`items`, `total`, `pages`, counts, summary, facets and duplicate metrics.

**Duplicate URL detection** happens twice:

1. Storage normalises URLs, strips tracking parameters and enforces
   `UNIQUE(username_lower, normalized_url, origin)`.
2. Each stored URL can own several `sources` records (engine, query, source URL,
   title, snippet). The results endpoint reports `unique_urls` and
   `duplicates_merged` — the number of duplicate source references collapsed
   into those rows. The UI shows "duplicate refs merged" in the result meta line.

Every result links to its public URL and lists every source that referenced it.
`confirmed` / `probable` / `unverified` follow the same rules as v1:
the handle in the Instagram path or an authorized export is `confirmed`; a
handle only in the snippet is `probable`; a query-only association is
`unverified`. External pages are capped at `probable`.

## Downloads and exports

| Endpoint | Result |
| --- | --- |
| `GET /api/scans/{id}/download/{artifact}` | One artifact: `.html`, `.htm`, `.csv`, `.json`, `.txt`, `.log` |
| `GET /api/scans/{id}/bundle` | ZIP of all downloadable artifacts plus a fresh `export.json` |
| `GET /api/scans/{id}/export/html` | Standalone HTML report |
| `GET /api/scans/{id}/export/json` | Full machine-readable scan object |
| `GET /api/scans/{id}/export/csv` | One row per stored URL |
| `GET /api/scans/{id}/export/txt` | Plain-text link list |
| `GET /api/scans/{id}/files` | JSON list of artifacts, sizes and URLs |

Artifact paths are resolved and checked against the scan's results directory;
traversal, unknown suffixes and missing files return `400`/`404`. Responses use
`Content-Disposition: attachment` and `Cache-Control: no-store`.

The **Files** and **Download ZIP** buttons in the Results header use these
endpoints. The offline `report.html` written by the scanner remains a separate,
self-contained artifact and is unchanged from v1.

## Authorized likes and comments

The Overview view includes an **Authorized import** card. Upload your own
Instagram export (`.zip`, `.json`, `.html`, ≤100 MB), specify the account and
choose likes, comments or both.

`POST /api/imports` stores the upload under `database/imports/`, parses it with
the v1 importer in a threadpool, persists records through the shared
`store_parsed_import` service (the same function the CLI uses), regenerates
reports and returns the affected scan. The Comments view labels imported records
`confirmed`/`authorized`; public snippets are labelled `indexed lead` and are
never presented as verified comment text.

## Settings

`GET /api/settings` returns general/search/AI/web/path sections, depth presets,
known warnings and a `configured_keys` map (booleans only). `PUT /api/settings`
writes `general.*`, `search.*`, `ai.*` and selected API keys through the existing
`set_config_value` helper, reloads `AppConfig`, updates the live manager and
returns the changed keys plus `restart_required` when the access token changed.

The AI section validates the Ollama URL, context/output limits, timeout, model
name, GPU layers, CPU threads, batch size, evidence budget and retries. See
[AI_ENGINE.md](AI_ENGINE.md) for hardware guidance and the full safety model.

Validation covers ranges (`rate_limit` 0.05–20, concurrency 1–16, timeout
1–180 s, retries 0–10), known providers, at least one provider, known depth names,
and masked/blank API-key values. Changing `web.token` takes effect immediately;
changing host/port requires a restart.

## System monitor, version and updates

- `GET /api/system` returns CPU, load averages, cores, memory, disk, process RSS
  and threads, PID, host details and uptime. It uses `/proc` and the standard
  library on Kali/Debian/Termux and `psutil` when available. The header chips and
  Version view refresh every 8 seconds while visible.
- `GET /api/version` returns app/developer/version, Python/platform, database
  path/schema/size/row counts, web bind/auth state, manager stats, features,
  modules and depth presets.
- `GET /api/updates/check?force=true` queries the latest GitHub release and
  compares semantic versions. Results are cached for 15 minutes; `force=true`
  bypasses the cache. Network failures are reported in `error` and never break
  the dashboard. There is no automatic download or telemetry.

## API map

All JSON routes are under `/api`; OpenAPI docs are at `/api/docs` and the schema
at `/api/openapi.json`.

```
GET    /api/healthz
GET    /api/auth/status
GET    /api/version
GET    /api/system
GET    /api/updates/check?force=
GET    /api/providers
GET    /api/modules
GET    /api/dorks?username=&modules=&engines=
GET    /api/bootstrap

POST   /api/scans
GET    /api/scans?limit=&username=
GET    /api/scans/{id}
GET    /api/scans/{id}/results?q=&category=&verification=&origin=&module=&status=&sort=&direction=&page=&page_size=
GET    /api/scans/{id}/queries
GET    /api/scans/{id}/comments
GET    /api/scans/{id}/files
GET    /api/scans/{id}/download/{artifact}
GET    /api/scans/{id}/bundle
GET    /api/scans/{id}/export/{html|json|csv|txt|md}
POST   /api/scans/{id}/pause
POST   /api/scans/{id}/resume
POST   /api/scans/{id}/cancel

GET    /api/jobs?include_finished=
GET    /api/jobs/{job_id}
GET    /api/jobs/{job_id}/events?limit=
POST   /api/jobs/{job_id}/pause
POST   /api/jobs/{job_id}/resume
POST   /api/jobs/{job_id}/cancel
WS     /api/ws/jobs/{job_id}

POST   /api/imports            (multipart: file, username, kind)
GET    /api/settings
PUT    /api/settings

GET    /api/ai/status
GET    /api/ai/models
POST   /api/ai/model
POST   /api/ai/unload
POST   /api/ai/analyze         (scan_id in body)
GET    /api/scans/{id}/ai
POST   /api/scans/{id}/ai/analyze
POST   /api/scans/{id}/ai/ask
POST   /api/scans/{id}/ai/dorks
GET    /api/scans/{id}/ai/report
```

AI endpoints return `503` when Ollama is unreachable, `504` on model timeout and
`422` for invalid settings or an unknown model. Batch failures are isolated and
stored as a `partial` analysis rather than discarding successful findings.

Errors are standard FastAPI JSON (`{"detail": "..."}`). Expected status codes:
`401` unauthenticated, `404` unknown scan/job/artifact, `409` invalid state or
duplicate active scan, `413` oversized upload, `422` validation failure.

## Architecture

```
instatrace/web/
├── app.py        # create_app(), serve(), pages /login /logout /healthz, CSP
├── api.py        # one APIRouter: JSON API + WebSocket
├── manager.py    # ScanManager, ScanJob, background asyncio tasks
├── auth.py       # token middleware, bearer/header/query/cookie checks
├── settings.py   # WebSettings: bind, port, token, URL helpers
├── schemas.py    # Pydantic request models
├── system.py     # /proc-first resource metrics
├── updates.py    # GitHub release check with cache
├── templates/    # index.html and login.html (Jinja2)
└── static/       # app.css, app.js, favicon.svg (no CDN, no inline JS)
```

`create_app(config=None, *, manager=None, web_settings=None, config_overrides=None,
recover_stale=True)` is the test seam. It sets `app.state.config`,
`app.state.manager`, `app.state.web_settings`, `app.state.web_token` and
`app.state.started_at`; the lifespan marks stale scans interrupted and shuts
active jobs down cleanly. `serve()` resolves `WebSettings`, ensures a remote
token, prints the banner and calls uvicorn.

The browser never talks to Instagram. It only calls same-origin `/api` routes and
the WebSocket. CSP is `default-src 'self'`, so JavaScript and CSS are external
files; there are no inline handlers. `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and
`Permissions-Policy` are set on every response.

`ScanManager` owns up to 50 jobs in memory (completed jobs are pruned), one
`ScanControl` per job, a bounded event deque and subscriber queues. Each job runs
the existing `Scanner` with a fresh SQLite connection; the database connection is
created with `check_same_thread=False` and all access is serialised by the
`Database` lock, so the threadpool and event loop can share it safely. Paused
scans are marked in SQLite and can be resumed later.

## Termux and Kali notes

- The dashboard has no browser automation and no Node.js build step. `app.js`
  and `app.css` ship pre-written.
- On Termux, start with `instatrace web`, then open
  `http://127.0.0.1:8080` in the Android browser. Android may suspend background
  processes when the screen is off; keep Termux awake for long scans.
- On Kali/Debian, `./install.sh` installs the web dependencies in `.venv`.
- If port 8080 is busy: `instatrace web --port 8081`. To expose the dashboard on
  a LAN or through a reverse proxy, use `--host 0.0.0.0` and copy the generated
  token from the banner; terminate TLS at your reverse proxy if the network is
  untrusted.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Address already in use` | Choose another `--port`; find the listener with `ss -ltnp \| grep 8080` |
| `ModuleNotFoundError: fastapi` | Install dependencies: `pip install -r requirements.txt` and `pip install -e .` inside the venv |
| Login page keeps returning | Copy the token exactly from the banner or `config/config.toml`; check `INSTATRACE_WEB_TOKEN` is not overriding it |
| Blank dashboard | Open `/api/healthz`; check the uvicorn log; hard-refresh to bypass a cached page |
| Live panel stops updating | The UI reconnects automatically; verify a proxy is not stripping WebSocket upgrades, or pause/refresh |
| Remote access denied | Non-loopback binds always require a token; use bearer auth or the login page |
| No scans in history | The dashboard reads the same SQLite database as the CLI; confirm `--db`/`INSTATRACE_DB` and `--output-dir` |
| Import rejected | Use `.zip`, `.json` or `.html` up to 100 MB from your own export; check the file is not empty |
| AI shows OFFLINE | Run `ollama serve`; confirm `curl http://127.0.0.1:11434/api/tags`; check the base URL in **AI models** |
| AI has no models | `ollama pull qwen2.5:3b`, then **Re-detect models** |
| AI timed out | Raise `ai.timeout` or lower `context_limit`, `batch_size` and `max_evidence_chars` |
| CUDA out of memory | Set GPU layers to `0` (CPU) or lower it in **AI models**; unload other GPU models |
| Unsupported AI answer | The response cited no local source. Ask a narrower question about saved results |
| System metrics show 0% | `/proc` may be restricted (containers); install `psutil` for a fallback, or ignore the first CPU sample |

## Verification

The web layer is covered by `tests/test_web.py` (dashboard shell/CSP, auth,
bootstrap/catalogues, full offline scan, filtering/pagination, duplicate metrics,
downloads/exports/ZIP, pause/resume/cancel, WebSocket snapshot/auth, imports,
settings validation/token change, update-check stubbing) plus `tests/test_ai.py`
(15 offline AI tests: Ollama detection, local-only endpoint enforcement, model
selection, analysis, source validation, partial recovery, prompt fencing, memory
budgets, questions, dorks, reports, AI settings, menu registration and API routes). No test makes a
network request.

```bash
. .venv/bin/activate
pytest -q
ruff check .
```

See also: [USAGE](USAGE.md), [ARCHITECTURE](ARCHITECTURE.md),
[AI_ENGINE](AI_ENGINE.md), [ETHICS](ETHICS.md), [TROUBLESHOOTING](TROUBLESHOOTING.md).
