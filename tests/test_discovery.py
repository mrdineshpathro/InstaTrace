from __future__ import annotations

import asyncio

from instatrace.discovery import Discoverer
from instatrace.links import LinkStore
from instatrace.search import SearchHit, SearchOutcome


class FakeSearch:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []

    async def search_many(self, requests, progress=None):
        self.requests.extend(requests)
        outcomes = []
        for engine, query in requests:
            hits = self.hits_for(query)
            outcome = SearchOutcome(engine, query, hits)
            if progress:
                progress(outcome)
            outcomes.append(outcome)
        return outcomes

    @staticmethod
    def hits_for(query: str) -> list[SearchHit]:
        if "site:instagram.com/p/" in query:
            return [
                SearchHit(
                    "Alice post",
                    "https://www.instagram.com/alice/p/OWNPOST1/?igsh=tracking",
                    "Alice shared a post",
                    "fake",
                    query,
                ),
                SearchHit(
                    "No owner",
                    "https://www.instagram.com/p/AMBIG001/",
                    "Alice was tagged here",
                    "fake",
                    query,
                ),
                SearchHit(
                    "Someone else",
                    "https://www.instagram.com/bob/p/FOREIGN1/",
                    "Bob posted this",
                    "fake",
                    query,
                ),
            ]
        if "site:instagram.com/reel/" in query:
            return [
                SearchHit(
                    "Alice reel",
                    "https://www.instagram.com/alice/reels/OWNREEL1/",
                    "Alice posted a Reel",
                    "fake",
                    query,
                )
            ]
        if "commented" in query:
            return [
                SearchHit(
                    "Comment",
                    "https://www.instagram.com/bob/p/COMMENT1/",
                    "@alice commented on this post",
                    "fake",
                    query,
                )
            ]
        if "mentioned" in query:
            return [
                SearchHit(
                    "Mention",
                    "https://www.instagram.com/bob/p/MENTION1/",
                    "@alice was mentioned",
                    "fake",
                    query,
                ),
                SearchHit(
                    "Profile",
                    "https://www.instagram.com/alice/",
                    "Alice on Instagram",
                    "fake",
                    query,
                ),
            ]
        return [
            SearchHit(
                "Profile",
                "https://www.instagram.com/alice/",
                "Alice on Instagram",
                "fake",
                query,
            ),
            SearchHit(
                "Someone else",
                "https://www.instagram.com/bob/",
                "Bob on Instagram",
                "fake",
                query,
            ),
        ]


def test_discovery_classifies_strictly_and_keeps_unverified_separate(config) -> None:
    store = LinkStore(config.output_dir, "alice")
    fake = FakeSearch()
    settings = config.with_overrides(depth="standard", providers=("duckduckgo",))
    stats = asyncio.run(Discoverer(settings, store, "alice", client=fake).run_all())
    assert [item.module for item in stats] == ["profile", "posts", "reels", "mentions", "comments"]

    assert store.file_path("profile").read_text().splitlines() == ["https://www.instagram.com/alice/"]
    assert store.file_path("post").read_text().splitlines() == ["https://www.instagram.com/p/OWNPOST1/"]
    assert store.file_path("reel").read_text().splitlines() == ["https://www.instagram.com/reel/OWNREEL1/"]
    assert store.file_path("mention").read_text().splitlines() == ["https://www.instagram.com/p/MENTION1/"]
    assert store.file_path("commented").read_text().splitlines() == ["https://www.instagram.com/p/COMMENT1/"]
    assert store.file_path("unverified").read_text().splitlines() == ["https://www.instagram.com/p/AMBIG001/"]
    all_lines = (store.directory / "all_instagram_links.txt").read_text().splitlines()
    assert "https://www.instagram.com/p/AMBIG001/" not in all_lines
    assert "https://www.instagram.com/p/FOREIGN1/" not in all_lines
    assert "https://www.instagram.com/bob/" not in all_lines
    assert len(all_lines) == 5


def test_discovery_reports_blocks_and_errors_without_output(config) -> None:
    class BlockedSearch:
        async def search_many(self, requests, progress=None):
            outcomes = [
                SearchOutcome("duckduckgo", requests[0][1], status="blocked", error="captcha"),
                SearchOutcome("bing", requests[0][1], status="error", error="offline"),
            ]
            if progress:
                for outcome in outcomes:
                    progress(outcome)
            return outcomes

    store = LinkStore(config.output_dir, "alice")
    stats = asyncio.run(Discoverer(config, store, "alice", client=BlockedSearch()).run("profile"))
    assert stats.results == 0
    assert stats.added == 0
    assert stats.blocked == 1
    assert stats.errors == 1
    assert (store.directory / "all_instagram_links.txt").read_text() == ""


def test_discovery_depth_controls_number_of_requests(config) -> None:
    fake = FakeSearch()
    store = LinkStore(config.output_dir, "alice")
    asyncio.run(Discoverer(config, store, "alice", client=fake).run("profile"))
    assert len(fake.requests) == 1  # quick depth, one provider
    deeper = config.with_overrides(depth="deep", providers=("duckduckgo", "bing"))
    fake.requests.clear()
    asyncio.run(Discoverer(deeper, store, "alice", client=fake).run("profile"))
    assert len(fake.requests) == 6  # three queries x two providers


def test_foreign_owned_posts_are_not_saved(config) -> None:
    store = LinkStore(config.output_dir, "alice")
    discoverer = Discoverer(config, store, "alice", client=FakeSearch())
    stats = asyncio.run(discoverer.run("posts"))
    assert stats.added == 2  # own post + one unverified no-owner post
    assert "FOREIGN1" not in (store.directory / "all_instagram_links.txt").read_text()
