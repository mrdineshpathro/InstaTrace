"""Discovery orchestration: dorks -> search results -> strict URL filtering."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .config import AppConfig
from .dorks import MODULE_LABELS, render_queries
from .links import LinkStore, ParsedLink, extract_instagram_links
from .search import SearchClient, SearchOutcome
from .utils import mentions_username, normalise_username

COMMENT_EVIDENCE_RE = re.compile(r"\bcomment(?:ed|s|ing)?\b", re.IGNORECASE)

Progress = Callable[[str], None]
OutcomeCallback = Callable[[SearchOutcome], None]


@dataclass
class DiscoveryStats:
    module: str
    queries: int = 0
    results: int = 0
    added: int = 0
    skipped: int = 0
    unverified: int = 0
    invalid: int = 0
    blocked: int = 0
    errors: int = 0

    @property
    def ok(self) -> bool:
        return self.added > 0 or self.skipped > 0

    def line(self) -> str:
        parts = [
            f"{self.added} new",
            f"{self.skipped} already saved",
            f"{self.unverified} unverified",
        ]
        if self.blocked:
            parts.append(f"{self.blocked} provider block(s)")
        if self.errors:
            parts.append(f"{self.errors} request error(s)")
        return f"{MODULE_LABELS.get(self.module, self.module)}: " + " · ".join(parts)


class Discoverer:
    """Runs one discovery module without ever touching Instagram directly."""

    def __init__(
        self,
        config: AppConfig,
        store: LinkStore,
        username: str,
        client: SearchClient | None = None,
    ):
        self.config = config
        self.store = store
        self.username = username
        self.target = normalise_username(username)
        self.client = client or SearchClient(config)

    def _save(self, url: str, category: str, *, confirmed: bool, stats: DiscoveryStats) -> None:
        outcome = self.store.add(url, category, confirmed=confirmed)
        if outcome == "added":
            stats.added += 1
            if not confirmed:
                stats.unverified += 1
        elif outcome == "invalid":
            stats.invalid += 1
        else:
            stats.skipped += 1

    def _classify(
        self,
        parsed: ParsedLink,
        module: str,
        blob: str,
        query: str,
        stats: DiscoveryStats,
    ) -> None:
        mentioned = mentions_username(blob, self.username)
        comment_evidence = module == "comments" and (
            bool(COMMENT_EVIDENCE_RE.search(blob)) or "comment" in query.lower()
        )
        own = parsed.owner == self.target

        if module == "profile":
            if parsed.kind == "profile" and own:
                self._save(parsed.url, "profile", confirmed=True, stats=stats)
            # A post/reel URL is not a profile link; other profiles are not saved.
            return

        if module in {"posts", "reels"}:
            expected = "post" if module == "posts" else "reel"
            if parsed.kind != expected:
                if parsed.kind == "profile" and own:
                    self._save(parsed.url, "profile", confirmed=True, stats=stats)
                return
            if own:
                self._save(parsed.url, expected, confirmed=True, stats=stats)
            elif parsed.owner is None and mentioned:
                self._save(parsed.url, expected, confirmed=False, stats=stats)
            return

        if module == "mentions":
            if parsed.kind == "profile" and own:
                self._save(parsed.url, "profile", confirmed=True, stats=stats)
                return
            if parsed.kind not in {"post", "reel"}:
                return
            if own:
                self._save(parsed.url, parsed.kind, confirmed=True, stats=stats)
            elif mentioned:
                self._save(parsed.url, "mention", confirmed=True, stats=stats)
            elif parsed.owner is None:
                self._save(parsed.url, "mention", confirmed=False, stats=stats)
            return

        if module == "comments":
            if parsed.kind == "profile" and own:
                self._save(parsed.url, "profile", confirmed=True, stats=stats)
                return
            if parsed.kind not in {"post", "reel"}:
                return
            if comment_evidence:
                self._save(parsed.url, "commented", confirmed=True, stats=stats)
            elif mentioned and parsed.owner is None:
                self._save(parsed.url, "commented", confirmed=False, stats=stats)

    async def run(self, module: str, progress: Progress | None = None) -> DiscoveryStats:
        say = progress or (lambda _message: None)
        queries = render_queries(self.username, module, self.config.depth)
        stats = DiscoveryStats(module=module, queries=len(queries))
        requests = [(engine, query) for engine in self.config.providers for query in queries]

        def on_outcome(outcome: SearchOutcome) -> None:
            if outcome.status == "blocked":
                say(f"  ! {outcome.engine}: provider asked for verification; stopped (no bypass).")
            elif outcome.status == "error":
                say(f"  ! {outcome.engine}: {outcome.error or 'request failed'} for {outcome.query}")
            else:
                say(f"  · {outcome.engine}: {len(outcome.hits)} result(s)")

        outcomes = await self.client.search_many(requests, progress=on_outcome)
        seen_urls: set[tuple[str, str | None]] = set()
        for outcome in outcomes:
            if outcome.status == "blocked":
                stats.blocked += 1
                continue
            if outcome.status == "error":
                stats.errors += 1
                continue
            for hit in outcome.hits:
                stats.results += 1
                blob = " ".join((hit.title, hit.snippet, hit.url))
                candidates = extract_instagram_links(blob)
                for candidate in candidates:
                    key = (candidate.url, candidate.owner)
                    if key in seen_urls:
                        continue
                    seen_urls.add(key)
                    self._classify(candidate, module, blob, outcome.query, stats)
        return stats

    async def run_all(self, progress: Progress | None = None) -> list[DiscoveryStats]:
        results: list[DiscoveryStats] = []
        for module in ("profile", "posts", "reels", "mentions", "comments"):
            if progress:
                progress(f"\n[{MODULE_LABELS[module]}]")
            results.append(await self.run(module, progress=progress))
        return results


__all__ = ["COMMENT_EVIDENCE_RE", "Discoverer", "DiscoveryStats"]
