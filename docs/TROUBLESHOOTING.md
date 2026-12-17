# Troubleshooting

Every scan writes `scan.log` inside its result folder. When something looks wrong,
read that file first — it records modules, queries, provider statuses and final
notes.

```bash
cat results/<username>/scan.log
instatrace history
```

## Installation

### `error: externally-managed-environment` from pip

Kali and recent Debian/Ubuntu block system-wide pip installs (PEP 668).
Use the installer, which creates a virtual environment:

```bash
./install.sh
```

or manually:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

### `python3 -m venv` fails: `ensurepip is not available`

```bash
sudo apt install python3-venv        # Debian / Kali / Ubuntu
sudo pacman -S python                # Arch
```

### Python is too old

InstaTrace requires Python 3.10+.

```bash
python3 --version
# Termux
pkg upgrade
```

### `instatrace: command not found`

- `./install.sh --user` links the launcher to `~/.local/bin/instatrace`; make
  sure `~/.local/bin` is on `PATH`.
- Or run the CLI inside the environment:
  `.venv/bin/instatrace --help`
- Or run from the checkout: `python3 main.py --help`

### Termux: `pkg install` or pip fails

```bash
pkg update && pkg upgrade
pkg install python git tzdata
bash install-termux.sh
```

Avoid `pip install` outside the virtualenv on Termux; system packages can be
overwritten.

## Search engines

### Every query returns `blocked`

The provider served a CAPTCHA/rate-limit/consent page. InstaTrace deliberately
does **not** bypass it. Options, in order of reliability:

1. Use an API key (`google`, `brave`, `serpapi`) — see README.
2. Switch engine: `--engine mojeek`, `--engine bing`, `--engine duckduckgo`.
3. Reduce the request rate in `config/config.toml`:

   ```toml
   [general]
   rate_limit = 0.5
   concurrency = 1
   ```

4. Wait and retry later; use `--resume` so finished queries are not repeated.
5. Use manual mode:

   ```bash
   instatrace scan -u example --engine manual -m dorks
   ```

   Open the URLs from `results/example/dorks.txt`, then import a saved results
   page:

   ```bash
   instatrace extract -u example --file ~/Downloads/results.html
   ```

### `No public URLs were discovered`

Possible causes, all of which are recorded rather than guessed:

- The account is private, suspended, deleted or misspelled.
- The account is not indexed by the selected engines for those queries.
- The engines blocked automated access (check the `blocked` query rows).
- All queries legitimately returned zero results.

Check `instatrace history`, `scan.log`, and try `instatrace providers`.

### Google / Brave / SerpAPI says `skipped`

The key is missing or not visible to the process.

```bash
export INSTATRACE_GOOGLE_API_KEY="..."
export INSTATRACE_GOOGLE_CX="..."
instatrace providers
```

Environment variables beat the config file. Google needs **both** the API key and
the Custom Search engine ID (`cx`).

### Google returns `blocked` although the key is set

Quota exhausted, API not enabled, `cx` invalid, or billing not configured in the
Google Cloud project. The provider message repeats Google's error text.

## Profile discovery

### Profile status `login_wall`

Instagram served a logged-out login wall instead of profile metadata. InstaTrace
does not authenticate. The scan still records indexed search results; re-run
later or use `instagram.com/USERNAME/` in a browser manually.

### Counters show `n/a`

The public endpoint or HTML page did not expose the numbers. Nothing is
estimated; `n/a` means "not publicly available at scan time".

### Avatar missing

`profile_pic_url` can expire. Open the profile URL for the current image.

## Authorized export import

### `Nothing was imported`

- Make sure the download included **Likes** and **Comments** (Instagram lets you
  choose categories).
- Pass the ZIP file, an extracted folder, or an individual `liked_posts.json` /
  `post_comments_1.json` file.
- Old or partial exports may have different filenames; InstaTrace scans for files
  whose names contain `like`, `comment` or `saved` and also parses any JSON.
- The HTML export is supported, but JSON is more complete.

### `Could not determine the account`

The filename does not contain the handle (expected pattern
`instagram-<username>-<date>.zip`). Pass it explicitly:

```bash
instatrace import --file export.zip --username example
```

InstaTrace will not guess whose export it is.

### `Refusing unsafe archive path`

The ZIP contains absolute or `../` paths. This is a safety guard. Re-download the
official export; InstaTrace will not extract that archive.

### Comments are missing timestamps

Some export versions omit `timestamp` for comments. InstaTrace stores an empty
timestamp rather than inventing one.

### A comment appears twice

Duplicate merging keys on URL + text + timestamp. Retweets/edited comments with
the same text and URL across exports are merged; genuinely different text is
kept as separate records.

## Reports

### `report.html` looks empty or the table shows nothing

