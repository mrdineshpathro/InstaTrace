# Changelog

All notable changes to InstaTrace are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] — 2026-01-17

First public release.

### Added

- **Interactive terminal** with an ASCII banner, developer card and a 12-option
  menu covering profile discovery, dorks, posts, Reels, mentions, indexed
  comments, authorized likes/comments imports, URL validation, run-all, report
  browsing and exit.
- **Typer CLI** with `scan`, `dorks`, `import`, `history`, `report`, `export`,
  `validate`, `extract`, `providers`, `config` and `menu` commands, plus
  `--version` and rich `--help` output.
- **Dork generator** with 22 curated Google-style queries covering profiles,
  posts, Reels, mentions/tags, comments, hashtags and off-platform mentions,
  rendered per engine with ready-to-open URLs.
- **Search providers**: DuckDuckGo (HTML + lite endpoints), Bing, Mojeek,
  Google Programmable Search, Brave Search API and SerpAPI. Every provider
  reports `ok`, `empty`, `blocked`, `error`, `skipped` or `manual`; CAPTCHAs and
  rate limits are never bypassed.
- **Manual mode** that only generates dork URLs for the user to open, plus
  `extract` to import URLs from a pasted list or a saved results page.
- **Public profile discovery** through Instagram's public web profile JSON
  endpoint with an Open Graph HTML fallback; private and missing accounts are
  labelled instead of guessed.
- **Authorized data-export parser** for JSON, HTML, ZIP and extracted folders,
  producing liked post/Reel URLs, commented post URLs, comment text and
  timestamps — with safe ZIP extraction and duplicate merging.
- **URL engine** that normalises URLs, strips tracking parameters, classifies
  profiles/posts/Reels/IGTV/stories/hashtags/external links, de-duplicates,
  assigns confidence and separates confirmed/probable/unverified results.
- **SQLite database** with scans, URLs, many-to-many scan links, sources,
  queries, imports, comment records and profiles; interrupted scans can be
  resumed with `--resume`.
- **Offline HTML dashboard** (dark cybersecurity theme) with statistics,
  profile card, searchable/sortable/filterable URL table, source links,
  verification badges, comment and import sections, and CSV/JSON export
  buttons. No external assets or telemetry.
- **Result folder automation** with archival of previous scans into
  `archive/<UTC timestamp>/` so nothing is ever overwritten.
- **Reports and exports**: `report.html`, `profile.json`, `scan_results.csv`
  (plus JSON/TXT export via CLI), per-category link files, `dorks.txt`,
  `public_comments.json` and `scan.log`.
- **Plugin system** loading `modules/*.py`, with a working `reddit_mentions`
  example.
- **Installers** for Kali/Debian and Termux, MIT license, GitHub Actions test
  workflow, 196 unit tests, documentation and a synthetic sample report.

### Security

- No Instagram authentication, session cookies or password handling.
- API keys are read from environment variables first and stored with `0600`
  permissions when written to `config/config.toml`.
- Reports never leave the machine; nothing is uploaded by default.
- ZIP exports are validated against path traversal and size limits.
- Usernames and filesystem paths are validated before use.

[1.0.0]: https://github.com/mrdineshpathro/InstaTrace/releases/tag/v1.0.0
