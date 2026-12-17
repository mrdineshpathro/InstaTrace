from __future__ import annotations

import asyncio

import httpx
import pytest

from instatrace.search import (
    SearchClient,
    looks_blocked,
    parse_results,
    unwrap_href,
)
from tests.conftest import load_fixture


def test_duckduckgo_parser_and_redirect() -> None:
    hits = parse_results("duckduckgo", load_fixture("ddg.html"), "alice")
    assert len(hits) == 2
    assert hits[0].url == "https://www.instagram.com/p/DEMOddg001/"
    assert hits[1].url == "https://www.instagram.com/reel/DEMOddg002/"
    assert "cyber_owl_demo" in hits[0].snippet


def test_bing_parser_decodes_redirect_without_following_it() -> None:
    hits = parse_results("bing", load_fixture("bing.html"), "alice")
    assert [hit.url for hit in hits] == [
        "https://www.instagram.com/p/DEMObing1/",
        "https://www.instagram.com/reel/DEMObing2/",
    ]


def test_mojeek_parser() -> None:
    hits = parse_results("mojeek", load_fixture("mojeek.html"), "alice")
    assert [hit.url for hit in hits] == [
        "https://www.instagram.com/p/DEMOmjk01/",
        "https://www.instagram.com/cyber_owl_demo/",
    ]


def test_blocked_detection() -> None:
    assert looks_blocked(429, "")
    assert looks_blocked(403, "")
    assert looks_blocked(200, load_fixture("captcha.html"))
    assert not looks_blocked(200, load_fixture("ddg.html"))


def test_unknown_engine_or_redirect_is_handled() -> None:
    with pytest.raises(ValueError):
        parse_results("google", "<html></html>", "alice")
    assert unwrap_href("https://example.com/x", "duckduckgo") == "https://example.com/x"


def test_search_client_parses_with_mock_transport(config) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host in {"html.duckduckgo.com", "lite.duckduckgo.com"}
        return httpx.Response(200, text=load_fixture("ddg.html"))

    client = SearchClient(config, transport=httpx.MockTransport(handler))
    outcome = asyncio.run(client.search("duckduckgo", '"alice" site:instagram.com'))
    assert outcome.status == "ok"
    assert len(outcome.hits) == 2


def test_search_client_reports_http_failure_without_fabricating(config) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="temporary failure")

    client = SearchClient(config.with_overrides(retries=0), transport=httpx.MockTransport(handler))
    outcome = asyncio.run(client.search("duckduckgo", "query"))
    assert outcome.status == "error"
    assert outcome.hits == []
    assert "500" in outcome.error


def test_search_client_stops_on_blocked_provider(config) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="slow down")

    client = SearchClient(config.with_overrides(retries=3), transport=httpx.MockTransport(handler))
    outcome = asyncio.run(client.search("bing", "query"))
    assert outcome.status == "blocked"
    assert outcome.hits == []


def test_results_are_bounded_by_max_hits(config) -> None:
    rows = "".join(
        f'<li class="b_algo"><h2><a href="https://www.instagram.com/p/CODE{i:04d}/">x</a></h2></li>'
        for i in range(30)
    )
    body = f"<html><body>{rows}</body></html>"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    client = SearchClient(
        config.with_overrides(max_hits=5, providers=("bing",)),
        transport=httpx.MockTransport(handler),
    )
    outcome = asyncio.run(client.search("bing", "q"))
    assert len(outcome.hits) == 5
