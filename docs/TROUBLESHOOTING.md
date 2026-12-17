# Troubleshooting

## No results

A module can complete correctly and still save nothing. Search engines may not index the account, may rate-limit requests, or may return unrelated pages.

- Try `--depth deep`.
- Try another provider: `--providers bing,mojeek`.
- Increase `--timeout` on a slow connection.
- A provider asking for verification is reported as a block. InstaTrace does not bypass it.
- Likes and complete comment histories are **not publicly indexed**. Use `[06]`/`[07]` with an authorized export.

Absence of results is not proof that a link does not exist.

## `error: externally-managed-environment`

Kali/Debian block system-wide pip (PEP 668). Use the installer:

```bash
./install.sh
```

or a virtual environment. Never use `sudo pip`.

## Command not found

The installer links into `/usr/local/bin` when writable, otherwise `~/.local/bin`.

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Add that line to your shell profile if needed.

## Termux: cryptography fails to build

```bash
pkg install python-cryptography
bash install-termux.sh
```

The Termux installer creates the venv with `--system-site-packages` so the packaged module can be reused.

## Update check is slow or offline

The startup check is best-effort. Use `--no-update-check` for offline work. Set `check_on_startup: false` in `config/update.json` to disable it permanently.

## Update verification failed

The updater rejected an unsigned, modified or incomplete release. Do not bypass it. Check:

```bash
cat logs/updater.log
```

and re-download from the GitHub release. If a maintainer changed the signing key, follow the documented trust transition.

## Update failed and the app was restored

Backups are under `backups/`. The updater restores automatically when possible. If it could not, copy the newest backup's `code/` files back and restart. `results/` and `config/` are separate from code backups and are not replaced by normal updates.

## Duplicate folder names

Instagram handles are case-insensitive, but InstaTrace preserves the spelling you enter for the folder name. Use a consistent spelling to avoid `Alice/` and `alice/` side by side.

## `[10]` removed lines

`[10]` removes non-URL lines, tracking parameters, empty lines and duplicate lines within each file. It never merges unverified links into confirmed files. A URL can intentionally appear in two categories, for example `post_links.txt` and `liked_post_links.txt`; `all_instagram_links.txt` stays unique.

## Tests or ruff fail

```bash
. .venv/bin/activate
pip install -r requirements-dev.txt
ruff check .
pytest -q
```

The suite is offline and does not require a GitHub token, Instagram account or API key.
