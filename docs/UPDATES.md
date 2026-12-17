# Secure updates

InstaTrace 7.0.0 adds a self-update system designed for an OSINT tool that stores
evidence locally. The updater is deliberately conservative:

- releases come only from the configured **GitHub repository**;
- the package must match a **SHA-256 checksum** and a **detached Ed25519
  signature** made by the publisher key;
- remote release notes are displayed as untrusted text and are **never executed**;
- activation uses a fixed allow-list of code paths and never writes to
  `results/`, `database/`, `config/`, `backups/` or `updates/`;
- auto-install is **off by default** and requires an explicit opt-in;
- user data is backed up before activation and restored automatically if an
  install fails.

Self-updates operate on a writable source/``install.sh`` installation (the tree
that contains ``VERSION`` and ``instatrace/``). A read-only system-wide wheel
install should be upgraded with the package manager; set ``INSTATRACE_HOME`` to
the installation root when using a custom layout.

## Quick reference

```bash
instatrace --version                 # installed version + cached update state
instatrace update --check            # query GitHub releases (read-only)
instatrace update                    # check, download, verify, confirm, install
instatrace update --auto             # apply the policy in config/update.json
instatrace update --status           # versions, channel, progress, last check
instatrace update --history          # update/rollback history
instatrace update --rollback         # restore the newest code backup
instatrace update --channel beta     # opt in to prereleases
instatrace update --channel stable   # return to stable releases
```

The interactive terminal menu has an **Update** entry (option 15). The web
dashboard has an **Update center** view with check, download, install, restart
and rollback controls.

