"""Dork-driven discovery modules (posts, reels, mentions, comments, hashtags)."""

from __future__ import annotations

from ..context import ModuleOutcome, ScanContext
from .base import BaseModule, merge_outcome


class DorkSearchModule(BaseModule):
    """Run one dork group and store every discovered URL."""

    dork_module: str = ""
    empty_hint: str = ""

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        outcome = ModuleOutcome(name=self.name)
        child = await ctx.run_dorks(self.dork_module or self.name)
        merge_outcome(outcome, child)
        if outcome.discovered == 0 and self.empty_hint and outcome.status in {"ok", "skipped"}:
            outcome.note(self.empty_hint)
        if outcome.status == "ok" and outcome.queries == 0 and not outcome.notes:
            outcome.note("No queries were executed for this module.")
        return ctx.finish_outcome(outcome)


class PostsModule(DorkSearchModule):
    name = "posts"
    label = "Public post discovery"
    description = "Find publicly indexed /p/ posts that reference the username."
    dork_module = "posts"
    empty_hint = (
        "No indexed public posts were found. Posts may be private, deleted, or simply "
        "not indexed by the selected search engines."
    )


class ReelsModule(DorkSearchModule):
    name = "reels"
    label = "Public Reel discovery"
    description = "Find publicly indexed /reel/ videos that reference the username."
    dork_module = "reels"
    empty_hint = "No indexed public Reels were found for this username."


class MentionsModule(DorkSearchModule):
    name = "mentions"
    label = "Public mentions and tagged content"
    description = "Find pages where the username is mentioned, tagged or credited publicly."
    dork_module = "mentions"
    empty_hint = (
        "No public mentions or tags were indexed. The account may not be tagged anywhere "
        "publicly, or the engines returned nothing."
    )


class CommentsModule(DorkSearchModule):
    name = "comments"
    label = "Publicly indexed comment discovery"
    description = (
        "Find public search snippets that associate the username with comment pages. "
        "Snippets are unverified and never treated as complete comment history."
    )
    dork_module = "comments"
    empty_hint = (
        "No publicly indexed comment pages were found. Search engines almost never index "
        "individual Instagram comments; use an authorized data export for comment history."
    )


class HashtagsModule(DorkSearchModule):
    name = "hashtags"
    label = "Public hashtag discovery"
    description = "Find public hashtag pages and posts that reference the username."
    dork_module = "hashtags"
    empty_hint = "No public hashtag associations were indexed for this username."


class ExternalMentionsModule(DorkSearchModule):
    name = "external"
    label = "External public mentions"
    description = "Find non-Instagram pages that publicly reference the username."
    dork_module = "external"
    empty_hint = "No external public pages reference this username in the selected engines."


__all__ = [
    "CommentsModule",
    "DorkSearchModule",
    "ExternalMentionsModule",
    "HashtagsModule",
    "MentionsModule",
    "PostsModule",
    "ReelsModule",
]
