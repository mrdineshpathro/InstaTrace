<div align="center">

# 🕵️ InstaTrace OSINT

### See only what the public can see.

**A local-first public Instagram intelligence toolkit — CLI + live web dashboard.**

[![Version](https://img.shields.io/badge/version-2.0.0-22d3ee?style=flat-square)](https://github.com/mrdineshpathro/InstaTrace/releases)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Tests](https://img.shields.io/badge/tests-211%20passed-brightgreen?style=flat-square)](tests/)
[![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/Kali%20%7C%20Termux-ready-8b5cf6?style=flat-square)](docs/TROUBLESHOOTING.md)

[🚀 Quick start](#quick-start) · [🌐 Web dashboard](#the-live-web-dashboard) · [📖 Usage guide](docs/USAGE.md) · [🔌 API map](#web-api-map) · [🛡️ Security](SECURITY.md) · [💖 Support](https://buymeacoffee.com/mrdineshpathro)

</div>

---

> **InstaTrace** accepts an Instagram username, generates search-engine dorks,
> discovers publicly indexed Instagram URLs (profiles, posts, Reels, mentions,
> comment snippets, hashtags), extracts and validates every URL, and stores the
> result in SQLite plus a self-contained HTML report, CSV, JSON and plain-text
> link lists.
>
> **Version 2.0** adds a **live local dashboard** at `http://127.0.0.1:8080`
> with WebSocket progress, pause/resume/cancel, an evidence browser, authorized
> import upload, settings, system monitoring and update checks — all on top of
> the same scanner, database and reports. Nothing from v1 was removed.

<table>
<tr>
<td width="50%" valign="top">

### 🎯 Built for
- Authorized security research
- Self-auditing your own footprint
- Brand protection & public exposure reviews
- OSINT education and reproducible labs

</td>
<td width="50%" valign="top">

### 🛡️ Not built for
- Logging in to Instagram or scraping private data
- Bypassing CAPTCHAs, rate limits or access controls
- Collecting another person's likes/comments
- Harassment, doxxing or unauthorized profiling

</td>
</tr>
</table>

```
 ___ _   _ ____ _____  _  _____ ____      _    ____ _____
|_ _| \ | / ___|_   _|/ \|_   _|  _ \    / \  / ___| ____|
 | ||  \| \___ \ | | / _ \ | | | |_) |  / _ \| |   |  _|
 | || |\  |___) || |/ ___ \| | |  _ <  / ___ \ |___| |___ 
|___|_| \_|____/ |_/_/   \_\_| |_| \_\/_/   \_\____|_____|
```

<div align="center">

**v2.0.0** · Developer **[Dinesh Pathro](https://github.com/mrdineshpathro)** · [GitHub](https://github.com/mrdineshpathro) · [Instagram](https://www.instagram.com/mr_dineshpatro) · [Buy me a coffee](https://buymeacoffee.com/mrdineshpathro)

</div>

> [!IMPORTANT]
> **Public or explicitly authorized data only.** InstaTrace never asks for an
> Instagram password, cookie or 2FA code, never reads private profiles, and
> never solves or evades a CAPTCHA. You are responsible for authorization,
> legality and minimization.

<a id="whats-new-in-20"></a>

## ✨ What's new in 2.0

| | Upgrade | What it means |
| --- | --- | --- |
| 🌐 | **Live web dashboard** | FastAPI UI at `127.0.0.1:8080`, responsive dark/light themes, zero CDN assets |
| ⚡ | **Real-time progress** | WebSocket events for stages, queries, URLs, reports and terminal state, with polling fallback |
| ⏯️ | **Scan control** | Pause, resume and cancel background scans; paused work is persisted and resumable |
| 🔎 | **Evidence browser** | Search, facets, sorting, pagination, clickable sources, confidence badges and duplicate metrics |
| 📥 | **Downloads** | Individual artifacts, complete ZIP bundles, and HTML/JSON/CSV/TXT exports |
| 📤 | **Authorized imports** | Upload your own `.zip`/`.json`/`.html` export through the browser |
| ⚙️ | **Operations** | Settings editor, API-key masking, `/proc` system monitor, version page and update check |
| 🔐 | **Remote access control** | Localhost by default; non-loopback binds require a generated token |

<details>
<summary><b>📦 Everything from v1 is still here</b> — CLI commands, 12 original menu actions, providers, dorks, imports, plugins, SQLite history, resumable scans and offline reports.</summary>

See the [feature tour](#feature-tour), [command reference](#command-reference) and [CHANGELOG](CHANGELOG.md) for the full compatibility list.

</details>

## 🧭 Table of contents

- [✨ What's new in 2.0](#whats-new-in-20)
- [🌟 Feature tour](#feature-tour)
- [🧭 How it works](#how-it-works)
- [🧰 Requirements](#requirements)
- [📦 Installation](#installation)
  - [🐉 Kali Linux / Debian / Ubuntu](#kali-linux--debian--ubuntu)
  - [📱 Termux (Android)](#termux-android)
  - [🐍 Manual / virtualenv](#manual--virtualenv)
- [🚀 Quick start](#quick-start)
  - [🌐 Live web dashboard](#live-web-dashboard)
  - [🎛️ Interactive menu](#interactive-menu)
  - [⌨️ CLI mode](#cli-mode)
- [🧩 Modules](#modules)
- [🔍 Generated dorks](#generated-dorks)
- [🛰️ Search providers](#search-providers)
  - [🔑 API keys](#api-keys)
  - [🚧 When an engine blocks you](#when-an-engine-blocks-you)
  - [🖐️ Manual mode](#manual-mode)
- [📤 Authorized likes and comments history](#authorized-likes-and-comments-history)
- [🗂️ Output layout](#output-layout)
- [📄 The offline HTML report](#the-offline-html-report)
- [🌐 The live web dashboard](#the-live-web-dashboard)
- [🔌 Web API map](#web-api-map)
- [🎯 Confidence and verification](#confidence-and-verification)
- [🗄️ Database and resuming scans](#database-and-resuming-scans)
- [⚙️ Configuration](#configuration)
- [🧩 Plugins](#plugins)
- [⌨️ Command reference](#command-reference)
- [🚦 Exit codes](#exit-codes)
- [🔐 Security model](#security-model)
- [🧪 Development and testing](#development-and-testing)
- [🏗️ Project structure](#project-structure)
- [🩺 Troubleshooting](#troubleshooting)
- [❓ FAQ](#faq)
- [🤝 Contributing](#contributing)
- [⚖️ Legal and ethical use](#legal-and-ethical-use)
- [💖 Support](#support)
- [📜 License](#license)

<a id="feature-tour"></a>

## 🌟 Feature tour

| Capability | What InstaTrace does |
| :--- | :--- |
| 👤 Profile discovery | Public bio, display name, follower/following/post counts, business category, bio links, avatar — via Instagram's public web profile JSON with an Open Graph HTML fallback |
| 🪄 Dork generation | 22 Google-style queries per username, grouped by module, rendered for every configured engine |
| 🎬 Post & Reel discovery | Extracts `/p/`, `/reel/`, `/tv/` URLs from search results and snippets, de-duplicated and categorised |
| 🏷️ Mentions & tags | Finds public pages where the handle is mentioned, tagged or credited |
| 💬 Indexed comments | Records public search snippets that associate the handle with comment pages, explicitly labelled unverified |
| 📤 Authorized imports | Parses your own Instagram JSON/HTML/ZIP export into liked-post, commented-post, comment-text and timestamp records |
| 🧬 URL engine | Normalisation, tracking-parameter stripping, deduplication, validation, confidence scoring, confirmed/probable/unverified split |
| 🗄️ Storage | SQLite scan history, URLs, sources, queries, imports and comment records; resumable scans |
| 📄 Reporting | Offline dark-theme HTML dashboard, CSV, JSON, TXT and per-category link files |
| 🌐 Live web dashboard | FastAPI UI on `127.0.0.1:8080`, responsive dark/light themes, no CDN or inline script |
| ⚡ Live progress | WebSocket events for stages, queries, URLs, reports and terminal state, with polling fallback |
| ⏯️ Scan control | Start, pause, resume and cancel background scans; paused scans survive a restart |
| 🔎 Evidence browser | Search, facets, sorting, pagination, duplicate metrics, clickable source URLs and verification badges |
| 📥 Downloads | Individual artifacts, complete ZIP bundle, and HTML/JSON/CSV/TXT exports |
| ⚙️ Operations | Settings editor, API-key masking, `/proc`-based system monitor, version page and GitHub update check |
| 🔐 Access control | Localhost by default; a generated token is mandatory for any non-loopback bind |
| 🛡️ Safety | Read-only, rate-limited, no telemetry, private local reports, no Instagram credentials |

<a id="how-it-works"></a>

## 🧭 How it works

```mermaid
flowchart LR
    U["👤 Username / dork"] --> S["🧠 Scanner + modules"]
    P["🔎 Public search providers<br/>DuckDuckGo · Bing · Mojeek · Google CSE · Brave · SerpAPI · manual"] --> S
    S --> N["🧬 Normalise, de-duplicate,<br/>classify & score"]
    N --> D[("🗄️ SQLite<br/>scans · URLs · sources · queries")]
    N --> R["📄 HTML · CSV · JSON · TXT<br/>+ per-category link files"]
    S --> W["⚡ WebSocket progress"]
    W --> UI["🌐 Local FastAPI dashboard"]
    D --> UI
    R --> UI
    C["⌨️ Typer CLI + Rich menu"] --> S
```

Every interface uses the same deterministic pipeline. The dashboard does not
re-implement collection or storage; it starts the existing `Scanner` in a
background task, streams its events, and reads the same SQLite records and
reports. That is why CLI scans appear instantly in web history and vice versa.

<a id="requirements"></a>

## 🧰 Requirements

- Python **3.10+**
- Linux (Kali, Debian, Ubuntu, Arch) or Termux on Android
- Outbound HTTPS access to the selected search engines (optional API keys)
- No browser automation, no Instagram credentials, no paid service required

Runtime dependencies are listed in [`requirements.txt`](requirements.txt):
`httpx`, `beautifulsoup4`, `rich`, `typer`, `jinja2`, `fastapi`, `uvicorn`,
`websockets`, `python-multipart` (plus `tomli` on Python 3.10). No database
server, Node.js, browser automation or cloud service is required.

<a id="installation"></a>

## 📦 Installation

<a id="kali-linux--debian--ubuntu"></a>

### 🐉 Kali Linux / Debian / Ubuntu

```bash
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace
chmod +x install.sh
./install.sh              # venv + `instatrace` launcher in /usr/local/bin
# or
./install.sh --user       # launcher in ~/.local/bin (no sudo)
```

The installer creates a virtual environment, installs dependencies, installs the
package in editable mode, creates `results/`, `database/` and
`config/config.toml`, and links the `instatrace` command.

<a id="termux-android"></a>

### 📱 Termux (Android)

```bash
pkg install git
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace
bash install-termux.sh
```

The Termux installer installs `python`, `git` and `tzdata`, builds the virtual
environment, installs the CLI into `$PREFIX/bin` and prints how to open reports.
Run `termux-setup-storage` if you want to copy `report.html` to shared storage
and open it in a mobile browser.

<a id="manual--virtualenv"></a>

### 🐍 Manual / virtualenv

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -e .            # provides the `instatrace` command
# or run directly:
python3 main.py --help
```

<a id="quick-start"></a>

## 🚀 Quick start

<a id="live-web-dashboard"></a>

### 🌐 Live web dashboard

```bash
instatrace web                 # prints http://127.0.0.1:8080 and serves it
instatrace web --open          # open the browser too
```

The dashboard binds to localhost by default. For deliberate remote access:

```bash
instatrace web --host 0.0.0.0
# A random access token is generated, printed once and saved as web.token.
```

Enter a username, choose modules/engines/depth, and start a scan. Progress
streams over a WebSocket; pause, resume, cancel, filter and download from the
same page. Full guide: [`docs/WEB_DASHBOARD.md`](docs/WEB_DASHBOARD.md).

<a id="interactive-menu"></a>

### 🎛️ Interactive menu

```bash
instatrace
```

```
 1  Public profile discovery
 2  Instagram dork search
 3  Public post discovery
 4  Public Reel discovery
 5  Public mentions and tagged content
 6  Publicly indexed comment discovery
 7  Authorized liked-post history import
 8  Authorized comment history import
 9  Extract and validate URLs
10  Run all supported modules
11  View saved reports
12  Exit
13  Launch the web dashboard
```

Every scan prompts for the username, search engine(s), depth, output format and
output directory. Depth maps to results per query: `quick` 10, `standard` 20,
`deep` 30, `max` 50.

<a id="cli-mode"></a>

### ⌨️ CLI mode

```bash
instatrace scan --username example
instatrace scan --username example --module posts
instatrace scan --username example --module mentions --engine duckduckgo,bing
instatrace scan --username example --module all --depth deep --format html,csv
instatrace scan --username example --resume          # continue an interrupted scan
instatrace dorks --username example                  # just print/save the dorks
instatrace import --file instagram-export.zip        # authorized own-export import
instatrace history                                   # scan history table
instatrace report --username example --open          # re-render the dashboard
instatrace export --username example --format csv
instatrace extract --username example --file saved_results.html
instatrace validate --username example --check-links
instatrace providers                                 # show provider readiness
```

If `--username` is omitted on a terminal, InstaTrace prompts for it. Usernames
may be supplied as `example`, `@example` or a full profile URL.

<a id="modules"></a>

## 🧩 Modules

| Module | Offline | Description |
| --- | --- | --- |
| `profile` | no | Public profile metadata + profile-focused dorks |
| `posts` | no | Publicly indexed `/p/` posts |
| `reels` | no | Publicly indexed `/reel/` videos |
| `mentions` | no | Public mentions, tags and credits |
| `comments` | no | Public snippets that mention comments (never a full history) |
| `hashtags` | no | Public hashtag pages associated with the handle |
| `external` | no | Non-Instagram pages that publicly mention the handle |
| `liked` | **yes** | Authorized export: liked post/Reel URLs |
| `comment_import` | **yes** | Authorized export: commented posts, comment text, timestamps |
| `urls` | mostly | Re-validate/categorise stored URLs, optionally probe reachability |
| `dorks` | no | Every search-backed module (profile + posts + reels + mentions + comments + hashtags + external) |
| `all` | mixed | Everything above in a deterministic order |

Select modules with repeated or comma-separated `--module` values:
`-m posts -m reels`, `-m posts,reels`, `-m dorks`, `-m all`.

<a id="generated-dorks"></a>

## 🔍 Generated dorks

InstaTrace renders these templates (plus a few variants) for the supplied
username:

```
site:instagram.com "USERNAME"
site:instagram.com/USERNAME/
site:instagram.com "USERNAME" "instagram photos"
"USERNAME" instagram profile
site:instagram.com/p/ "@USERNAME"
site:instagram.com/p/ "USERNAME"
site:instagram.com "USERNAME" "post"
"instagram.com/p/" "USERNAME"
site:instagram.com/reel/ "@USERNAME"
site:instagram.com/reel/ "USERNAME"
site:instagram.com/reels/ "USERNAME"
site:instagram.com "USERNAME" "mentioned"
site:instagram.com "USERNAME" "tagged"
site:instagram.com "@USERNAME" -inurl:/USERNAME/
site:instagram.com "USERNAME" "in this photo"
site:instagram.com "USERNAME" "comment"
site:instagram.com/p/ "@USERNAME" "comment"
site:instagram.com "USERNAME" "comments"
site:instagram.com/explore/tags/ "USERNAME"
site:instagram.com "USERNAME" hashtag
"USERNAME" "instagram" -site:instagram.com
"USERNAME" "@USERNAME" -site:instagram.com
```

`dorks.txt` in every result folder contains the queries **and** ready-to-open
engine URLs for each selected provider. Use them manually in a browser, or feed
a saved results page back with `instatrace extract`.

<a id="search-providers"></a>

## 🛰️ Search providers

| Provider | Key required | Notes |
| --- | --- | --- |
| `duckduckgo` | no | HTML endpoint with automatic lite-endpoint fallback |
| `bing` | no | HTML results, decodes Bing redirect wrappers |
| `mojeek` | no | Independent index, useful when others block |
| `google` | **yes** | Programmable Search JSON API (`key` + `cx`) |
| `brave` | **yes** | Brave Search API subscription token |
| `serpapi` | **yes** | SerpAPI Google results |
| `manual` | no | Generates dork URLs only; zero automated search requests |

InstaTrace never solves CAPTCHAs, rotates proxies to evade blocks, or reuses
cookies. When a provider returns a challenge, the query is recorded as
`blocked`, the scan continues, and the HTML report and `scan.log` explain what
happened.

<a id="api-keys"></a>

### 🔑 API keys

Environment variables take priority over the config file:

```bash
export INSTATRACE_GOOGLE_API_KEY="your-key"
export INSTATRACE_GOOGLE_CX="your-cx-id"
export INSTATRACE_BRAVE_API_KEY="your-key"
export INSTATRACE_SERPAPI_KEY="your-key"
instatrace providers          # verify readiness
```

Alternatively edit `config/config.toml`:

```toml
[api_keys]
google_api_key = ""
google_cx = ""
brave_api_key = ""
serpapi_key = ""
```

`instatrace config --init` writes this file with `0600` permissions. Keys are
never written to reports and are masked by `instatrace config --show`.

<a id="when-an-engine-blocks-you"></a>

### 🚧 When an engine blocks you

1. Add an API key for Google, Brave or SerpAPI (most reliable).
2. Switch engines: `--engine mojeek` or `--engine bing`.
3. Lower the request rate in `config/config.toml` (`rate_limit = 0.5`).
4. Wait and retry; use `--resume` to keep earlier progress.
5. Use `--engine manual`, open the generated dork URLs yourself, then import
   the URLs with `instatrace extract`.

<a id="manual-mode"></a>

### 🖐️ Manual mode

```bash
instatrace scan --username example --engine manual -m dorks
```

This performs no search-engine requests. It saves `dorks.txt`, prints the
ready-to-open URLs, and the dashboard shows the queries as `manual`. You can
then:

```bash
instatrace extract --username example --text "https://www.instagram.com/p/ABC123/"
instatrace extract --username example --file ~/Downloads/results.html
```

<a id="authorized-likes-and-comments-history"></a>

## 📤 Authorized likes and comments history

A complete likes/comments history exists **only** in the account owner's own
export. No search engine can provide another account's interactions. InstaTrace
therefore ships an export parser instead of pretending otherwise.

1. In Instagram: **Settings → Your activity → Download your information**.
2. Choose **JSON** (recommended) or HTML, include **Likes** and **Comments**.
3. Download the ZIP, then run:

```bash
instatrace import --file instagram-cyber_owl_demo-2026-01-01.zip
# or specify the account explicitly if the filename has no handle:
instatrace import --file export.zip --username example
# likes only / comments only:
instatrace import --file export.zip --username example --kind likes
```

Supported inputs: `.zip` archives, individual `.json`/`.html` files, or an
extracted folder. Outputs:

- `liked_post_links.txt` — liked posts and Reels, one URL per line
- `commented_post_links.txt` — commented posts (unique URLs)
- `public_comments.json` — full comment records with text and timestamps
- updated `report.html`, `profile.json` and `scan_results.csv`

Imports are attached to the latest scan for that username (or a new
import-only scan when none exists), and the report is regenerated without
archiving your existing results.

<a id="output-layout"></a>

## 🗂️ Output layout

```
InstaTrace/
├── results/
│   └── USERNAME/
│       ├── profile.json           # tool + scan + profile + counts summary
│       ├── profile_links.txt      # profile + bio Instagram URLs
│       ├── post_links.txt         # public post URLs
│       ├── reel_links.txt         # public Reel URLs
│       ├── liked_post_links.txt   # authorized export: liked URLs
│       ├── commented_post_links.txt
│       ├── public_mentions.txt
│       ├── public_comments.json   # authorized comments + indexed snippets
│       ├── external_links.txt     # bio links and off-platform mentions
│       ├── hashtags.txt
│       ├── dorks.txt              # queries + ready-to-open engine URLs
│       ├── all_links.txt
│       ├── scan_results.csv
│       ├── scan_results.json      # when --format includes json
│       ├── report.html            # offline dashboard
│       ├── scan.log
│       └── archive/               # previous scans, timestamped
├── modules/                       # optional drop-in plugins
├── config/
├── database/
├── tests/
├── main.py
├── install.sh
├── install-termux.sh
├── requirements.txt
├── README.md
├── LICENSE
└── .gitignore
```

Previous scans are moved to `results/USERNAME/archive/<UTC timestamp>/` before a
new scan writes its files, so earlier evidence is never overwritten.

<a id="the-offline-html-report"></a>

## 📄 The offline HTML report

`report.html` is fully offline and self-contained — no CDN, fonts, analytics or
network calls.

- Scan summary, verification counters and query statistics
- Profile card with public bio, counters, business category and bio links
- Sortable, searchable URL table with category chips and verification/origin
  filters
- Clickable source links (engine + source URL + query) for every result
- Confidence bars per result and clear `confirmed` / `probable` / `unverified` badges
- Comment records section differentiating authorized imports from indexed snippets
- Authorized-import summary
- Export buttons (CSV/JSON built in the browser) and keyboard `/` search
- Responsive layout for Termux/mobile screens
- Synthetic-demo banner when the scan notes mark the data as demo

Open it with `instatrace report --username example --open`, or copy the file to
any device.

A complete fictional example lives in
[`examples/sample_report/report.html`](examples/sample_report/report.html).

<a id="the-live-web-dashboard"></a>

## 🌐 The live web dashboard

`instatrace web` serves a same-origin FastAPI dashboard at
`http://127.0.0.1:8080`. It runs the existing scanner in a background asyncio
task and exposes it through JSON endpoints plus `WS /api/ws/jobs/{job_id}`.

- Real-time stage/query/URL/report events with snapshot replay and polling
  fallback
- Start, pause, resume and cancel; only one managed job per username at a time
- Search and faceted filters (category, verification, origin, module, status),
  sorting, pagination and duplicate-reference metrics
- Clickable public URLs and every recorded source (engine, query, source URL)
- Individual artifact downloads, ZIP bundles and HTML/JSON/CSV/TXT exports
- Authorized likes/comments upload using the same parser and persistence service
  as the CLI
- Settings (rate limit, concurrency, timeouts, providers, API keys, token),
  system resource monitor, version page and manual GitHub release check
- Dark and light responsive themes; external CSS/JS only, strict CSP

The dashboard is localhost-only by default. Binding to a non-loopback interface
forces token authentication (`Authorization: Bearer`, `X-InstaTrace-Token`,
`?token=` or the `/login` page). See
[`docs/WEB_DASHBOARD.md`](docs/WEB_DASHBOARD.md) for the API map, security model
and troubleshooting.

### 🖥️ Dashboard at a glance

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│  ◈ INSTATRACE OSINT   v2.0.0                         CPU 12%  RAM 41%  DISK 58% │
├──────────────┬───────────────────────────────────────────────────────────────┤
│  ◈ Overview   │  New discovery scan                    ● LIVE                 │
│  ⌁ Results  5 │  @ cyber_owl_demo   [profile] [posts] [reels] [mentions]      │
│  ▤ History    │  engines: [manual] [duckduckgo] [bing]  depth: [standard]     │
│  ⌕ Queries    │  ▶ Start scan   ✦ Preview dorks                               │
│  ❝ Comments   ├───────────────────────────────────────────────────────────────┤
│  ⚙ Settings   │  ACTIVE SCAN  @cyber_owl_demo        RUNNING   00:42          │
│  ⓘ Version    │  [██████████████░░░░░░░░░░] 58%   23 / 40 queries   17 URLs   │
│               │  module: posts · querying public indexes…                      │
│               │  ✓ Connector ready  →  4 hits, 2 new URLs                      │
├──────────────┴───────────────────────────────────────────────────────────────┤
│  5 URLs · 3 confirmed · 2 unverified    [Files] [Download all] [HTML][JSON][CSV][TXT] │
└──────────────────────────────────────────────────────────────────────────────┘
```

The real dashboard adds a live event log, search/filter facets, sortable tables,
source attribution, import upload, settings and a system/version view. See
[`docs/WEB_DASHBOARD.md`](docs/WEB_DASHBOARD.md) for the complete tour.

<a id="web-api-map"></a>

## 🔌 Web API map

The dashboard is also an API. All routes are same-origin and protected by the
dashboard token when authentication is enabled. Interactive docs live at
`/api/docs`; the schema is `/api/openapi.json`.

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/bootstrap` | App metadata, providers, modules, recent scans and system snapshot |
| `POST` | `/api/scans` | Start a scan (`username`, `modules`, `engines`, `depth`, `formats`) |
| `GET` | `/api/scans/{id}/results` | Search, filter, sort and paginate evidence |
| `GET` | `/api/scans/{id}/queries` / `comments` / `files` | Query log, comment records, artifacts |
| `GET` | `/api/scans/{id}/export/{fmt}` | Download `html`, `json`, `csv` or `txt` |
| `GET` | `/api/scans/{id}/download/{artifact}` | Download one report artifact |
| `GET` | `/api/scans/{id}/bundle` | ZIP of all artifacts plus a fresh JSON export |
| `POST` | `/api/scans/{id}/pause` / `resume` / `cancel` | Control a managed scan |
| `POST` | `/api/imports` | Upload an authorized likes/comments export |
| `GET` / `PUT` | `/api/settings` | Read/update rate limits, providers, keys and token |
| `GET` | `/api/system` / `version` / `updates/check` | Monitoring, build info and release check |
| `WS` | `/api/ws/jobs/{job_id}` | Snapshot + live progress events |

Full parameters, status codes and examples: [`docs/WEB_DASHBOARD.md#api-map`](docs/WEB_DASHBOARD.md#api-map).

<a id="confidence-and-verification"></a>

## 🎯 Confidence and verification

| Verdict | When | Score |
| --- | --- | --- |
| `confirmed` | Handle appears in the Instagram URL path (`instagram.com/USERNAME/...`), the profile was resolved directly, or the URL came from the owner's authorized export | 1.0 |
| `probable` | Handle appears in the result title/snippet but not in the URL path | 0.6 |
| `unverified` | Neither; the result is only associated by the query | 0.2 |

External (non-Instagram) matches are capped at 0.5 and never labelled
`confirmed`. Unverified rows are **leads**, not facts. Snippets that mention
comments are search-engine excerpts, not verified comment text; only the
authorized export produces confirmed comment records. Missing data is never
invented — a private profile is labelled private, a deleted post is labelled
unavailable.

<a id="database-and-resuming-scans"></a>

## 🗄️ Database and resuming scans

SQLite stores `scans`, `urls`, `scan_urls`, `sources`, `queries`, `imports`,
`imported_comments` and `profiles` (see `instatrace/database.py`). Each URL is
unique per username+origin, sources are de-duplicated, and every scan is linked
to the URLs it saw.

```bash
instatrace history                    # recent scans
instatrace history --json             # machine-readable
instatrace scan --username example --resume
```

If a scan is interrupted (Ctrl+C, dropped connection, device reboot), the next
`--resume` run continues the same scan: completed queries are skipped, already
stored URLs are kept, and the report is rewritten from the database.

<a id="configuration"></a>

## ⚙️ Configuration

`instatrace config --init` creates `config/config.toml` (mode `0600`):

```toml
[general]
output_dir = "results"
request_timeout = 20.0
max_retries = 3
rate_limit = 1.5        # HTTP requests per second, global politeness limit
concurrency = 2         # parallel requests per host
verify_tls = true
open_reports = false
proxy = ""              # e.g. socks5://127.0.0.1:9050 (your own decision)

[database]
path = "database/instatrace.db"

[search]
providers = ["duckduckgo", "bing", "mojeek"]
default_depth = "standard"

[api_keys]
google_api_key = ""
google_cx = ""
brave_api_key = ""
serpapi_key = ""

[web]
host = "127.0.0.1"      # non-loopback binds require a token
port = 8080
token = ""              # generated and saved for remote binds
open_browser = false
```

Environment overrides: `INSTATRACE_HOME`, `INSTATRACE_CONFIG`,
`INSTATRACE_OUTPUT_DIR`, `INSTATRACE_DB`, `INSTATRACE_PROVIDERS`,
`INSTATRACE_DEPTH`, `INSTATRACE_PROXY`, `INSTATRACE_WEB_HOST`,
`INSTATRACE_WEB_PORT`, `INSTATRACE_WEB_TOKEN`,
`INSTATRACE_WEB_OPEN_BROWSER`, plus the four API-key variables above.

Inspect or update one value without editing files by hand:

```bash
instatrace config --show
instatrace config --set search.default_depth=deep
instatrace config --set general.rate_limit=0.5
```

<a id="plugins"></a>

## 🧩 Plugins

Drop a Python file into `modules/` that exports `MODULE` (a `BaseModule`
instance or subclass) or `MODULES`. It becomes selectable as
`--module <name>` and appears in `--module all`.

```python
from instatrace.context import ModuleOutcome, ScanContext
from instatrace.modules.base import BaseModule


class MyModule(BaseModule):
    name = "my_module"
    label = "My custom discovery"

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        outcome = await ctx.run_queries(
            self.name,
            ['site:example.com "{u}"'.format(u=ctx.username)],
        )
        return ctx.finish_outcome(outcome)


MODULE = MyModule()
```

A working example ships as [`modules/reddit_mentions.py`](modules/reddit_mentions.py).
Plugins are local Python and execute with your permissions — only install ones
you trust.

<a id="command-reference"></a>

## ⌨️ Command reference

| Command | Purpose |
| --- | --- |
| `instatrace` | Interactive 13-option menu |
| `instatrace menu` | Same menu |
| `instatrace web [--host H] [--port P] [--token T] [--open]` | Launch the live dashboard (address printed) |
| `instatrace scan -u USER [-m MODULE] [-e ENGINE] [-d DEPTH] [-f FORMAT] [-o DIR] [--resume] [--check-links] [--open] [--import-file FILE]` | Run a scan |
| `instatrace dorks -u USER [-m MODULE] [-e ENGINE] [--open-links]` | Generate and save dorks |
| `instatrace import --file PATH [-u USER] [--kind both\|likes\|comments]` | Parse an authorized export |
| `instatrace history [-u USER] [-n LIMIT] [--json]` | Show scan history |
| `instatrace report [-u USER] [--scan-id ID] [-f FORMAT] [--open]` | Re-render reports |
| `instatrace export [-u USER] [--scan-id ID] -f csv\|json\|html\|txt [-O FILE]` | Export collected URLs |
| `instatrace validate -u USER [--check-links]` | Re-validate stored URLs |
| `instatrace extract -u USER (--file PATH \| --text URLS)` | Add manually supplied URLs |
| `instatrace providers` | Provider readiness table |
| `instatrace config [--init] [--show] [--set section.key=value] [--path FILE]` | Manage configuration |
| `instatrace --version` | Version and links |

Global help: `instatrace --help`, and `instatrace <command> --help` for options.

<a id="exit-codes"></a>

## 🚦 Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Runtime failure (scan error, unknown module at scan time, unreadable export, report failure) |
| `2` | Invalid input (username, output format, missing scan, missing file) |
| `130` | Interrupted by Ctrl+C (resume with `--resume`) |

<a id="security-model"></a>

## 🔐 Security model

- **Read-only collection.** No Instagram password, cookie or login flow is ever
  requested. The dashboard's own access token protects remote access; it is not
  an Instagram credential.
- **Public or authorized data only.** Private profiles, deleted posts and
  login-walled content are reported as such, never guessed.
- **No CAPTCHA solving or evasion.** Providers that block automated access are
  recorded as blocked; the manual engine exists for a reason.
- **Local by default.** The dashboard binds to `127.0.0.1:8080`; reports are
  written to disk and never uploaded. Non-loopback binds require a generated or
  supplied token. There is no telemetry, no analytics and no automatic update.
- **Private key handling.** Keys come from env vars first; config files are
  written `0600` and displayed masked.
- **Safe file handling.** Usernames and path components are validated, files
  are written atomically, previous scans are archived rather than overwritten,
  and ZIP exports are checked for traversal and size limits.
- **Rate limited.** Global token bucket, configurable concurrency and retry with
  exponential backoff.

Read [`docs/ETHICS.md`](docs/ETHICS.md) and [`SECURITY.md`](SECURITY.md) before
using InstaTrace in a professional engagement.

<a id="development-and-testing"></a>

## 🧪 Development and testing

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
pytest -q
ruff check .
```

| Check | Command | Status |
| :--- | :--- | :---: |
| Lint | `ruff check .` | ✅ clean |
| Tests | `pytest -q` | ✅ 211 passed |
| JS syntax | `node --check instatrace/web/static/app.js` | ✅ clean |
| Package build | `python -m build` | ✅ wheel + sdist |
| Web smoke | `instatrace web --help` + TestClient | ✅ dashboard shell + assets |

The test suite is fully offline: HTTP is mocked with
`httpx.MockTransport`, fixtures cover search HTML, profile JSON/HTML and sample
exports, and a fake provider exercises the whole scan pipeline including
reports, resume and imports. GitHub Actions runs lint + tests on Python
3.10–3.13.

Regenerate the synthetic example report any time:

```bash
python3 scripts/make_sample_report.py
```

<a id="project-structure"></a>

## 🏗️ Project structure

```
instatrace/
├── cli.py            # Typer commands + interactive menu
├── ui.py             # banner, prompts, Rich tables
├── scanner.py        # orchestration, reporting, notes
├── context.py        # ScanOptions/ScanContext shared by modules
├── modules/          # profile, dorks, imports, URL validation
├── search/           # provider interface + implementations + parsers
├── dorks.py          # dork templates and rendering
├── extract.py        # URL classification/normalisation/confidence
├── profile.py        # public profile discovery
├── importer.py       # authorized JSON/HTML/ZIP export parser
├── intake.py         # manual URL intake
├── database.py       # SQLite schema and queries
├── report.py         # JSON/CSV/TXT/HTML report generation
├── templates/        # Jinja2 offline report template
├── web/              # v2 FastAPI app, API, manager, auth, UI and tests
├── control.py        # scan pause/resume/cancel gate + progress
├── services.py       # shared import persistence for CLI and web
├── plugins.py        # drop-in module loader
├── http.py           # async client, rate limiter, retries
├── config.py         # TOML config, env overrides, key handling
├── workspace.py      # result folders, archiving, scan log
├── utils.py          # validation and safe file helpers
└── assets/           # ASCII banner
docs/                 # usage, architecture, ethics, troubleshooting
examples/             # synthetic sample report + sample export
modules/              # optional user plugins (one example)
scripts/              # helper to regenerate the sample report
tests/                # pytest suite + fixtures
```

<a id="troubleshooting"></a>

## 🩺 Troubleshooting

See [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md). Common cases:

| Symptom | Fix |
| --- | --- |
| `pip` refuses to install (externally managed environment) | Use `./install.sh`, which creates `.venv` |
| `python3-venv` missing on Kali/Debian | `sudo apt install python3-venv` |
| `instatrace: command not found` | Add `~/.local/bin` to `PATH` or run `.venv/bin/instatrace` |
| Every query returns `blocked` | Add an API key, switch engines, lower `rate_limit`, or use `--engine manual` |
| `No public URLs were discovered` | Account may be private, unindexed, misspelled, or blocked — check `scan.log` and the manual dorks |
| Import says nothing was imported | Re-download the export including Likes/Comments; pass the ZIP or extracted folder |
| Report won't open on Termux | `termux-setup-storage` then copy to `~/storage/downloads` |
| Resume finds nothing | Only scans with status `running`/`interrupted`/`partial` are resumable; use `instatrace history` to check |

<a id="faq"></a>

## ❓ FAQ

**Does InstaTrace log in or scrape private accounts?**
No. It only calls public, unauthenticated endpoints and public search engines.

**Can it reveal who someone liked or what they commented?**
Only if you are that account owner and import your own Instagram export. No
search engine can supply another person's interaction history, and any tool that
claims otherwise is lying or violating Instagram's terms.

**Why are some results unverified?**
Search engines associate a URL with your query; they do not prove the account
owns or authored it. Verification reflects what the URL and snippet actually
support.

**Does it upload my results?**
No. All output is local; there is no telemetry.

**Is this affiliated with Instagram or Meta?**
No. InstaTrace is an independent, unaffiliated open-source project.

<a id="contributing"></a>

## 🤝 Contributing

Contributions are welcome — especially provider parsers, documentation, test
fixtures and accessibility improvements.

```bash
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
pytest -q && ruff check .
```

Please read [`CONTRIBUTING.md`](CONTRIBUTING.md), keep tests offline (mock HTTP),
never add Instagram authentication or CAPTCHA bypassing, and describe the
authorization context for any new collection feature. Security issues go through
the private advisory flow in [`SECURITY.md`](SECURITY.md), not public issues.

<a id="legal-and-ethical-use"></a>

## ⚖️ Legal and ethical use

Use InstaTrace only for authorized security research, journalism, brand
protection, or auditing your own footprint, and comply with local law, Instagram's
terms, and your engagement scope. You are responsible for what you collect.
See [`docs/ETHICS.md`](docs/ETHICS.md).

<a id="support"></a>

## 💖 Support

If InstaTrace saves you time:

- ⭐ Star the repository and share it with your security community
- 🐛 Report reproducible bugs with the issue template
- 💡 Suggest providers or workflow improvements
- ☕ [Buy me a coffee](https://buymeacoffee.com/mrdineshpathro)

**Stay ethical. Happy researching.** 🕵️‍♂️

<a id="license"></a>

## 📜 License

MIT © 2026 [Dinesh Pathro](https://github.com/mrdineshpathro). See
[`LICENSE`](LICENSE).

If InstaTrace saves you time, you can support development at
[buymeacoffee.com/mrdineshpathro](https://buymeacoffee.com/mrdineshpathro).
