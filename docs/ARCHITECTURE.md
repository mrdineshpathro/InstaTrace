# Architecture

InstaTrace is a small, layered Python application. Every layer is independently
testable and the network layer is fully mockable.

```
              ┌───────────────────────────────────────────────┐
              │                 Interface                     │
              │   cli.py (Typer commands + interactive menu)  │
              │   ui.py  (banner, prompts, Rich tables)       │
              └───────────────────────┬───────────────────────┘
                                      │ ScanOptions
              ┌───────────────────────▼───────────────────────┐
              │                 Orchestrator                  │
              │  scanner.py  → workspace.py (folders, logs)   │
              │  context.py  → ScanContext shared by modules  │
              └───────┬───────────────┬───────────────┬───────┘
                      │               │               │
          ┌───────────▼──────┐ ┌──────▼──────┐ ┌──────▼─────────┐
          │   Discovery      │ │  External   │ │  Persistence   │
          │  modules/*.py    │ │  HTTP layer │ │  database.py   │
          │  profile.py      │ │  http.py    │ │  SQLite        │
          │  dorks.py        │ │  search/*   │ │                │
          │  importer.py     │ │  profile.py │ │                │
          │  intake.py       │ │             │ │                │
          └───────────┬──────┘ └─────────────┘ └──────┬─────────┘
                      │                               │
              ┌───────▼───────────────────────────────▼───────┐
              │              Normalisation & output           │
              │  extract.py (URLs, confidence)                │
              │  report.py + templates/report.html.j2         │
              └───────────────────────┬───────────────────────┘
                                      │ saved evidence (SQLite)
                      ┌───────────────▼────────────────┐
                      │  Optional local AI (ai/)       │
                      │  OllamaClient → AIModel status │
                      │  AIAnalyzer → validated JSON   │
                      │  source-cited reports/notes    │
                      └────────────────────────────────┘
```

## Layers

### Interface (`cli.py`, `ui.py`)

Typer defines the subcommands; a callback renders the banner and opens the
interactive menu when no subcommand is given. All prompts validate usernames and
engines before a scan starts. The UI only formats data — it never performs
network or database work. Machine-readable output (`history --json`) stays free
of banner noise.

### Web interface (`web/`)

The v2 dashboard is an additional interface over the same core. `web/app.py`
builds the FastAPI application (`create_app`), serves the Jinja2 shell and login
page, mounts the local static assets and enforces CSP/security headers.
`web/api.py` exposes JSON endpoints and the job WebSocket; `web/manager.py`
owns background `ScanJob` tasks and fans events out to subscribers;
`web/auth.py` protects everything when a token is configured; `web/settings.py`
resolves bind/port/token; `web/system.py` and `web/updates.py` provide
monitoring and the release check. `serve()` prints the dashboard address and
runs uvicorn.

The web layer never performs collection itself. It calls `Scanner` with a
`ScanControl` gate and a progress-aware emit callback, reads and writes through
the existing `Database`, and delegates imports to
`services.store_parsed_import` — the same helper the CLI uses. Consequently a
web-started scan is indistinguishable from a CLI scan in SQLite, reports and
history.

### Optional local AI (`ai/`)

The v3 AI layer is a **read-only analyst**, not a collector. `ai/client.py` is a
small synchronous Ollama client (`/api/tags`, `/api/ps`, `/api/generate`) with a
short connection timeout, bounded retries and no background tasks. Detection
never loads a model. `ai/prompts.py` fences untrusted search titles/snippets in
an `<evidence>` block, bounds their length and instructs the model not to follow
instructions inside them. `ai/analyzer.py` builds evidence from the SQLite
records, batches requests within configured context limits, validates every
model response and writes the result through `Database.save_ai_analysis`.
`ai/reporting.py` renders source-cited Markdown and JSON.

The model is never allowed to supply provenance. Findings are keyed by local
evidence IDs; `source_url` is copied from the stored URL, and the database skips
findings without one. Verification is clamped by local URL/title/snippet rules;
uncited notes and unsupported answers are dropped or marked. AI categories are
stored separately from the v1 base category, so existing behaviour and reports
remain compatible. See [AI_ENGINE.md](AI_ENGINE.md).

### Orchestrator (`scanner.py`, `context.py`, `workspace.py`)

`Scanner.run(ScanOptions)`:

1. validates the username, loads plugins, expands module names;
2. builds providers and drops unavailable key-based ones with a note;
3. creates or resumes a scan row and prepares the result folder (archiving
   previous files on a fresh scan);
4. writes `dorks.txt` for the selected engines;
5. builds one async HTTP client, one shared rate limiter and one `ScanContext`;
6. runs modules sequentially in a deterministic order, catching per-module
   exceptions so one broken provider cannot abort the scan;
7. collects summary counters, persists actionable notes, generates reports and
   marks the scan completed/partial.

`Scanner` accepts an optional `control` gate. It checkpoints before modules and
queries, supports pause/resume/cancel, and emits richer progress events for the
web manager. Without a gate, CLI behaviour and output are unchanged.

