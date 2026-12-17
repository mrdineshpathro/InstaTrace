from __future__ import annotations

import httpx
import pytest

from instatrace.search import (
    BingProvider,
    BraveProvider,
    DuckDuckGoProvider,
    GoogleCSEProvider,
    ManualProvider,
    MojeekProvider,
    SerpApiProvider,
    build_provider,
    known_providers,
    parse_bing,
    parse_duckduckgo,
    parse_duckduckgo_lite,
    parse_mojeek,
)
from instatrace.search.providers import decode_bing_url, looks_blocked

from .conftest import fixture_path, load_fixture, load_json_fixture


def client_for(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_parsing_ddg_html() -> None:
    rows = parse_duckduckgo(load_fixture("ddg.html"))
    assert len(rows) == 2
    title, url, snippet = rows[0]
    assert "cyber_owl_demo" in title
    assert url == "https://www.instagram.com/p/DEMOddg001/"
    assert "OSINT hygiene" in snippet
    assert rows[1][1] == "https://www.instagram.com/reel/DEMOddg002/"


def test_parsing_ddg_lite() -> None:
    rows = parse_duckduckgo_lite(load_fixture("ddg_lite.html"))
    assert rows
    assert rows[0][1] == "https://www.instagram.com/p/DEMOlite1/"
    assert "cyber_owl_demo" in rows[0][2]


def test_parsing_bing_and_decoding() -> None:
    rows = parse_bing(load_fixture("bing.html"))
    assert len(rows) == 2
    assert rows[0][1] == "https://www.instagram.com/p/DEMObing1/"
    assert rows[1][1] == "https://www.instagram.com/reel/DEMObing2/"


def test_decode_bing_url_variants() -> None:
    assert decode_bing_url("https://www.instagram.com/p/ABC123/") == "https://www.instagram.com/p/ABC123/"
    assert decode_bing_url("https://www.bing.com/ck/a?u=a1nonsense") == "https://www.bing.com/ck/a?u=a1nonsense"
    encoded = "a1" + __import__("base64").urlsafe_b64encode(b"https://example.com/x").decode().rstrip("=")
    assert decode_bing_url(f"https://www.bing.com/ck/a?u={encoded}") == "https://example.com/x"


def test_parsing_mojeek() -> None:
    rows = parse_mojeek(load_fixture("mojeek.html"))
    assert len(rows) == 2
    assert rows[0][1] == "https://www.instagram.com/p/DEMOmjk01/"


def test_looks_blocked() -> None:
    assert looks_blocked(load_fixture("captcha.html"))
    assert not looks_blocked("<html>normal results</html>")


async def test_duckduckgo_search(config) -> None:
    provider = DuckDuckGoProvider(config)
    assert provider.availability() == (True, "ready")
    assert "duckduckgo.com" in provider.dork_url("site:instagram.com")
    client = client_for(lambda request: httpx.Response(200, text=load_fixture("ddg.html")))
    async with client:
        result = await provider.search(client, "site:instagram.com", limit=10)
    assert result.status == "ok"
    assert result.count == 2
    assert result.engine == "duckduckgo"
    assert result.hits[0].query == "site:instagram.com"


async def test_duckduckgo_falls_back_to_lite(config) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "lite.duckduckgo.com" in str(request.url):
            return httpx.Response(200, text=load_fixture("ddg_lite.html"))
        return httpx.Response(200, text="")

    provider = DuckDuckGoProvider(config)
    client = client_for(handler)
    async with client:
        result = await provider.search(client, "site:instagram.com")
    assert result.status == "ok"
    assert result.hits[0].url.endswith("DEMOlite1/")


async def test_duckduckgo_blocked(config) -> None:
    provider = DuckDuckGoProvider(config)
    client = client_for(lambda request: httpx.Response(403, text="blocked"))
    async with client:
        result = await provider.search(client, "query")
    assert result.status == "blocked"
    assert "never" in result.error.lower()


async def test_duckduckgo_captcha_page(config) -> None:
    provider = DuckDuckGoProvider(config)
    client = client_for(lambda request: httpx.Response(200, text=load_fixture("captcha.html")))
    async with client:
        result = await provider.search(client, "query")
    assert result.status in {"blocked", "empty"}


async def test_bing_search(config) -> None:
    provider = BingProvider(config)
    client = client_for(lambda request: httpx.Response(200, text=load_fixture("bing.html")))
    async with client:
        result = await provider.search(client, "cyber_owl_demo", limit=5)
    assert result.status == "ok"
    assert result.count == 2


async def test_mojeek_search(config) -> None:
    provider = MojeekProvider(config)
    client = client_for(lambda request: httpx.Response(200, text=load_fixture("mojeek.html")))
    async with client:
        result = await provider.search(client, "cyber_owl_demo")
    assert result.count == 2


async def test_google_requires_keys(config) -> None:
    provider = GoogleCSEProvider(config)
    ok, reason = provider.availability()
    assert not ok
    assert "INSTATRACE_GOOGLE_API_KEY" in reason
    client = client_for(lambda request: httpx.Response(200, json={}))
    async with client:
        result = await provider.search(client, "q")
    assert result.status == "skipped"


async def test_google_search(config) -> None:
    configured = config.with_overrides(api_keys={"google_api_key": "key", "google_cx": "cx"})
    provider = GoogleCSEProvider(configured)
    assert provider.availability() == (True, "ready")
    payload = {
        "items": [
            {"title": "Post", "link": "https://www.instagram.com/p/GOOG001/", "snippet": "cyber_owl_demo"},
            {"title": "Reel", "link": "https://www.instagram.com/reel/GOOG002/", "snippet": "demo"},
        ]
    }
    client = client_for(lambda request: httpx.Response(200, json=payload))
    async with client:
        result = await provider.search(client, "site:instagram.com", limit=5)
    assert result.status == "ok"
    assert result.count == 2
    assert result.hits[0].engine == "google"


async def test_google_quota_error(config) -> None:
    configured = config.with_overrides(api_keys={"google_api_key": "key", "google_cx": "cx"})
    provider = GoogleCSEProvider(configured)
    client = client_for(lambda request: httpx.Response(403, json={"error": "quota"}))
    async with client:
        result = await provider.search(client, "q")
    assert result.status == "blocked"
    assert "quota" in result.error.lower()


async def test_brave_requires_and_searches(config) -> None:
    assert BraveProvider(config).availability()[0] is False
    configured = config.with_overrides(api_keys={"brave_api_key": "secret"})
    provider = BraveProvider(configured)
    payload = {"web": {"results": [{"title": "T", "url": "https://www.instagram.com/p/BRAVE1/", "description": "d"}]}}
    client = client_for(lambda request: httpx.Response(200, json=payload))
    async with client:
        result = await provider.search(client, "q", limit=5)
    assert result.status == "ok"
    assert result.hits[0].url.endswith("BRAVE1/")


async def test_serpapi_requires_and_searches(config) -> None:
    assert SerpApiProvider(config).availability()[0] is False
    configured = config.with_overrides(api_keys={"serpapi_key": "secret"})
    provider = SerpApiProvider(configured)
    payload = {"organic_results": [{"title": "T", "link": "https://www.instagram.com/p/SERP1/", "snippet": "s"}]}
    client = client_for(lambda request: httpx.Response(200, json=payload))
    async with client:
        result = await provider.search(client, "q", limit=5)
    assert result.count == 1


async def test_serpapi_error_payload(config) -> None:
    configured = config.with_overrides(api_keys={"serpapi_key": "secret"})
    provider = SerpApiProvider(configured)
    client = client_for(lambda request: httpx.Response(200, json={"error": "Invalid API key"}))
    async with client:
        result = await provider.search(client, "q")
    assert result.status == "blocked"
    assert "Invalid API key" in result.error


async def test_manual_provider(config) -> None:
    provider = ManualProvider(config)
    assert provider.supports_manual
    client = client_for(lambda request: httpx.Response(200))
    async with client:
        result = await provider.search(client, "site:instagram.com")
    assert result.status == "manual"
    assert "duckduckgo.com" in result.dork_url


def test_registry() -> None:
    providers = known_providers()
    for name in ("duckduckgo", "bing", "mojeek", "google", "brave", "serpapi"):
        assert name in providers
    with pytest.raises(ValueError):
        build_provider("unknown-engine", config=None)  # type: ignore[arg-type]


def test_provider_parsers_handle_empty_html() -> None:
    assert parse_duckduckgo("") == []
    assert parse_bing("") == []
    assert parse_mojeek("") == []
    assert parse_duckduckgo_lite("") == []


def test_fixture_paths_exist() -> None:
    assert fixture_path("ddg.html").exists()
    assert load_json_fixture("profile_api.json")["status"] == "ok"
