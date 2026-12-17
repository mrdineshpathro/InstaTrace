# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 8.0.x | ✅ |
| 7.0.x | security fixes only |
| < 7.0 | ❌ |

## Reporting a vulnerability

Use GitHub's **Security → Report a vulnerability** form on
[github.com/mrdineshpathro/InstaTrace](https://github.com/mrdineshpathro/InstaTrace/security/advisories/new).
Do not open a public issue for an exploitable problem.

Include the InstaTrace version (`instatrace --version`), OS/Python version, a
minimal reproduction with no real usernames or exports, impact and any suggested
fix. Expect an initial response within seven days.

## In scope

- path traversal in usernames, export ZIP handling or release archives;
- unsafe deserialization or command execution from imports or release metadata;
- URL validation bypass that writes a non-Instagram or tracking-bearing URL;
- storage of PII, comment text, bios, emails, phone numbers or media;
- updater bypass: unsigned package, checksum/signature confusion, downgrade,
  concurrent install, activation outside the allow-list, or overwriting
  `results/` and `config/`;
- credential or token leakage in config, logs or terminal output;
- dependency vulnerabilities reachable through normal use.

## Out of scope

- search-engine rate limits, blocks or CAPTCHA pages;
- the completeness/accuracy of public search indexes;
- Instagram account restrictions;
- attacks that require control of the local machine or the user's account.

## Security design

- **No credentials.** InstaTrace never asks for an Instagram password, cookie,
  session token or 2FA code.
- **Strict URL allow-list.** Only `instagram.com`/`www.instagram.com` profile,
  post and Reel paths are stored. Query strings, fragments and tracking
  parameters are removed; non-Instagram URLs are rejected.
- **No private access.** There is no login flow, browser automation, CAPTCHA
  solver, proxy rotation for evasion or private-endpoint call.
- **No PII by design.** Search titles/snippets are held in memory only to locate
  a URL; they are never written. Output files contain URLs only.
- **Untrusted inputs.** Search HTML, exports and release notes are bounded and
  parsed safely. ZIPs reject `..`, absolute paths, symlinks, oversized members
  and non-text files.
- **Signed updates.** Ed25519 over signed `SHA256SUMS` + SHA-256 of every asset;
  fixed activation allow-list; locked, journaled, backed-up installs with
  automatic rollback; no shell execution from remote metadata; no sudo.
- **Opt-in auto-install.** Defaults are check-only. Both an explicit setting and
  signature verification are required.
- **Local only.** No telemetry, analytics, remote logging or uploads.

## Hardening

- Keep `results/` and `config/config.json` out of version control (ignored).
- Run in a virtual environment; never `sudo pip`.
- Keep the update signing key offline. Rotating it requires a documented trust
  transition because installed clients pin the public key.
- Keep `INSTATRACE_GITHUB_TOKEN` in the environment, never in config.
- Review `logs/updater.log` after an update; it records hashes/key ids but no
  key material.
