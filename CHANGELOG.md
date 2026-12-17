# Changelog

All notable changes to InstaTrace are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [8.0.0] — 2026-12-17

[Full release notes](docs/releases/v8.0.0.md)

The **Instagram URL Discovery Tool** release. InstaTrace is now a lightweight,
TXT-only CLI focused on public URL discovery.

### Added

- Exact 13-item terminal menu from `[01]` through `[12]` plus `[00] Exit`.
- Strict Instagram URL parser for profiles, posts and Reels, with host allow-list,
  shortcode validation, tracking-parameter removal and canonical output.
- Eight TXT files per account, URL-only, one per line; confirmed links are merged
  uniquely into `all_instagram_links.txt`, unverified matches stay separate.
- Immediate crash-safe saving, per-category deduplication, a unique `all_instagram_links.txt` union and a `[10]` cleanup action.
- Key-free public search providers: DuckDuckGo HTML/Lite, Bing and Mojeek.
- Configurable depth, timeout, retries, per-provider rate limits, concurrency,
  provider selection and TLS/proxy settings in `config/config.json`.
- Authorized export import for liked and commented post links (JSON/HTML/ZIP),
  with traversal and size protections.
- Explicit terminal messages when public results or authorized-export results are
  unavailable; no fabricated links.
- Preserve-and-categorize migration for existing v7 `all_instagram_links.txt` files.

### Changed

- Version bumped to 8.0.0; startup banner now identifies the tool as
  “Instagram URL Discovery Tool” with the developer, GitHub, Instagram and
  support links.
- Install scripts rewritten for Kali/Debian and Termux, with no database setup.
- Updater health check and staged validation no longer depend on a database;
  installation preserves `results/` and `config/`.
- Release manifest no longer carries a database schema version.

### Removed

- Web dashboard, FastAPI/uvicorn/websockets stack and dashboard authentication.
- Local AI/Ollama analyzer, prompts, AI database tables and AI reports.
- SQLite database requirement, migrations and database backup coupling.
- HTML/JSON/CSV report generation, media downloading and plugin system.
- Rich/Typer/Jinja dependencies and third-party API-key search providers.

### Fixed

- Existing saved links are preserved when upgrading from v7; valid legacy
  `all_instagram_links.txt` entries are categorized into the new files.
- Release signing no longer blocks on a database migration step.

## [7.0.0] — 2026-12-17

[Full release notes](docs/releases/v7.0.0.md)

The **secure self-update system**. InstaTrace can now discover, verify, install,
restart and roll back signed GitHub releases. Automatic installation is opt-in
and every operation preserves local evidence, configuration and AI settings.

### Added

- **Updater package** (`updater/`): release checker, streaming downloader,
  Ed25519/SHA-256 verifier, secure extractor, transactional installer, backup
  manager, rollback manager, database migration runner, scheduler and manager.
- **Version detection** from the centralized `VERSION` file, semantic-version
  comparison, stable and beta channels, publication dates, changelog retrieval,
  asset selection, compatibility checks, 15-minute metadata cache, connectivity
  detection, GitHub error and rate-limit handling.
- **CLI update center**: `instatrace update --check`, `update`,
  `update --auto`, `--status`, `--history`, `--rollback`, `--channel stable|beta`,
  `--download`, `--restore-data` and `--yes`; interactive menu option 15.
- **Update settings** in `config/update.json`: auto-check, startup check, 24-hour
  interval, notify, auto-download, auto-install, stable-only/beta, ask before
  install, automatic backup, automatic rollback and retention.
- **Web Update center**: installed/latest versions, channel, release date,
  notes, download size, progress bar, Check/Download/Install/Restart/Rollback,
  editable settings, backup list, update history and a notification dot/banner.
- **Update API**: `/api/updates/check`, `center`, `progress`, `history`,
  `settings`, `download`, `install`, `rollback` and `restart` with confirmation
  requirements and scan-idle enforcement.
- **17-step secure workflow**: metadata → semver → compatibility → download →
  signature + SHA-256 → reject invalid → backup → database/config backup →
  path validation and extraction → dependency install → migrations → staged
  health checks → activation → activated health checks → restart marker →
  history → automatic restore on failure.
- **Transactional installs** with a journal written before each swap, a fixed
  activation allow-list, plugin merging, atomic renames and interrupted-update
  recovery at startup.
- **Backups and rollback** under `backups/<timestamp>-v<version>/` containing
  allow-listed code, a consistent SQLite copy, `config.toml` and `update.json`.
  Manual rollback is code-only by default; `--restore-data` restores data.
- **Release tooling** (`scripts/`): deterministic `tar.gz`/`zip` builder,
  `release-manifest.json`, `SHA256SUMS`, Ed25519 signer, release-note extractor,
  version drift check and install-package validator.
- **GitHub Actions** release workflow gated on authorized `v*` tags: tests,
  metadata validation, deterministic build, checksums, conditional signing,
  asset validation, generated notes and least-privilege publishing.
- **Documentation**: `docs/UPDATES.md`, `docs/RELEASING.md`,
  `docs/releases/v7.0.0.md`, README update center, troubleshooting and security
  sections.
- **Tests** covering successful updates, failed downloads, invalid signatures,
  corrupted packages, interrupted installs and recovery, migration failures,
  automatic rollback, concurrent-update locking, downgrade refusal and
  path-traversal archives.

