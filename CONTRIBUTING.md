# Contributing to InstaTrace

Thanks for helping improve InstaTrace. The project is intentionally small,
dependency-light and test-first.

## Ground rules

- Public or explicitly authorized data only. Never add authentication,
  cookie/session handling, CAPTCHA solving, proxy rotation for evasion, or
  private-content scraping. Such pull requests are rejected.
- No telemetry, no upload of reports, no third-party analytics.
- Every network feature must be testable with `httpx.MockTransport`.
- No placeholder implementations or fabricated sample data.

## Development setup

```bash
git clone https://github.com/mrdineshpathro/InstaTrace.git
cd InstaTrace
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
```

## Before opening a pull request

```bash
ruff check .
pytest -q
instatrace --help
instatrace dorks --username ci_smoke_test --engine manual --output-dir /tmp/it-ci
```

- Add tests for new parsers, modules or CLI behaviour.
- Keep modules deterministic and offline-testable.
- Update `README.md`, `docs/` and `CHANGELOG.md` when behaviour changes.
- Regenerate the sample report if the HTML template or output layout changed:
  `python3 scripts/make_sample_report.py`.
- Never commit `config/config.toml`, `results/`, `database/*.db`, API keys or
  real export data.

## Adding a search provider

1. Subclass `instatrace.search.base.SearchProvider` in `search/providers.py`.
2. Set `name`, `display_name`, `requires_key` and implement `dork_url()` and
   `search()`.
3. Return `SearchResult` with an honest status (`ok`, `empty`, `blocked`,
   `error`, `skipped`); never raise for HTTP failures.
4. Do not attempt to bypass CAPTCHAs or rate limits.
5. Add parser tests with a saved HTML/JSON fixture and a `MockTransport` test.
6. Register keys through `config.PROVIDER_ENV_KEYS` and document them.

## Adding a discovery module

Subclass `instatrace.modules.base.BaseModule`, implement `async run(ctx)`, and
add the class to `BUILTIN_MODULE_CLASSES` (or ship it as a plugin in `modules/`).
Use `ctx.run_queries()`/`ctx.run_dorks()` for searching and `ctx.add_urls()` for
storage so confidence, deduplication and reporting keep working.

## Code style

- Python 3.10+, type hints, `from __future__ import annotations`.
- `ruff` defaults from `pyproject.toml` (line length 120).
- Comments explain *why*, not *what*.
- Errors that users can act on should become notes, not stack traces.

## Security issues

Do not open a public issue. Follow [`SECURITY.md`](SECURITY.md).

## License

By contributing you agree your work is licensed under the MIT License.
