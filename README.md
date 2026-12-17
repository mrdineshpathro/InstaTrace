# INSTATRACE

**Instagram URL Discovery Tool**

Developer: **Dinesh Pathro**

GitHub: <https://github.com/mrdineshpathro> · Instagram: <https://www.instagram.com/mr_dineshpatro> · Support: <https://buymeacoffee.com/mrdineshpathro>

InstaTrace is a lightweight, terminal-only OSINT tool that discovers **publicly indexed Instagram URLs** for one username. It runs permitted search-engine dorks, keeps only links that really belong on `instagram.com`, and writes one URL per line to plain text files.

It is built for Kali Linux and Termux. It has **no web dashboard, no AI models, no database, no media downloads and no browser automation**.

> Public or explicitly authorized data only. InstaTrace never logs in, never bypasses a login wall, CAPTCHA, private account or access control, and never downloads photos, videos, stories or comment text.

---

## What it collects

| Module | What is saved |
| --- | --- |
| Profile | `https://www.instagram.com/<username>/` when the result is the target account |
| Posts | Public post URLs owned by the target |
| Reels | Public Reel URLs owned by the target |
| Mentions | Publicly indexed posts/Reels that mention the target |
| Indexed comments | Publicly indexed posts where the target is attributable as a commenter |
| Liked posts | Post/Reel URLs from an **authorized Instagram account export** |
| Commented posts | Post/Reel URLs from an **authorized Instagram account export** |

Only structural URL metadata is kept. **No PII, bios, comment text, phone numbers, emails, images or videos are stored.**

## What it cannot do

- It cannot reveal every liked post or the full comment history from public search. Instagram does not publish those lists. Use menu `[06]` / `[07]` with a data export you own or are authorized to use.
- It does not guarantee that a result exists, is current or is publicly reachable.
- It does not fabricate links, guess shortcodes, scrape private accounts or evade a provider block.
- It does not log in, use your Instagram session, or ask for a password, cookie or 2FA code.

If a module has nothing to report, the terminal says so explicitly.

---

## Install

### Kali Linux / Debian / Ubuntu

```bash
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace
./install.sh
```

The installer creates `./.venv`, installs the small dependency set and links an `instatrace` launcher. It does not use `sudo` for Python packages. If `/usr/local/bin` is not writable, it links into `~/.local/bin`.

Options:

```bash
./install.sh --user       # always link into ~/.local/bin
./install.sh --no-link    # install only
./install.sh --venv=DIR   # custom virtual environment
```

### Termux (Android)

```bash
pkg install git
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace
bash install-termux.sh
```

The Termux installer uses the distro `python-cryptography` package when available, so a Rust toolchain is not normally required. To copy results to shared storage:

```bash
termux-setup-storage
cp -r results ~/storage/downloads/
```

### Manual

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -e . --no-deps
python main.py
```

Python **3.10+** is required. Runtime dependencies are `httpx`, `beautifulsoup4` and `cryptography` (the last one verifies signed updates).

---

## Use

```bash
instatrace
```

On start, enter an Instagram username (with or without `@`). The folder `results/<username>/` is created automatically.

```text
INSTATRACE
Instagram URL Discovery Tool

Developer: Dinesh Pathro
GitHub: https://github.com/mrdineshpathro
Instagram: https://www.instagram.com/mr_dineshpatro
Support: https://buymeacoffee.com/mrdineshpathro
```

The menu is exactly:

```text
[01] Discover Instagram Profile Links
[02] Discover Instagram Post Links
[03] Discover Instagram Reel Links
[04] Discover Public Mention Links
[05] Discover Indexed Comment Links
[06] Import Authorized Liked Post Links
[07] Import Authorized Commented Post Links
[08] Run All Supported Modules
[09] View Saved Links
[10] Remove Duplicate Links
[11] Check for Updates
[12] Update InstaTrace
[00] Exit
```

Non-interactive examples:

```bash
instatrace --username mr_dineshpatro --module all --no-update-check
instatrace --username mr_dineshpatro --module profile --depth quick
instatrace --username mr_dineshpatro --module posts --providers duckduckgo,bing
instatrace --help
```

### Importing authorized exports

Choose `[06]` or `[07]`, give the path to your Instagram data export (a `.zip`, a folder, or a JSON/HTML file), and confirm that it is yours or an authorized export.

- Liked posts: `liked_post_links.txt`
- Commented posts: `commented_post_links.txt`
- Only Instagram **post/Reel URLs** are extracted; everything else in the export is ignored.
- ZIPs are checked for path traversal and size limits before a file is read.

---

## Output files

```text
results/
└── <username>/
    ├── profile_links.txt
    ├── post_links.txt
    ├── reel_links.txt
    ├── mention_links.txt
    ├── liked_post_links.txt
    ├── commented_post_links.txt
    ├── unverified_links.txt
    └── all_instagram_links.txt
