# Contributing to InstaTrace

InstaTrace is intentionally small: a TXT-only CLI, three HTTP/HTML libraries and
a signed updater. Please keep it that way.

## Ground rules

- Public or explicitly authorized data only.
- Never add login/session handling, CAPTCHA solving, proxy rotation for evasion,
  private-content scraping, media downloading, a database, AI models or a web
  dashboard.
- No telemetry or third-party analytics.
- Network features must be testable with `httpx.MockTransport` and canned HTML.
- No fabricated results, placeholder implementations or sample PII.

## Setup

```bash
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e . --no-deps
```

## Before a pull request

```bash
ruff check .
pytest -q
python main.py --version
python main.py --username example_user --module profile --no-update-check --depth quick
```

The last command requires network access and may legitimately return no results.
Never commit real result data or an Instagram export.

## Adding a provider

1. Add a parser branch in `instatrace/search.py` using a public HTML endpoint only.
2. Return `SearchHit` values with the real provider name and query.
3. Detect blocks/CAPTCHA and return `SearchOutcome(status="blocked")`.
4. Add a saved HTML fixture and a `MockTransport` test.
5. Add the provider to `PROVIDER_NAMES` and document it.

Do not add API-key providers, browser automation or anything that evades access
controls. Rate limits must remain per-provider.

## Changing output

The eight filenames and URL-only format are part of the contract. If you change
canonicalization, update `tests/test_links.py`, the README and `CHANGELOG.md`.
Never merge unverified links into `all_instagram_links.txt`.

## Updater changes

Any change to signing, extraction, activation paths, backups or rollback needs a
test in `tests/test_updater.py`. The release must remain installable only after
signature and checksum verification.

## Style

Python 3.10+, type hints, `from __future__ import annotations`; `ruff` line
length 120. Comments explain *why*. User-facing errors should be actionable.

Security issues: follow [`SECURITY.md`](SECURITY.md), not a public issue.

By contributing you agree your work is MIT licensed.