- Filters may be active (press **Reset**).
- The scan may have found no URLs; check `counts` in `profile.json`.
- Rebuild from the database:

  ```bash
  instatrace report -u example
  ```

### Old report was replaced

Before each new scan, previous files move to
`results/<username>/archive/<UTC timestamp>/`. Nothing is deleted. Restore a
previous report by copying it back.

### Report will not open on Termux

```bash
termux-setup-storage
cp results/example/report.html ~/storage/downloads/
```

Then open the file from your phone's file manager or browser. `--open` requires
a browser available to Termux.

### Opening report.html makes external requests

The dashboard itself makes none. Clicking a result or source link opens the live
page, which may load Instagram or the search engine. The avatar is fetched from
Instagram's CDN when displayed.

## Database and resume

### `No scans found for @username`

Nothing has been stored for that handle yet:

```bash
instatrace scan -u username
```

### `--resume` starts a new scan

Resume only applies to scans with status `running`, `interrupted` or `partial`.
Completed scans are not resumed. Check with `instatrace history --json`.

### Database is locked

Another InstaTrace instance (or a long import) is writing. Wait for it to finish,
or point `--db` at a different file. WAL mode is enabled, so concurrent readers
are fine.

### I want to start over

Delete `database/instatrace.db*` (history only) and/or the username's result
folder. There is no hidden cloud state.

## Plugins

### Plugin is not listed

- File must be in `modules/` next to `main.py` (or `$INSTATRACE_HOME/modules`).
- It must export `MODULE` or `MODULES`.
- Files starting with `_` are ignored.
- Plugin errors are printed at startup; run with a normal terminal to see them.

### `Unknown module 'x'`

The plugin failed to load (check the error) or the name does not match the
`name` attribute of the module class.

## Miscellaneous

### Ctrl+C during a scan

The run is marked interrupted. Continue with:

```bash
instatrace scan -u example --resume
```

### `Invalid Instagram username`

Usernames are 1–30 characters: letters, digits, periods, underscores. Deep links
(`/p/...`) are rejected because they are not usernames. `@handle` and full profile
URLs are accepted.

### Time zone of timestamps

All InstaTrace timestamps are UTC ISO-8601 (`...Z`). Imported timestamps come
from the export and are also normalised to UTC.

### Still stuck?

Open an issue with: InstaTrace version (`instatrace --version`), OS, the command
used, and the relevant lines from `scan.log`. Never paste API keys or personal
exports into an issue.

## Web dashboard (v2)

### The browser cannot connect to `127.0.0.1:8080`

Confirm the server is running and that the terminal printed the same port. Check
for another listener with `ss -ltnp | grep 8080`; choose `--port 8081` if needed.
Inside a container or remote VM, `127.0.0.1` refers to that machine — bind with
`--host 0.0.0.0` and use a token, or forward the port over SSH.

### The login page rejects the token

Copy the token exactly from the banner or from `web.token` in
`config/config.toml`. `INSTATRACE_WEB_TOKEN` overrides the file, so unset it if it
contains an old value. Tokens are case-sensitive and may contain `-` and `_`.

### "Remote access requires authentication" or 401 responses

This is intentional. Non-loopback binds always require a token. Use the login
page, `Authorization: Bearer <token>`, `X-InstaTrace-Token: <token>` or
`?token=<token>`. Do not disable the check on an untrusted network.

### WebSocket progress stops or the live panel freezes

The UI falls back to polling and reconnects after 2.5 seconds. Reverse proxies
must allow WebSocket upgrades (`Upgrade`/`Connection` headers). If a job no
longer exists after a server restart, open **Scan history** and resume the paused
scan.

### Port 8080 is already in use

```bash
instatrace web --port 8081
```

or stop the previous dashboard with Ctrl+C. A stale uvicorn process can be found
with `ss -ltnp | grep 8080`.

### `ModuleNotFoundError: fastapi` / `uvicorn`

The web dependencies are declared in `requirements.txt`. Activate the project
venv and reinstall:

