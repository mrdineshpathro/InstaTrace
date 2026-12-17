"""Example InstaTrace plugin: public Reddit mentions of a username.

Plugins are plain Python files dropped into ``modules/``. They are loaded at
startup and become available as ``--module reddit_mentions``.

Run it with:

    instatrace scan --username example --module reddit_mentions

Only public search queries are used; nothing is scraped with credentials.
"""

from __future__ import annotations

from instatrace.context import ModuleOutcome, ScanContext
from instatrace.modules.base import BaseModule

QUERY_TEMPLATES = (
    'site:reddit.com "{username}"',
    'site:reddit.com "u/{username}"',
    'site:reddit.com "{username}" instagram',
)


class RedditMentionsModule(BaseModule):
    name = "reddit_mentions"
    label = "Reddit public mentions (example plugin)"
    description = "Search public Reddit pages for the username using the configured engines."

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        queries = [template.format(username=ctx.username) for template in QUERY_TEMPLATES]
        outcome = await ctx.run_queries(self.name, queries)
        if outcome.discovered == 0 and outcome.status == "ok":
            outcome.note("No public Reddit pages referenced this username.")
        return ctx.finish_outcome(outcome)


MODULE = RedditMentionsModule()
