# Usage cookbook (v3.0)

Practical, copy-paste recipes. Replace `example` with the handle you are
authorized to investigate.

> **V3 AI is optional.** It analyses results already saved in SQLite through a
> local Ollama model. No cloud request, no model download and no background
> inference happens unless you ask for it. See [AI_ENGINE.md](AI_ENGINE.md).

## 1. First scan

```bash
instatrace scan --username example
```

Defaults: providers from `config/config.toml` (`duckduckgo`, `bing`, `mojeek`),
`standard` depth (20 results/query), HTML report, output in `results/example/`.

## 2. Audit your own footprint

```bash
# Public surface
instatrace scan -u your_handle -m all --depth deep

# Your complete likes/comments history (owner-only)
instatrace import --file ~/Downloads/instagram-your_handle-2026-01-01.zip -u your_handle

# Open the dashboard
instatrace report -u your_handle --open
```

## 3. Targeted modules

```bash
instatrace scan -u example -m profile        # just the profile snapshot
instatrace scan -u example -m posts,reels    # content URLs only
instatrace scan -u example -m mentions       # tags and credits
```

## 4. Only generate dorks (no scanning)

```bash
instatrace dorks -u example
instatrace dorks -u example -m posts,reels -e duckduckgo,bing
```

Result: `results/example/dorks.txt` with queries and ready-to-open URLs.

## 5. Manual, browser-driven research

```bash
instatrace scan -u example --engine manual -m dorks
```

Open the printed URLs, then feed discoveries back into InstaTrace:

```bash
instatrace extract -u example --text "https://www.instagram.com/p/ABC123/ https://www.instagram.com/reel/XYZ999/"
instatrace extract -u example --file ~/Downloads/duckduckgo_results.html
```

The dashboard is regenerated automatically.

## 6. Local AI analysis (offline, no new collection)

```bash
# One-time setup (outside InstaTrace)
ollama serve
ollama pull qwen2.5:3b        # ~2 GB quantized; fits 8 GB RAM / 4 GB VRAM

# Detect the engine and models
instatrace ai status

# Analyse any previously saved scan by ID
instatrace ai analyze 12 --model qwen2.5:3b

# Ask a question about that scan's saved evidence
instatrace ai ask 12 "Which posts are about OSINT, and which sources support that?"

# Source-cited Markdown report
instatrace ai report 12 --output report-ai.md

# Public-content dork suggestions
instatrace ai dorks example --scan-id 12

# Free RAM/VRAM
instatrace ai unload
```

`ai analyze` writes `ai_report.md`, `ai_findings.json` and (when notes exist)
`research_notes.md` into the scan's result folder, and refreshes `report.html`.
Every finding and note is tied to a saved source URL. AI categories are stored
separately from the v1 category, so the original evidence remains intact.

For an 8 GB RAM / GTX 1650 4 GB system, keep a 3B Q4 model, `context_limit =
4096`, automatic GPU layers and `keep_alive = "2m"`. If CUDA reports OOM, set GPU
layers to `0` (CPU) or lower it. The dashboard has the same controls under
**AI models**, including a **Disable AI processing** toggle and an **Unload
model** button.

## 7. High-reliability scans with API keys

```bash
export INSTATRACE_GOOGLE_API_KEY="..."
export INSTATRACE_GOOGLE_CX="..."
export INSTATRACE_BRAVE_API_KEY="..."
instatrace providers
instatrace scan -u example -e google,brave --depth max
```

## 8. Resume an interrupted scan

```bash
instatrace scan -u example --resume
instatrace history -u example
```

Completed queries are not repeated; already collected URLs stay in the report.

## 9. Export data

```bash
instatrace export -u example -f csv
instatrace export -u example -f json -O /secure/example.json
instatrace export -u example -f txt --scan-id 7
```

`export` without `--output` writes a timestamped file in the results folder.

## 10. Check whether public URLs still resolve

```bash
instatrace validate -u example --check-links
```

Offline structural validation runs by default; `--check-links` performs
rate-limited public requests and records `available`, `unavailable`, `restricted`
or `login_wall`. No authentication is used.

## 11. Low-and-slow configuration

For fragile networks or shared IPs:

```bash
instatrace config --set general.rate_limit=0.5
instatrace config --set general.concurrency=1
instatrace config --set general.max_retries=5
instatrace scan -u example -e mojeek
```

## 12. Termux workflow

```bash
pkg install python git tzdata
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace && bash install-termux.sh
instatrace scan -u example -m profile
termux-setup-storage
cp results/example/report.html ~/storage/downloads/
```

Open `report.html` from the device's file manager.

## 13. Plugin example

```bash
instatrace scan -u example -m reddit_mentions
```

`modules/reddit_mentions.py` searches public Reddit pages. See
[`../modules/README.md`](../modules/README.md) to write your own.

## 14. Reading the folder

| File | Use |
| --- | --- |
| `report.html` | human-readable dashboard (open in a browser) |
| `profile.json` | scan + profile + counters for automation |
| `all_links.txt` | every unique URL, deduplicated |
| `post_links.txt`, `reel_links.txt` | content URLs to review |
| `liked_post_links.txt`, `commented_post_links.txt` | your authorized history |
| `public_comments.json` | comment records (authorized) + indexed snippets |
| `scan_results.csv` | full table for spreadsheets/SIEM |
| `dorks.txt` | reproducible queries and engine URLs |
| `scan.log` | audit trail of modules, queries and provider status |
| `archive/` | earlier scans, timestamped |

## 15. Reproducing the shipped sample

```bash
python3 scripts/make_sample_report.py
```

Regenerates `examples/sample_report/` from fictional data only.

## 16. Live web dashboard

```bash
instatrace web                 # http://127.0.0.1:8080
instatrace web --open
instatrace web --port 9000
```

Use the Overview placeholder fields to start a scan. The active scan panel shows
the current module, query count, discovered URLs, elapsed time and a live event
log. **Pause** stops at the next checkpoint, **Resume** continues, and **Cancel**
keeps partial evidence and writes a cancelled report. The Results view supports
free-text search, category/verification/origin/module/status filters, sorting
and pagination; open **Files** for individual artifacts or **Download ZIP** for a
complete bundle. **Settings** edits the same `config/config.toml` as the CLI, and
**Version & updates** shows build/database details, system metrics and a manual
GitHub release check.

If you bind to a non-loopback address, InstaTrace generates and prints an access
token. Paste it into the login page or send it as
`Authorization: Bearer <token>`. See
[`WEB_DASHBOARD.md`](WEB_DASHBOARD.md) for the API and security details.