```bash
. .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

### Dashboard shows no history or results

The web app reads `config/config.toml` and the SQLite path resolved by it. A
dashboard started with a different `--config`, `--db`, `--output-dir`,
`INSTATRACE_HOME` or `INSTATRACE_DB` points at a different database. Use the same
options as the CLI scan.

### Import upload fails

Only `.zip`, `.json` and `.html` Instagram exports up to 100 MB are accepted;
the file must be non-empty and from the account owner. A CLI import is a good
diagnostic:

```bash
instatrace import --file export.zip --username example
```

### CPU/memory shows 0% or n/a

The monitor reads `/proc` on Linux/Termux and uses `psutil` when installed.
Restricted containers may hide `/proc`; install `psutil` for a fallback or rely
on the database/report counters instead.

### Update check fails

The check calls `api.github.com`; offline environments show the failure in the
Version/Update center and continue to work from cached state. Cached release
metadata expires after 15 minutes. See [Secure updates](UPDATES.md).

### `GitHub API rate limit reached`

Unauthenticated GitHub access allows 60 requests/hour per IP. Wait for the reset
shown in the message, or set a read-only token:

```bash
export INSTATRACE_GITHUB_TOKEN=github_pat_...
instatrace update --check
```

The token is used only for GitHub release reads and is never logged or written
by InstaTrace.

### `No stable release with a semantic version was found`

Every published release is a prerelease or has a non-semver tag. Use
`instatrace update --channel beta` or publish a stable `vX.Y.Z` release.

### `Release signature verification failed` / `checksum mismatch`

Do not install. This means the downloaded bytes do not match the publisher's
signed `SHA256SUMS`, or the release was signed with a different key. Clear the
download and retry once:

```bash
rm -rf updates/downloads/*
instatrace update --check
instatrace update
```

If it fails again, report the release and verify the public key id
(`51115764ea66a81f`) in `logs/updater.log`.

### `Another update operation is already running`

A check, download, install or rollback holds `updates/update.lock`. Wait for the
current operation. Only after confirming no InstaTrace process is updating may
you remove a stale lock:

```bash
ps aux | grep -i instatrace
cat updates/update.lock
rm updates/update.lock
```

### `Refusing a downgrade or reinstall`

The package version is not newer than the installed version. Use
`instatrace update --check`, or roll back deliberately with
`instatrace update --rollback`.

### Update installed but the old version still runs

Python has already imported the old modules. Restart the process, or use
**Restart** in the Update center. The pending marker is
`updates/restart-required`.

### Install is blocked while scans are running

Pause, cancel or finish all scans in the dashboard, then retry. This prevents
database migration from racing an active scan.

### `Restart is available from the CLI process that launched the dashboard`

Self-restart is disabled for embedded/test servers (`INSTATRACE_DISABLE_RESTART=1`)
or when the process command line cannot be re-executed. Stop and start
`instatrace web` from the terminal.

### Interrupted install

On the next start InstaTrace reads `updates/transaction.json`, reverses partial
swaps and restores the pre-update backup. A `recovered` history entry is
written. If recovery reports `manual_intervention`, inspect
`logs/updater.log`, keep the journal, and restore from `backups/` with:

```bash
instatrace update --history
instatrace update --rollback    # select the backup interactively
```

### Auto-install does not run

Auto-install requires **both** `auto_install: true` and
`ask_before_install: false` in `config/update.json`. The default is off. Checks
still run if `auto_check` is true.

### Update settings file is corrupt

InstaTrace falls back to safe defaults (auto-install off). Delete and recreate:

```bash
rm config/update.json
instatrace update --status
```

No scan data or API keys are stored in that file.

## Local AI (v3.0)

The AI engine is optional and only reads saved SQLite results. If it is
unavailable, scans, reports and the rest of the dashboard keep working.

### Dashboard says `OFFLINE — Cannot reach Ollama`

```bash
ollama serve
curl http://127.0.0.1:11434/api/tags
instatrace ai status
```

If Ollama uses another local port, set it in **AI models** or `ai.base_url`.
Public endpoints are rejected; use a loopback or private-network address.
InstaTrace ignores developer proxy environment variables for its local Ollama
request.

### `No models installed`

```bash
ollama pull qwen2.5:3b
instatrace ai status
```

Then press **Re-detect models**. InstaTrace never downloads a model itself.

### `model requires more system memory` / CUDA out of memory

The GTX 1650 has 4 GB VRAM. Use a 3B or smaller Q4 model and a 4096-token
context. In **AI models**:

- set **GPU layers** to `0` to run on CPU; or
- lower the layer count until the model fits;
- unload other GPU applications and press **Unload model**;
- reduce `batch_size` and `max_evidence_chars`.

### AI times out

Increase `ai.timeout` (5–600 seconds), or reduce `context_limit`,
`max_evidence_chars` and `batch_size`. A partial analysis preserves findings
from batches that completed. Retry when the machine is less loaded.

### The answer says it lacks evidence / is unsupported

That is the safety behaviour. The model may only answer from saved scan metadata.
Ask a narrower question, run a deeper scan first, or inspect the scan's results.
Answers without a cited local source are explicitly marked unsupported.

### AI finds only false positives

The target may have little public indexed content, or the query matched a generic
string. Review the source URL and reason; scan with more modules/engines or use
manual mode. AI never turns a query-only association into confirmed ownership.

### Model stays loaded

Set `ai.keep_alive = "2m"` (default) or shorter, or press **Unload model**. The
AI engine has no background inference loop.
