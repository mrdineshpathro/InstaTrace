"""Template plugin — copy this file to start your own InstaTrace module.

Rename the file (files starting with ``_`` are ignored), change the module
``name`` and the queries, then run:

    instatrace scan --username example --module example_mentions

Only public search queries are used. Keep the ethics rules in docs/ETHICS.md:
no authentication, no CAPTCHA or rate-limit evasion, no private data.
"""

from __future__ import annotations

from instatrace.context import ModuleOutcome, ScanContext
from instatrace.modules.base import BaseModule

QUERY_TEMPLATES = (
    'site:news.ycombinator.com "{username}"',
    '"{username}" instagram -site:instagram.com',
)


class ExampleMentionsModule(BaseModule):
    name = "example_mentions"
    label = "Example mentions plugin (template)"
    description = "Searches two public queries; replace with your own source."

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        queries = [template.format(username=ctx.username) for template in QUERY_TEMPLATES]
        outcome = await ctx.run_queries(self.name, queries)
        if outcome.discovered == 0 and outcome.status == "ok":
            outcome.note("No public pages matched the custom queries.")
        return ctx.finish_outcome(outcome)


MODULE = ExampleMentionsModule()