### Security

- Release packages are rejected unless the detached Ed25519 signature over
  `SHA256SUMS` and the archive SHA-256 both verify against the publisher key.
- Release notes and repository metadata are treated as untrusted text; no shell
  command, path or URL from them is executed.
- No `sudo`, no silent privilege escalation, no `shell=True`.
- Auto-install defaults to **false**; enabling it requires clearing
  `ask_before_install` and explicit dashboard/CLI confirmation.
- Downgrades/reinstalls, concurrent updates and installs during active scans are
  refused.
- `results/`, `database/`, `config/`, API keys, AI model settings, research
  cases, reports, plugins and custom queries are never overwritten.

### Changed

- `instatrace --version` now reports the centralized version and cached update
  state.
- The dashboard **Version & updates** page keeps its system monitor and links,
  while update controls moved to the dedicated **Update center**.
- Runtime dependency added: `cryptography>=42` for Ed25519 verification and
  signing.
- Startup banner shows the installed version and update status, with the
  developer branding and support links preserved.

## [3.0.0] — 2026-12-17

[Full release notes](docs/releases/v3.0.0.md)

The **AI Intelligence Engine**. An optional local Ollama analyst reviews results
already saved by v1/v2. No cloud AI, no automatic model downloads, no background
inference and no new collection surface. Every v1 and v2 command, menu action,
report and database record is preserved.

### Added

- **Local AI engine** (`instatrace/ai/`): lightweight synchronous Ollama client,
  model detection, `AIModel` metadata, model unload and bounded HTTP timeouts.
- **Ollama availability detection** on dashboard load and through
  `GET /api/ai/status`; detection uses `/api/tags` and `/api/ps` only and never
  loads a model.
- **Installed model detection** with size, quantization, family, parameter count,
  loaded state, a 4 GB-VRAM friendliness flag and recommendations for
  `qwen2.5:3b`, `llama3.2:3b`, `phi3.5`, `gemma2:2b` and quantized Mistral 7B.
- **Dashboard AI engine view**: model picker, offline analysis, summary, findings,
  false-positive and duplicate flags, research notes, natural-language questions,
  dork suggestions and a Markdown report download.
- **Dedicated AI model settings page**: enable/disable AI, base URL, default model,
  timeout, keep-alive, context limit, output tokens, evidence budget, batch size,
  GPU layers, CPU threads, temperature and retries.
- **AI classification and review** of saved search results: category, verification,
  false-positive flag, confidence, reason and duplicate link.
- **Server-side verification clamping** so AI cannot upgrade a query-only
  association to `confirmed`; duplicate claims require a local URL/shortcode/title
  signal.
- **Deterministic and AI-assisted duplicate detection** across normalized URLs,
  shortcodes and exact titles, with model duplicate claims accepted only when a
  local content signal exists.
- **Scan summaries, research notes and source-based reports**: `ai_report.md`,
  `ai_findings.json`, `research_notes.md`, an AI section in `report.html`, and
  `GET /api/scans/{id}/ai/report`.
- **Natural-language questions** against saved local results with validated
  citations; answers without a cited source are marked unsupported.
- **Public-content dork suggestions** validated to contain the target username
  and reject login/private/credential-related queries.
- **Offline analysis** of any previous scan from the dashboard or
  `instatrace ai analyze`, plus `ai status/models/ask/dorks/report/unload` CLI
  commands.
- **SQLite schema v2** with `ai_analyses`, `ai_findings`, `ai_notes`, `ai_queries`
  and `ai_dork_suggestions` tables. Existing databases migrate automatically;
  base URL/category/verification records are not overwritten.
- **Prompt-injection defence**: untrusted evidence is control-character stripped,
  length-bounded and fenced; provenance comes from local records, never the model.
- **CPU/GPU controls** (`num_gpu`, `num_thread`) and memory guidance for 8 GB RAM
  / GTX 1650 4 GB, with a 2-minute default keep-alive and manual unload.
- **Documentation**: `docs/AI_ENGINE.md`, AI sections in README, usage,
  architecture, dashboard, troubleshooting and security docs.
- **Tests**: 15 offline AI tests covering detection, model metadata, source
  validation, local-only endpoint enforcement, false-positive/duplicate clamps,
  partial-failure recovery, prompt fencing, memory budgets, questions, dork
  validation, reports, configuration, API routes and the menu entry.

### Changed

- Version is **3.0.0**; SQLite schema version is **2**.
- `report.py` includes an optional AI section and writes source-cited AI artifacts
  when an analysis exists.
- `/api/scans/{id}/results` attaches the latest AI verdict, and `/api/settings`
  exposes and updates an `ai` section.
- Download/bundle/export support now includes `.md`.

### Preserved

- All v1 CLI commands, exit codes and menu options 1–12; v2 menu option 13,
  v3 option 14 and every dashboard route.
- Search providers, dorks, modules, imports, plugins, URL normalization,
  verification levels, reports, archive layout, authentication, CSP and
  developer branding.
- AI is optional and explicit: the default configuration does not load a model,
  and disabling `ai.enabled` blocks all AI requests.

[3.0.0]: https://github.com/mrdineshpathro/InstaTrace/releases/tag/v3.0.0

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
