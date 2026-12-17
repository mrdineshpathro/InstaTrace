# InstaTrace plugins

Any `.py` file in this folder (except files starting with `_`) is loaded at
startup. A plugin exports either:

- `MODULE` — one `BaseModule` instance or subclass, or
- `MODULES` — a list of them.

Loaded modules become available as `--module <name>` and are included in
`--module all`. Plugin errors are printed at startup and never prevent the CLI
from running.

## Example

A copy-ready template lives in `_example_plugin.py` (the leading underscore keeps
it disabled until you rename and edit it).

```python
from instatrace.context import ModuleOutcome, ScanContext
from instatrace.modules.base import BaseModule


class ExampleModule(BaseModule):
    name = "example_mentions"
    label = "Example public mentions"

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        queries = [
            'site:example.com "{u}"'.format(u=ctx.username),
            '"{u}" example'.format(u=ctx.username),
        ]
        outcome = await ctx.run_queries(self.name, queries)
        return ctx.finish_outcome(outcome)


MODULE = ExampleModule()
```

`ctx` provides:

| Member | Purpose |
| --- | --- |
| `username`, `scan_id`, `config`, `db`, `workspace` | scan state |
| `client`, `rate_limiter` | shared, rate-limited async HTTP client |
| `run_dorks(module)` | run a built-in dork group |
| `run_queries(module, queries)` | run arbitrary public search queries |
| `add_urls(items, module)` | normalise/persist URLs (returns new count) |
| `record_import(result)` | record an authorized import |
| `log()`, `announce()`, `warn()`, `emit()` | logging and UI events |
| `finish_outcome(outcome)` | register the module result |

For custom URL extraction, use `instatrace.extract.make_discovered_url()` and
`ctx.add_urls()`. For custom files, write through `ctx.workspace` so atomic
writes and archive rules are preserved.

## Shipped example

`reddit_mentions.py` searches public Reddit pages for the handle:

```bash
instatrace scan -u example -m reddit_mentions
```

## Safety

Plugin files are ordinary Python and run with your user permissions. Only add
plugins you have reviewed. Plugins must follow the project's ethics: public or
explicitly authorized data only, no authentication, no CAPTCHA/rate-limit
evasion, no uploads.
