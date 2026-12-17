# Secure updates

InstaTrace keeps the v7 signed self-update system. The database-specific migration step is gone in v8; saved TXT links and local configuration are never touched by activation.

## Guarantees

- Releases come only from `https://github.com/mrdineshpathro/InstaTrace`.
- `SHA256SUMS.sig` must verify with the pinned Ed25519 publisher key.
- Every asset is checked against the signed `SHA256SUMS` and the signed manifest.
- Archives are extracted with path traversal, size and file-count protection.
- Only the fixed code allow-list in `updater/layout.py` is activated.
- `results/` and `config/` are backed up before install and preserved.
- A failure during verification, extraction, staging, activation or health checks triggers rollback.
- Release notes are inert text and are never executed.
- Auto-install is off by default; checks are safe.
- No `sudo`, no privilege escalation, no shell command from remote metadata.

## Menu

- `[11] Check for Updates` — query GitHub and display versions/notes.
- `[12] Update InstaTrace` — check, download, verify, ask, install and mark restart required.

Startup performs a cached check. Disable it with `--no-update-check` or `check_on_startup: false`.

## Commands

```bash
instatrace --check-updates
instatrace --update
instatrace --update --yes
```

The v7 `instatrace update ...` subcommands are no longer present. Use the two flags above.

## Settings — `config/update.json`

```json
{
  "auto_check": true,
  "check_on_startup": true,
  "check_interval_hours": 24,
  "notify": true,
  "auto_download": false,
  "auto_install": false,
  "ask_before_install": true,
  "auto_backup": true,
  "auto_rollback": true,
  "channel": "stable",
  "retain_backups": 5
}
```

Automatic installation requires **both** `auto_install: true` and `ask_before_install: false`. Even then, the updater verifies the signature before activation.

## State directories

| Path | Purpose |
| --- | --- |
| `updates/` | Downloads, cache, staging, journal, lock |
| `backups/` | Pre-update code/config backups |
| `logs/updater.log` | Update audit log (no secrets) |
| `config/update.json` | Update policy |
| `results/` | User links — never part of an update |

## Recovery

If the process is interrupted mid-install, the next start calls the pending-transaction recovery path before showing the menu. If it cannot recover automatically, restore the newest backup from `backups/` and report the journal path.

## Troubleshooting

- **Signature error:** the release was tampered with or signed by a different key. Do not install it.
- **Missing assets:** the GitHub release must contain both archives, `release-manifest.json`, `SHA256SUMS` and `SHA256SUMS.sig`.
- **Rate limit:** set `INSTATRACE_GITHUB_TOKEN` for a higher GitHub API limit; it is not stored in config.
- **No update found:** confirm `VERSION` and the release tag have the same semantic version.
