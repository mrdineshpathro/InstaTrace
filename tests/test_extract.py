from __future__ import annotations

import pytest

from instatrace.extract import (
    build_url_record,
    classify_instagram_url,
    dedupe_discovered,
    discover_from_hit,
    extract_external_urls,
    extract_instagram_urls,
    make_discovered_url,
    mentions_username,
    normalize_external_url,
    normalize_url,
    score_match,
)
from instatrace.models import SearchHit


@pytest.mark.parametrize(
    "url,category,shortcode,owner",
    [
        ("https://www.instagram.com/p/ABC123def/", "post", "ABC123def", None),
        ("https://instagram.com/p/ABC123def", "post", "ABC123def", None),
        ("https://www.instagram.com/reel/XYZ987abc/", "reel", "XYZ987abc", None),
        ("https://www.instagram.com/reels/XYZ987abc/", "reel", "XYZ987abc", None),
        ("https://www.instagram.com/tv/TV12345/", "igtv", "TV12345", None),
        ("https://www.instagram.com/cyber_owl_demo/", "profile", None, "cyber_owl_demo"),
        ("https://www.instagram.com/cyber_owl_demo/p/ABC123/", "post", "ABC123", "cyber_owl_demo"),
        ("https://www.instagram.com/cyber_owl_demo/reel/ABC124/", "reel", "ABC124", "cyber_owl_demo"),
        ("https://www.instagram.com/explore/tags/osint/", "hashtag", None, None),
        ("https://www.instagram.com/stories/cyber_owl_demo/123456/", "story", None, "cyber_owl_demo"),
    ],
)
def test_classify_instagram_url(url: str, category: str, shortcode, owner) -> None:
    info = classify_instagram_url(url)
    assert info is not None
    assert info["category"] == category
    assert info["shortcode"] == shortcode
    assert info["owner_username"] == owner
    assert info["normalized"].startswith("https://www.instagram.com/")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/",
        "https://www.instagram.com/explore/",
        "https://www.instagram.com/accounts/login/",
        "https://example.com/p/ABC123/",
        "https://l.instagram.com/?u=https%3A%2F%2Fexample.com",
        "https://www.instagram.com/p/",
        "not a url",
    ],
)
def test_classify_rejects(url: str) -> None:
    assert classify_instagram_url(url) is None


def test_normalisation_strips_tracking_and_wrappers() -> None:
    assert (
        normalize_url("https://www.instagram.com/p/ABC123/?igshid=abc&utm_source=x")
        == "https://www.instagram.com/p/ABC123/"
    )
    assert (
        normalize_url("https://instagram.com/p/ABC123/#comments")
        == "https://www.instagram.com/p/ABC123/"
    )
    assert (
        normalize_url("https://instagr.am/cyber_owl_demo/")
        == "https://www.instagram.com/cyber_owl_demo/"
    )
    assert (
        normalize_url("https://l.instagram.com/?u=https%3A%2F%2Fwww.instagram.com%2Fp%2FWRAPPED1%2F")
        == "https://www.instagram.com/p/WRAPPED1/"
    )
    assert (
        normalize_url("https://m.instagram.com/reel/MOBILE12/")
        == "https://www.instagram.com/reel/MOBILE12/"
    )


def test_external_url_normalisation() -> None:
    assert (
        normalize_external_url("https://Example.org/blog?utm_source=ig&utm_medium=social&id=7")
        == "https://example.org/blog?id=7"
    )
    assert normalize_external_url("https://www.instagram.com/p/ABC123/") is None
    assert normalize_external_url("not-a-url") is None


def test_extract_instagram_urls_from_text() -> None:
    text = (
        "Check https://www.instagram.com/p/ABC123/ and instagram.com/reel/XYZ999/, "
        "also https://www.instagram.com/cyber_owl_demo/. Duplicate: "
        "https://www.instagram.com/p/ABC123/?igshid=1 and trailing punctuation "
        "https://www.instagram.com/p/DEF456/."
    )
    urls = extract_instagram_urls(text)
    assert urls == [
        "https://www.instagram.com/p/ABC123/",
        "https://www.instagram.com/reel/XYZ999/",
        "https://www.instagram.com/cyber_owl_demo/",
        "https://www.instagram.com/p/DEF456/",
    ]
    assert extract_instagram_urls("") == []
    assert extract_instagram_urls("no links here") == []