Restart the process (or use the dashboard's **Restart** button) after an install
or rollback so the new code is loaded.

## Version detection

`VERSION` at the installation root is the single source of truth. It is read by
`instatrace.__version__`, `updater.__version__`, the dashboard and release
tooling. The updater compares [semantic versions](https://semver.org) against
the newest release returned by `GET /repos/{owner}/{repo}/releases`.

| Channel | Selection |
| --- | --- |
| `stable` | highest release that is not a GitHub prerelease and has no semver prerelease suffix |
| `beta` | highest release, including prereleases |

Compatibility checks require `release-manifest.json`, `SHA256SUMS`,
`SHA256SUMS.sig`, `instatrace-v{version}.tar.gz`, the manifest schema, Python
>= 3.10 and a database schema the installed code can migrate.

The GitHub API is unauthenticated by default (60 requests/hour, one request per
check, cached for 15 minutes). Set `INSTATRACE_GITHUB_TOKEN` or `GITHUB_TOKEN`
to raise the limit. Rate-limit and connectivity errors are reported in the CLI,
dashboard and `updates/cache/last-check-*.json`; they never block startup.

The repository URL is configurable, so a rename does not break updates:

```bash
INSTATRACE_UPDATE_REPOSITORY=https://github.com/another-owner/InstaTrace \
  instatrace update --check
```

Only `https://github.com/owner/repository` URLs are accepted. Credentials,
query strings and fragments are rejected.

## Settings

`config/update.json` is created on first use with these defaults:

| Setting | Default | Meaning |
| --- | --- | --- |
| `auto_check` | `true` | Allow periodic checks |
| `check_on_startup` | `true` | Check shortly after the dashboard starts |
| `check_interval_hours` | `24` | Check interval while running (1–720) |
| `notify` | `true` | Show a banner/dot when a newer release exists |
| `auto_download` | `false` | Download and verify packages without asking |
| `auto_install` | `false` | Install verified releases without asking |
| `ask_before_install` | `true` | Keep a human in the loop |
| `channel` | `stable` | `stable` or `beta` |
| `auto_backup` | `true` | Back up code, database and config before install |
| `auto_rollback` | `true` | Restore automatically if an install fails |
| `retain_backups` | `5` | Number of backups kept (1–20) |

Auto-install only takes effect when **both** `auto_install` is true and
`ask_before_install` is false. The dashboard asks for a second confirmation
before enabling that combination. Environment overrides:

```bash
INSTATRACE_UPDATE_CHANNEL=beta
INSTATRACE_UPDATE_REPOSITORY=https://github.com/owner/repo
INSTATRACE_GITHUB_TOKEN=...       # read-only public repository access
INSTATRACE_HOME=/opt/instatrace   # installation root
```

`INSTATRACE_GITHUB_TOKEN` is optional and is never written to disk or logs.

## What an update does

1. Detect the installed version from `VERSION`.
2. Fetch release metadata from the GitHub REST API.
3. Compare semantic versions and refuse downgrades/reinstalls.
4. Check publisher compatibility and required assets.
5. Stream the archive to `updates/downloads/` with size limits.
6. Verify the Ed25519 signature over `SHA256SUMS` and the archive SHA-256.
7. Reject unsigned, malformed, oversized, corrupt or path-traversing archives.
8. Acquire `updates/update.lock` so two updates cannot run concurrently.
9. Back up code, a consistent SQLite copy, `config.toml` and `update.json`.
10. Write a transaction journal before touching any installed file.
11. Extract into `updates/staging/` with symlink and traversal checks.
12. Install Python requirements in the application environment (no shell, no sudo).
13. Run versioned database migrations in a subprocess against the staged code.
14. Run staged health checks (`compileall` + imports).
15. Activate only allow-listed code paths, using atomic renames.
16. Run the health checks again against the activated tree.
17. Write history, a restart marker and clean staging; on any failure restore the
    backup and record the rollback.

The updater never invokes `sudo`, never uses `shell=True`, and never executes
anything found in release notes, asset names or repository metadata.

## User data

Preserved across every install, rollback and recovery:

- `results/` — scan outputs, reports, CSV/JSON/HTML exports;
- `database/instatrace.db` — scans, accounts, URLs, imports, AI analyses;
- `config/config.toml` and `config/update.json` — settings, API keys, AI model
  preferences (backed up, not replaced by the package);
- `modules/` — locally installed plugins are merged, never deleted;
- research notes, saved queries and reports inside the database/results;
- `backups/`, `updates/` and `logs/`.

Activation replaces only `instatrace/`, `updater/`, `scripts/`, `docs/`,
`.github/`, `examples/`, `modules/` (merge) and the allow-listed top-level files
such as `VERSION`, `README.md`, `CHANGELOG.md`, `requirements.txt` and
`install.sh`.

## Backup and rollback

Each install writes `backups/<timestamp>-v<version>/` containing:

```
metadata.json
code/        allow-listed application code
data/database/instatrace.db
data/config.toml
data/update.json
```

Old backups are pruned to `retain_backups`. Rollback validates the backup,
restores code, writes a safety backup of the current tree, records history and
creates a restart marker. Manual rollback is **code-only by default** so scans
collected after the update are not lost. To deliberately restore the database
and config captured at install time:

```bash
instatrace update --rollback --restore-data
```

Automatic failure recovery restores code and data from the transaction backup.

## Interrupted installs

Before the first file swap the updater writes `updates/transaction.json`. If the
process dies mid-install, the next CLI command, dashboard start or scheduled
check calls `recover_pending()`, reverses any partial swaps, restores the backup
and records a `recovered` history entry. If recovery itself fails, the journal
is kept and the error is reported for manual intervention.

## Dashboard API

All routes use the dashboard's normal local/token authentication.

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/updates/check?force=` | cached (or forced) release check |
| `GET` | `/api/updates/center?force=` | full status, settings, history, backups, progress |
| `GET` | `/api/updates/progress` | lightweight progress poll |
| `GET` | `/api/updates/history` | history and backups |
| `GET` | `/api/updates/settings` | update settings |
| `PUT` | `/api/updates/settings` | save update settings |
| `POST` | `/api/updates/check` | forced check, optional channel |
| `POST` | `/api/updates/download` | start download+verification in a worker thread |
| `POST` | `/api/updates/install` | start install (`confirm: true` required) |
| `POST` | `/api/updates/rollback` | restore a backup (`confirm: true` required) |
| `POST` | `/api/updates/restart` | re-exec the dashboard process |

Install is refused with HTTP 409 while scans are running. The dashboard shows a
notification dot when a newer compatible release exists.

## Files and logs

```
VERSION
config/update.json
updates/downloads/       verified archives and checksums
updates/staging/         extracted, not-yet-active code
updates/cache/           release metadata cache
updates/history.json     append-only update history (bounded)
updates/state.json       last known state
updates/transaction.json in-flight install journal
updates/update.lock      concurrent-update guard
updates/restart-required restart marker
backups/<id>/            rollback snapshots
logs/updater.log         updater log (no tokens, no key material)
```

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `Automatic update checks are disabled` | enable `auto_check` or use `instatrace update --check` |
| `GitHub API rate limit reached` | wait for the reset or set `INSTATRACE_GITHUB_TOKEN` |
| `No stable release ... found` | publish a non-prerelease tag or use `--channel beta` |
| `not compatible` | release is missing an asset or requires a newer Python/database schema |
| `signature verification failed` | do not install; confirm the release and public key |
| `checksum mismatch` | delete `updates/downloads/` and retry |
| `Another update operation is already running` | wait, or remove a stale lock only after confirming no updater process is alive |
| `Refusing a downgrade or reinstall` | install a newer release; use rollback to go back |
| installed but old version still runs | restart the process, or use the dashboard Restart button |
| dashboard restart says unavailable | restart from the terminal; restart is disabled in embedded/test servers |

Detailed logs are in `logs/updater.log`. Database and application errors are in
`logs/instatrace.log`.

## Security model and limits

- The trust root is the publisher's Ed25519 public key, embedded in
  `updater/verifier.py` and overridable only through the local environment.
- A compromised GitHub account cannot produce a valid package signature without
  the offline signing key.
- The update check is read-only and sends no evidence, usernames or API keys.
- Release notes are rendered as escaped text in the dashboard.
- If no signature key is configured in CI, the release workflow refuses to
  publish rather than shipping unsigned assets.
- The updater cannot protect against a compromised local machine, a malicious
  `config/update.json` repository URL (only GitHub URLs are accepted) or an
  attacker who already controls the installation directory.

See [RELEASING.md](RELEASING.md) for the publisher workflow.