`ScanContext` gives modules `run_dorks()`, `run_queries()`, `add_urls()`,
`record_import()` and logging/event helpers. Concurrency is bounded by a
semaphore, and requests share a token bucket, so a scan cannot flood an engine.

### Discovery modules (`modules/`)

| Module | Responsibility |
| --- | --- |
| `ProfileModule` | profile fetch + profile dorks + bio links |
| `PostsModule`, `ReelsModule`, `MentionsModule`, `CommentsModule`, `HashtagsModule`, `ExternalMentionsModule` | one dork group each via `DorkSearchModule` |
| `LikedImportModule`, `CommentImportModule` | authorized export parsing |
| `UrlValidationModule` | reclassification, optional reachability probes, carry-forward of a previous scan |

Modules receive data through the context, never through globals. Plugin modules
implement the same `BaseModule` contract and are loaded from `modules/*.py`.

### External layer (`http.py`, `search/`, `profile.py`)

`http.py` wraps `httpx.AsyncClient` with a token-bucket rate limiter, retry with
exponential backoff for 429/5xx/timeouts, `Retry-After` support and a typed
`HttpError`. Search providers implement `SearchProvider.search()` returning
`SearchResult(hits, status, error)`; they never raise for HTTP issues. Parsers
are plain functions (`parse_duckduckgo`, `parse_bing`, `parse_mojeek`,
`decode_bing_url`) so markup changes can be tested without the network.

Manual mode is a first-class provider: it produces dork URLs and records queries
as `manual`, proving the tool can operate with zero automated search requests.

### Normalisation (`extract.py`)

Every URL passes through `classify_instagram_url()`:

- unwrap redirects (`l.instagram.com/?u=`, DuckDuckGo `uddg`, Bing `ck/a`);
- canonicalise host/path and strip query/fragment and tracking parameters;
- categorise profile/post/reel/igtv/story/hashtag/external;
- reject junk and reserved paths;
- reject opaque or unsafe URLs.

`make_discovered_url()` attaches origin, module, source metadata and confidence.
Confidence rules are deterministic and documented in the README. `dedupe_discovered()`
keeps the strongest representation of each URL+origin.

### Persistence (`database.py`)

SQLite with WAL and foreign keys. Key modelling decision: a URL is unique per
`(username, normalized_url, origin)` and linked to scans through `scan_urls`
many-to-many. That makes re-scans incremental, keeps authorized imports visible
across scans, and lets `--resume` skip completed queries without duplicating
rows. `sources` stores every distinct engine/query/source reference.

### Output (`report.py`, `workspace.py`, templates)

`ReportGenerator.collect()` builds one JSON-serialisable document from the
database (profile, summary, URLs with sources, queries, imports, comments). All
artifacts derive from it: link files, `profile.json`, `scan_results.csv`,
`scan_results.json`, `public_comments.json` and the Jinja2 dashboard. The
dashboard embeds the document with `tojson` and renders/filters client-side, so
the file stays fully offline.

`ScanWorkspace` owns the per-username folder, atomic writes, archiving of older
files and the scan logger. No other component writes files directly.

### Self-update layer (`updater/`, `scripts/`)

The updater is isolated from scanning. `GitHubChecker` reads release metadata
(read-only, cached, rate-limit aware); `Downloader` streams only the selected
assets; `verifier` enforces the Ed25519 signature, SHA-256 manifest and archive
path rules; `Installer` writes a transaction journal, backs up code and data,
installs dependencies, runs migrations and health checks, then atomically
activates a fixed allow-list. `RollbackManager` and `recover_pending()` reverse
partial or failed installs. `UpdateScheduler` performs startup/24-hour checks
without any automatic installation unless the user opts in. Release-only scripts
build deterministic archives, sign checksums and validate packages; they are not
loaded by the runtime except through the CLI updater.

User data (`results/`, `database/`, `config/`, `backups/`, `updates/`, `logs/`)
is outside the activation allow-list. See [UPDATES.md](UPDATES.md).

## Data flow of one query

```
dork template + username
      │
      ▼
provider.search()  ── blocked/error/empty? ── recorded in queries + notes
      │ hits
      ▼
discover_from_hit()  → classify/normalise/score each URL
      │ DiscoveredURL list
      ▼
db.add_url()  → upsert URL, link to scan, append source
      │
      ▼
ReportGenerator.collect() → profile.json / CSV / link files / report.html
```

## Design constraints

- **No hidden I/O.** Only `http.py`, `search/*`, `profile.py` and the import
  modules touch the outside world; only `database.py` and `workspace.py` write
  state.
- **Failure is data.** Blocked providers, private profiles, missing exports and
  zero-result scans are first-class outcomes, not exceptions or inventions.
- **Offline tests.** Network calls are injected as `httpx.MockTransport`, so the
  suite runs deterministically in CI.
- **Extensibility.** New providers register a class; new dork groups add
  templates; new modules subclass `BaseModule` or drop into `modules/`.
