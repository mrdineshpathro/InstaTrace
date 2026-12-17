# Changelog

All notable changes to InstaTrace are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] — 2026-12-17

The **Web Dashboard Upgrade**. Every v1 CLI command, report format, database
record and installer behaviour is preserved; the dashboard is an additional
front end to the same scanner.

### Added

- **FastAPI dashboard** (`instatrace web`, alias `serve`) served on
  `http://127.0.0.1:8080` by default. The launcher prints the address, reports
  directory, database path and authentication state, and can open the browser.
- **Responsive cybersecurity UI** with dark/light themes, sidebar navigation,
  statistics, scan form, dork preview, history, queries, comments, settings,
  version and system views. All CSS/JS is shipped locally; no CDN, no inline
  script and a strict `default-src 'self'` content security policy.
- **Real-time progress over WebSockets** (`/api/ws/jobs/{job_id}`): snapshot
  replay, stage/query/manual/progress/report/state/terminal events, idle pings,
  automatic reconnection and polling fallback.
- **Scan control**: start, pause, resume and cancel background scans through
  `ScanControl`; paused work is persisted in SQLite and can resume after a
  restart. One active managed job per username.
- **Evidence browser**: free-text search across URL/title/snippet/query/engine/
  sources, category/verification/origin/module/status facets, sortable columns,
  pagination, confidence display, clickable public URLs and per-result source
  attribution.
- **Duplicate detection reporting**: normalised URL storage plus
  `unique_urls`/`duplicates_merged` metrics showing how many source references
  were collapsed into each row.
- **Downloads and exports**: individual artifacts, complete ZIP bundles with a
  fresh `export.json`, and HTML/JSON/CSV/TXT report exports from the UI or API.
- **Authorized import uploads** (`.zip`/`.json`/`.html`, 100 MB limit) using the
  existing parser and a shared `store_parsed_import` service, so CLI and web
  imports behave identically.
- **Settings management** for rate limit, concurrency, timeout, retries, depth,
  TLS, proxy, providers, API keys and dashboard token, with validation and
  masked key display.
- **System monitoring** from `/proc` with optional `psutil` acceleration; CPU,
  load, memory, disk, process RSS/threads, host and uptime.
- **Version and update page**: build/platform/database metadata, capability list
  and a manual GitHub release check cached for 15 minutes.
- **Authentication for remote access**: localhost stays frictionless; any
  non-loopback bind requires a token, generated and saved `0600` when absent.
  Supports bearer/header/query credentials and an HttpOnly login cookie, plus a
  login page and logout control.
- **Shared service seams**: `instatrace/services.py` for import persistence and
  `instatrace/control.py` for pause/resume/cancel and progress, used by both the
  CLI and web layers.
- **Documentation**: `docs/WEB_DASHBOARD.md` (start, auth, views, API map,
  architecture, Termux/Kali notes, troubleshooting), README and installer
  updates.
- **Tests**: FastAPI TestClient coverage for the dashboard shell/CSP, auth and
  login, catalogues, a full offline scan, filtering/pagination, duplicates,
  downloads/exports/ZIP, pause/resume/cancel, WebSocket snapshot/auth, imports,
  settings/token changes, update-check stubbing and CLI launch.
- Web dependencies (`fastapi`, `uvicorn`, `websockets`, `python-multipart`) are
  declared in `pyproject.toml` and `requirements.txt`; package data now includes
  `instatrace/web/templates` and `instatrace/web/static`.

### Changed

- **Version 2.0.0.** The interactive menu gains option **13 — Launch the web
  dashboard**; options 1–12 are unchanged.
- The startup banner prints the dashboard URL for the current version.
- SQLite connections use `check_same_thread=False`, serialised by the existing
  `Database` lock, so threadpool API requests can share connections safely.
- Scan and import persistence are now shared helpers rather than CLI-only code.
- Scanners accept an optional control gate and emit richer progress events while
  keeping the original CLI output and reports.
- Installers mention `instatrace web`; the example config documents `[web]`.

### Security

- Non-loopback dashboard binds require authentication; tokens are generated with
  `secrets.token_urlsafe`.
