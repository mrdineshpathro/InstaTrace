"""Key-free search-engine clients used by InstaTrace.

Only public HTML endpoints are used. The client never logs in, never solves a
CAPTCHA, never rotates identities to defeat a block, and stops politely when a
provider asks for verification.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import html
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from .config import AppConfig

DDG_HTML = "https://html.duckduckgo.com/html/"
DDG_LITE = "https://lite.duckduckgo.com/lite/"
BING_SEARCH = "https://www.bing.com/search"
MOJEEK_SEARCH = "https://www.mojeek.com/search"

BLOCK_MARKERS = (
    "captcha",
    "are you a robot",
    "verify you are human",
    "unusual traffic",
    "automated queries",
    "access denied",
    "too many requests",
    "enable javascript and cookies",
    "challenge-form",
)
_BLOCK_STATUS = {403, 429}


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str
    engine: str
    query: str


@dataclass
class SearchOutcome:
    engine: str
    query: str
    hits: list[SearchHit] = field(default_factory=list)
    status: str = "ok"  # ok, blocked, error
    error: str = ""


def looks_blocked(status_code: int, body: str) -> bool:
    if status_code in _BLOCK_STATUS:
        return True
    text = (body or "").lower()
    return any(marker in text for marker in BLOCK_MARKERS)


def _absolute(href: str, base: str = "") -> str:
    value = html.unescape((href or "").strip())
    if not value:
        return ""
    if value.startswith("//"):
        return "https:" + value
    if base and value.startswith("/"):
        return base.rstrip("/") + value
    return value


def _decode_bing_redirect(href: str) -> str:
    """Decode Bing's opaque ``u=a1...`` tracking redirect without following it."""
    try:
        query = parse_qs(urlparse(href).query)
        values = query.get("u") or []
    except ValueError:
        return href
    if not values:
        return href
    encoded = values[0]
    if not encoded.startswith("a1"):
        return href
    payload = encoded[2:]
    payload += "=" * (-len(payload) % 4)
    try:
        return base64.urlsafe_b64decode(payload).decode("utf-8", "replace")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return href


def unwrap_href(href: str, engine: str) -> str:
    value = _absolute(href)
    if engine == "duckduckgo":
        try:
            parsed = urlparse(value)
        except ValueError:
            return value
        if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
            target = parse_qs(parsed.query).get("uddg", [""])[0]
            return _absolute(unquote(target))
    elif engine == "bing":
        return _decode_bing_redirect(value)
    return value


def _text(node) -> str:
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def _generic_hits(soup: BeautifulSoup, engine: str, query: str) -> list[SearchHit]:
    hits: list[SearchHit] = []
    for anchor in soup.find_all("a", href=True):
        href = unwrap_href(anchor["href"], engine)
        if "instagram.com/" not in href.lower():
            continue
        hits.append(
            SearchHit(
                title=_text(anchor)[:300],
                url=href,
                snippet=_text(anchor.parent)[:600],
                engine=engine,
                query=query,
            )
        )
    return hits


def parse_results(engine: str, body: str, query: str = "") -> list[SearchHit]:
    """Parse search HTML without any provider API key."""
    soup = BeautifulSoup(body or "", "html.parser")
    hits: list[SearchHit] = []

    if engine == "duckduckgo":
        for node in soup.select("div.result, div.web-result"):
            anchor = node.select_one("a.result__a") or node.select_one("h2 a")
            if not anchor or not anchor.get("href"):
                continue
            snippet_node = node.select_one(".result__snippet") or node.select_one(".result-snippet")
            hits.append(
                SearchHit(
                    title=_text(anchor),
                    url=unwrap_href(anchor["href"], engine),
                    snippet=_text(snippet_node),
                    engine=engine,
                    query=query,
                )
            )
        if not hits:
            for node in soup.select("a.result-link"):
                if node.get("href"):
                    parent = node.find_parent("tr") or node.parent
                    hits.append(
                        SearchHit(
                            title=_text(node),
                            url=unwrap_href(node["href"], engine),
                            snippet=_text(parent),
                            engine=engine,
                            query=query,
                        )
                    )
    elif engine == "bing":
        for node in soup.select("li.b_algo"):
            anchor = node.select_one("h2 a") or node.select_one("a")
            if not anchor or not anchor.get("href"):
                continue
            snippet_node = node.select_one(".b_caption p") or node.select_one("p")
            hits.append(
                SearchHit(
                    title=_text(anchor),
                    url=unwrap_href(anchor["href"], engine),
                    snippet=_text(snippet_node),
                    engine=engine,
                    query=query,
                )
            )
    elif engine == "mojeek":
        for node in soup.select("li.result, ul.results-standard li"):
            anchor = node.select_one("a.title") or node.select_one("h2 a") or node.select_one("a")
            if not anchor or not anchor.get("href"):
                continue
            snippet_node = node.select_one("p.s") or node.select_one("p")
            hits.append(
                SearchHit(
                    title=_text(anchor),
                    url=unwrap_href(anchor["href"], engine),
                    snippet=_text(snippet_node),
                    engine=engine,
                    query=query,
                )
            )
    else:
        raise ValueError(f"Unknown search engine: {engine}")

    if not hits:
        hits = _generic_hits(soup, engine, query)
    return hits