```

Rules:

- One URL per line. No headings, timestamps, descriptions or comments.
- New confirmed links are appended immediately.
- A URL is stored once per category. The same post may appear in two categories when both are true (for example a post that was also imported as liked).
- `unverified_links.txt` is kept separate and is **never** merged into `all_instagram_links.txt`.
- `all_instagram_links.txt` is the unique union of confirmed categories.
- `[10]` normalizes every URL, strips tracking parameters and removes duplicate lines within each file.
- Existing v7 links are preserved on first load: `all_instagram_links.txt`, legacy `all_links.txt` and `public_mentions.txt` are read, filtered and categorized into the new files.

Canonical URL form:

```text
https://www.instagram.com/<username>/
https://www.instagram.com/p/<shortcode>/
https://www.instagram.com/reel/<shortcode>/
```

Tracking parameters (`igsh`, `igshid`, `utm_*`, `fbclid`, `gclid`, `si`, `ref`, …), query strings and fragments are stripped. Only `instagram.com` and `www.instagram.com` are accepted.

---

## How discovery works

1. A username is validated.
2. Dynamic dorks are rendered locally, for example:
   `"<username>" site:instagram.com/p/`
3. A small rate-limited HTTP client queries permitted public search pages:
   **DuckDuckGo HTML/Lite, Bing and Mojeek**. No API key is required.
4. Titles, snippets and result URLs are checked for Instagram links.
5. Every candidate is filtered by host, path, owner and confidence.
6. Confirmed and unverified links are saved to separate TXT files immediately.

Provider blocks, CAPTCHA pages, timeouts and HTTP errors are reported in the terminal. InstaTrace stops for that provider; it does not rotate identities, solve challenges or bypass access controls.

### Configuration

`config/config.json` is created once and never overwritten by the updater. Every value has an environment override.

```json
{
  "output_dir": "results",
  "timeout": 15,
  "retries": 1,
  "rate_limit": 1.0,
  "concurrency": 3,
  "depth": "standard",
  "providers": ["duckduckgo", "bing", "mojeek"],
  "verify_tls": true,
  "proxy": null,
  "max_hits": 25
}
```

| Environment variable | Purpose |
| --- | --- |
| `INSTATRACE_HOME` | Installation root containing `VERSION` |
| `INSTATRACE_OUTPUT_DIR` | Results directory |
| `INSTATRACE_DEPTH` | `quick`, `standard` or `deep` |
| `INSTATRACE_PROVIDERS` | Comma-separated provider list |
| `INSTATRACE_TIMEOUT` | Per-request timeout (3–60 s) |
| `INSTATRACE_RATE_LIMIT` | Requests per second per provider |
| `INSTATRACE_CONCURRENCY` | Parallel search requests |
| `INSTATRACE_VERIFY_TLS` | `true`/`false` |
| `INSTATRACE_PROXY` | HTTPS proxy URL |
| `INSTATRACE_MAX_HITS` | Result cap per query |

`quick` uses one dork per module, `standard` two, `deep` three. There is no hidden paid provider and no API-key requirement.

### CLI options

```text
--username, -u NAME       Instagram username
--module NAME             profile | posts | reels | mentions | comments | all
--depth LEVEL             quick | standard | deep
--providers LIST          comma-separated providers
--timeout SECONDS         request timeout
--output-dir DIR          results directory
--config FILE             path to config JSON
--no-update-check         skip the startup release check
--check-updates           check GitHub and exit
--update                  download/verify/install an available update
--yes                     confirm --update without prompting
--version                 print the installed version
```

A per-account session can be started without a prompt by passing `--username NAME` without `--module`.

---

## Secure self-updates

The v7 updater is retained, minus the database migration:

- releases come only from the pinned GitHub repository over HTTPS;
- every asset is checked against a signed `SHA256SUMS` and an Ed25519 publisher signature;
- archives are extracted with a fixed path allow-list and traversal protection;
- code activation never touches `results/` or `config/`;
- a backup is created before activation and restored automatically if installation or health checks fail;
- release notes are displayed as inert text and are **never executed**;
- **auto-install is off by default** and requires an explicit opt-in in `config/update.json`;
- no sudo, privilege escalation or remote shell commands.

Startup performs a cached release check (disable with `--no-update-check` or `check_on_startup: false`). Menu `[11]` checks now; `[12]` downloads, verifies and asks before installing.

Manual checks:

```bash
instatrace --check-updates
instatrace --update
```

Saved links live outside the update allow-list, so upgrades and rollbacks do not modify them.

---

## Development

```bash
pip install -r requirements-dev.txt
pytest -q
ruff check .
```

The test suite is fully offline. Search providers are tested with canned HTML; update packages are built locally and signed with an ephemeral test key.

Release build:

```bash
python scripts/build_release.py --version 8.0.0
python scripts/version_check.py --tag v8.0.0
python scripts/validate_release.py --version 8.0.0 --target tar.gz
```

Publishing requires the `RELEASE_SIGNING_KEY` repository secret. See [docs/RELEASING.md](docs/RELEASING.md) and [docs/UPDATES.md](docs/UPDATES.md).

More documentation: [usage](docs/USAGE.md) · [architecture](docs/ARCHITECTURE.md) · [troubleshooting](docs/TROUBLESHOOTING.md) · [security](SECURITY.md).

---

## Ethics and limitations

Use InstaTrace only for public data or data you are authorized to process. Do not use it for harassment, doxxing, stalking, credential theft, private-content access or evading a platform's protections. Respect local law, Instagram's terms and search-provider rate limits.

Search coverage is inherently incomplete. A missing result is **not** evidence that a link does not exist. Likes and full comment histories require the account owner's authorized export, and even then, only links present in that export can be saved.

## License

MIT. See [LICENSE](LICENSE).