- Session cookies are HMAC-derived, HttpOnly and SameSite=Lax; token comparisons
  are constant-time.
- Download paths are traversal-checked and restricted to known suffixes.
- Uploads are suffix-checked, size-limited and stored outside the results tree.
- Security headers include CSP, `X-Frame-Options: DENY`, nosniff, referrer and
  permissions policies; API responses are `no-store`.
- No telemetry, no auto-update downloads, no Instagram credentials and no
  CAPTCHA bypassing.

### Preserved from 1.0.0

- All CLI commands, exit codes and the 12 original menu actions.
- Search providers, manual mode, dorks, profile/post/Reel/mention/comment
  discovery, URL normalisation, verification levels, plugins, SQLite schema,
  resumable scans, result-folder archiving, offline reports and developer
  branding.

[2.0.0]: https://github.com/mrdineshpathro/InstaTrace/releases/tag/v2.0.0

## [1.0.0] — 2026-01-17

First public release.

### Added

- **Interactive terminal** with an ASCII banner, developer card and a 12-option
  menu covering profile discovery, dorks, posts, Reels, mentions, indexed
  comments, authorized likes/comments imports, URL validation, run-all, report
  browsing and exit.
- **Typer CLI** with `scan`, `dorks`, `import`, `history`, `report`, `export`,
  `validate`, `extract`, `providers`, `config` and `menu` commands, plus
  `--version` and rich `--help` output.
- **Dork generator** with 22 curated Google-style queries covering profiles,
  posts, Reels, mentions/tags, comments, hashtags and off-platform mentions,
  rendered per engine with ready-to-open URLs.
- **Search providers**: DuckDuckGo (HTML + lite endpoints), Bing, Mojeek,
  Google Programmable Search, Brave Search API and SerpAPI. Every provider
  reports `ok`, `empty`, `blocked`, `error`, `skipped` or `manual`; CAPTCHAs and
  rate limits are never bypassed.
- **Manual mode** that only generates dork URLs for the user to open, plus
  `extract` to import URLs from a pasted list or a saved results page.
- **Public profile discovery** through Instagram's public web profile JSON
  endpoint with an Open Graph HTML fallback; private and missing accounts are
  labelled instead of guessed.
- **Authorized data-export parser** for JSON, HTML, ZIP and extracted folders,
  producing liked post/Reel URLs, commented post URLs, comment text and
  timestamps — with safe ZIP extraction and duplicate merging.
- **URL engine** that normalises URLs, strips tracking parameters, classifies
  profiles/posts/Reels/IGTV/stories/hashtags/external links, de-duplicates,
  assigns confidence and separates confirmed/probable/unverified results.
- **SQLite database** with scans, URLs, many-to-many scan links, sources,
  queries, imports, comment records and profiles; interrupted scans can be
  resumed with `--resume`.
- **Offline HTML dashboard** (dark cybersecurity theme) with statistics,
  profile card, searchable/sortable/filterable URL table, source links,
  verification badges, comment and import sections, and CSV/JSON export
  buttons. No external assets or telemetry.
- **Result folder automation** with archival of previous scans into
  `archive/<UTC timestamp>/` so nothing is ever overwritten.
- **Reports and exports**: `report.html`, `profile.json`, `scan_results.csv`
  (plus JSON/TXT export via CLI), per-category link files, `dorks.txt`,
  `public_comments.json` and `scan.log`.
- **Plugin system** loading `modules/*.py`, with a working `reddit_mentions`
  example.
- **Installers** for Kali/Debian and Termux, MIT license, GitHub Actions test
  workflow, 196 unit tests, documentation and a synthetic sample report.

### Security

- No Instagram authentication, session cookies or password handling.
- API keys are read from environment variables first and stored with `0600`
  permissions when written to `config/config.toml`.
- Reports never leave the machine; nothing is uploaded by default.
- ZIP exports are validated against path traversal and size limits.
- Usernames and filesystem paths are validated before use.

[1.0.0]: https://github.com/mrdineshpathro/InstaTrace/releases/tag/v1.0.0