class _EngineRateLimiter:
    """Space calls per provider instead of hammering it."""

    def __init__(self, interval: float):
        self.interval = max(0.0, interval)
        self._locks: dict[str, asyncio.Lock] = {}
        self._last: dict[str, float] = {}

    async def wait(self, engine: str) -> None:
        lock = self._locks.setdefault(engine, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            delay = self.interval - (now - self._last.get(engine, 0.0))
            if delay > 0:
                await asyncio.sleep(delay)
            self._last[engine] = time.monotonic()


class SearchClient:
    """Concurrent, rate-limited client for permitted search providers."""

    ENGINES = ("duckduckgo", "bing", "mojeek")

    def __init__(self, config: AppConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.config = config
        self._transport = transport
        self._limiter = _EngineRateLimiter(1.0 / config.rate_limit)
        self._semaphore = asyncio.Semaphore(config.concurrency)

    def _client(self) -> httpx.AsyncClient:
        kwargs = {
            "timeout": httpx.Timeout(self.config.timeout),
            "follow_redirects": True,
            "headers": {
                "User-Agent": self.config.user_agent,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-US,en;q=0.8",
            },
            "verify": self.config.verify_tls,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        if self.config.proxy:
            kwargs["proxy"] = self.config.proxy
        return httpx.AsyncClient(**kwargs)

    async def _request(self, client: httpx.AsyncClient, engine: str, query: str) -> SearchOutcome:
        await self._limiter.wait(engine)
        attempts = self.config.retries + 1
        last_error = ""
        for attempt in range(attempts):
            try:
                if engine == "duckduckgo":
                    response = await client.post(
                        DDG_HTML,
                        data={"q": query, "kl": "wt-wt"},
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                    )
                    if looks_blocked(response.status_code, response.text):
                        return SearchOutcome(
                            engine, query, status="blocked", error="provider requested verification"
                        )
                    if response.status_code == 200:
                        hits = parse_results("duckduckgo", response.text, query)
                        if hits:
                            return SearchOutcome(engine, query, hits[: self.config.max_hits])
                        lite = await client.get(DDG_LITE, params={"q": query})
                        if looks_blocked(lite.status_code, lite.text):
                            return SearchOutcome(
                                engine, query, status="blocked", error="provider requested verification"
                            )
                        if lite.status_code == 200:
                            return SearchOutcome(
                                engine,
                                query,
                                parse_results("duckduckgo", lite.text, query)[: self.config.max_hits],
                            )
                elif engine == "bing":
                    response = await client.get(
                        BING_SEARCH, params={"q": query, "count": "30", "setlang": "en"}
                    )
                    if looks_blocked(response.status_code, response.text):
                        return SearchOutcome(
                            engine, query, status="blocked", error="provider requested verification"
                        )
                    if response.status_code == 200:
                        return SearchOutcome(
                            engine,
                            query,
                            parse_results("bing", response.text, query)[: self.config.max_hits],
                        )
                elif engine == "mojeek":
                    response = await client.get(MOJEEK_SEARCH, params={"q": query})
                    if looks_blocked(response.status_code, response.text):
                        return SearchOutcome(
                            engine, query, status="blocked", error="provider requested verification"
                        )
                    if response.status_code == 200:
                        return SearchOutcome(
                            engine,
                            query,
                            parse_results("mojeek", response.text, query)[: self.config.max_hits],
                        )
                else:
                    return SearchOutcome(engine, query, status="error", error="unknown engine")
                last_error = f"HTTP {response.status_code}"
            except (httpx.HTTPError, OSError) as exc:
                last_error = type(exc).__name__
            if attempt + 1 < attempts:
                await asyncio.sleep(min(3.0, 1.0 * (attempt + 1)))
        return SearchOutcome(engine, query, status="error", error=last_error or "request failed")

    async def search_many(
        self, requests: list[tuple[str, str]], progress=None
    ) -> list[SearchOutcome]:
        """Run ``(engine, query)`` pairs with bounded concurrency."""
        if not requests:
            return []
        outcomes: list[SearchOutcome] = []

        async with self._client() as client:
            async def run(engine: str, query: str) -> SearchOutcome:
                try:
                    async with self._semaphore:
                        outcome = await self._request(client, engine, query)
                except Exception as exc:  # defensive: one bad page must not stop the run
                    outcome = SearchOutcome(engine, query, status="error", error=type(exc).__name__)
                if progress is not None:
                    progress(outcome)
                return outcome

            tasks = [run(engine, query) for engine, query in requests]
            outcomes = list(await asyncio.gather(*tasks))
        return outcomes

    async def search(self, engine: str, query: str) -> SearchOutcome:
        outcomes = await self.search_many([(engine, query)])
        return outcomes[0] if outcomes else SearchOutcome(engine, query, status="error", error="no request")


def quote_query(query: str) -> str:
    """Small helper retained for provider debugging/tests."""
    return quote_plus(query)


__all__ = [
    "BING_SEARCH",
    "BLOCK_MARKERS",
    "DDG_HTML",
    "DDG_LITE",
    "MOJEEK_SEARCH",
    "SearchClient",
    "SearchHit",
    "SearchOutcome",
    "looks_blocked",
    "parse_results",
    "quote_query",
    "unwrap_href",
]