def test_extract_external_urls() -> None:
    text = "Sources: https://example.org/a, https://example.org/a?utm_source=x and https://instagram.com/p/ABC123/"
    assert extract_external_urls(text) == ["https://example.org/a"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("hello @cyber_owl_demo", True),
        ("cyber_owl_demo posted this", True),
        ("cyber_owl_demo_extra", False),
        ("@cyber_owl_demox", False),
        ("CYBER_OWL_DEMO", True),
        ("Mentioned by @cyber_owl_demo.", True),
        ("credit: cyber_owl_demo.", True),
        ("another handle cyber_owl_demo.x", False),
        ("", False),
    ],
)
def test_mentions_username(text: str, expected: bool) -> None:
    assert mentions_username(text, "cyber_owl_demo") is expected


def test_score_match_rules() -> None:
    assert score_match(target="a", category="post", owner_username="a", blob="", origin="search") == (
        1.0,
        "confirmed",
    )
    assert score_match(target="a", category="profile", owner_username="other", blob="", origin="search")[1] == "unverified"
    assert score_match(target="a", category="post", owner_username=None, blob="@a hi", origin="search")[1] == "probable"
    assert score_match(target="a", category="post", owner_username=None, blob="nothing", origin="search")[1] == "unverified"
    assert score_match(target="a", category="post", owner_username="x", blob="", origin="import:liked") == (
        1.0,
        "confirmed",
    )


def test_make_discovered_url_and_confidence() -> None:
    item = make_discovered_url(
        "https://www.instagram.com/p/ABC123/?igshid=1",
        target="cyber_owl_demo",
        source_url="https://search.example/result",
        query="site:instagram.com/p/",
        engine="fake",
        title="Post by @cyber_owl_demo",
        snippet="A public post",
        module="posts",
    )
    assert item is not None
    assert item.normalized_url == "https://www.instagram.com/p/ABC123/"
    assert item.category == "post"
    assert item.verification == "probable"
    assert item.confidence == pytest.approx(0.6)
    assert item.module == "posts"
    assert item.engine == "fake"

    confirmed = make_discovered_url(
        "https://www.instagram.com/cyber_owl_demo/", target="cyber_owl_demo"
    )
    assert confirmed is not None and confirmed.verification == "confirmed"

    external = make_discovered_url(
        "https://example.org/about", target="cyber_owl_demo", title="cyber_owl_demo profile"
    )
    assert external is not None
    assert external.category == "external"
    assert external.verification == "probable"
    assert external.confidence <= 0.5

    assert make_discovered_url("not-a-url", target="x") is None


def test_discover_from_hit_extracts_embedded_urls() -> None:
    hit = SearchHit(
        title="cyber_owl_demo on Instagram",
        url="https://www.instagram.com/p/PRIMARY1/",
        snippet="Also see https://www.instagram.com/reel/EMBEDDED2/ and @cyber_owl_demo",
        engine="fake",
        query="site:instagram.com",
    )
    items = discover_from_hit(hit, "cyber_owl_demo", module="posts")
    urls = {item.normalized_url for item in items}
    assert "https://www.instagram.com/p/PRIMARY1/" in urls
    assert "https://www.instagram.com/reel/EMBEDDED2/" in urls
    assert all(item.module == "posts" for item in items)


def test_dedupe_discovered_keeps_best_confidence() -> None:
    low = make_discovered_url("https://www.instagram.com/p/ABC123/", target="someone")
    high = make_discovered_url(
        "https://www.instagram.com/p/ABC123/", target="someone", snippet="about @someone"
    )
    assert low and high
    merged = dedupe_discovered([low, high])
    assert len(merged) == 1
    assert merged[0].confidence >= 0.6


def test_build_url_record_timestamp_and_status() -> None:
    from datetime import datetime, timezone

    moment = datetime(2024, 6, 1, tzinfo=timezone.utc)
    record = build_url_record(
        url="https://www.instagram.com/p/ABC123/",
        target="cyber_owl_demo",
        origin="import:liked",
        source_type="authorized-export",
        discovered_at=moment,
        status="authorized",
    )
    assert record is not None
    assert record.verification == "confirmed"
    assert record.status == "authorized"
    assert record.discovered_at == moment
