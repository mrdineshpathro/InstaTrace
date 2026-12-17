# Architecture

InstaTrace v8 is a small, local-only Python CLI. There is no server, no database, no AI layer and no report renderer.

```text
username
   │
   ├── dorks.py ──► search.py ──► HTTP public search pages
   │                                  │
   │                                  ▼
   │                            search result HTML
   │                                  │
   │                                  ▼
   │                         links.py (strict parse)
   │                                  │
   │             ┌────────────────────┴────────────────────┐
   │             ▼                                         ▼
   │      confirmed URLs                            unverified URLs
   │             │                                         │
   │             ▼                                         ▼
   │      category TXT files                     unverified_links.txt
   │             │
   │             └──► all_instagram_links.txt
   │
   └── imports.py ──► authorized export ──► liked/commented TXT
```

## Modules

| Module | Responsibility |
| --- | --- |
| `instatrace/cli.py` | Argument parsing, startup update check, menu loop, one-shot runs |
| `instatrace/ui.py` | Banner, exact menu, prompts, plain terminal output |
| `instatrace/config.py` | JSON config, environment overrides, validation, path resolution |
| `instatrace/utils.py` | Username validation, safe paths, atomic writes, handle matching |
| `instatrace/dorks.py` | Username-based query templates and depth selection |
| `instatrace/search.py` | DuckDuckGo/Bing/Mojeek clients, parser, rate limiting, block detection |
| `instatrace/links.py` | Host/path allow-list, canonicalization, TXT store, dedupe |
| `instatrace/discovery.py` | Module orchestration and confidence rules |
| `instatrace/imports.py` | Authorized JSON/HTML/ZIP export reader |
| `updater/` | Signed GitHub release checker, downloader, verifier, installer, rollback |

## Trust boundaries

- **Search HTML and snippets are untrusted.** They are parsed in memory, truncated, and never written except for a validated Instagram URL.
- **Exports are untrusted.** They are bounded, read as text, checked for ZIP traversal and filtered to Instagram post/Reel URLs.
- **Release metadata is untrusted.** Release notes are displayed but never executed. Packages require Ed25519 + SHA-256 verification.
- **Instagram is never contacted during discovery.** There is no login, session, GraphQL call or HTML profile scrape.
- **User data is outside the update allow-list.** `updater/layout.py` activates only fixed code paths; `results/` and `config/` are preserved and backed up separately.

## Persistence

Each account has a directory under `results/`. `LinkStore` creates all eight files, appends confirmed URLs immediately with `fsync`, rebuilds `all_instagram_links.txt` atomically and loads legacy `all` entries without losing them. `[10]` rewrites every file in normalized form.

## Failure handling

- HTTP failures become per-provider errors, not fabricated results.
- A block stops that provider; there is no CAPTCHA solving or proxy rotation.
- Invalid URLs are rejected before storage.
- Update installs are locked, journaled, backed up and automatically rolled back on failure.
- No telemetry, analytics or remote logging exists.
