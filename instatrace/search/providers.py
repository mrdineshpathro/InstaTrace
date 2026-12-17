"""Concrete search providers: key-free HTML engines and keyed JSON APIs.

Every provider:
  * uses only publicly documented interfaces,
  * respects the shared rate limiter,
  * classifies CAPTCHA / rate-limit pages as ``blocked`` and stops,
  * never raises for network problems (failures are reported per query).
"""

from __future__ import annotations

import base64
from collections.abc import Iterable
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlparse

import httpx
from bs4 import BeautifulSoup

from ..http import HttpError, RateLimiter, request_with_retry
from ..models import SearchHit
from .base import SearchProvider, SearchResult, register_provider

BLOCK_MARKERS = (
    "unusual traffic",
    "captcha",
    "are you a robot",
    "verify you are human",
    "access denied",
    "too many requests",
    "automated queries",
)


def looks_blocked(text: str) -> bool:
    lowered = (text or "").lower()
    return any(marker in lowered for marker in BLOCK_MARKERS)


def decode_bing_url(url: str) -> str:
    """Decode Bing's base64 ``/ck/a`` redirect wrapper when present."""
    if not url:
        return url
    parsed = urlparse(url)
    if "bing.com" not in parsed.netloc.lower():
        return url
    values = parse_qs(parsed.query).get("u")
    if not values:
        return url
    raw = values[0]
    if not raw.startswith("a1"):
        return url
    payload = raw[2:]
    padding = "=" * (-len(payload) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload + padding).decode("utf-8", "replace")
    except (ValueError, base64.binascii.Error):
        return url
    return decoded if decoded.startswith(("http://", "https://")) else url


def _clean_redirect(url: str) -> str:
    cleaned = decode_bing_url(url.strip())
    if cleaned.startswith("//"):
        cleaned = "https:" + cleaned
    parsed = urlparse(cleaned)
    if "duckduckgo.com" in parsed.netloc.lower():
        values = parse_qs(parsed.query).get("uddg")
        if values:
            from urllib.parse import unquote

            inner = unquote(values[0])
            if inner.startswith(("http://", "https://")):
                return inner
    return cleaned


def parse_duckduckgo(html: str) -> list[tuple[str, str, str]]:
    """Parse DuckDuckGo HTML results into ``(title, url, snippet)`` tuples."""
    soup = BeautifulSoup(html or "", "html.parser")
    rows: list[tuple[str, str, str]] = []
    for node in soup.select("div.result, div.results_links, article[data-testid='result']"):
        link = node.select_one("a.result__a") or node.select_one("h2 a") or node.select_one("a[href]")
        if link is None:
            continue
        href = _clean_redirect(str(link.get("href", "")))
        title = link.get_text(" ", strip=True)
        snippet_node = (
            node.select_one(".result__snippet")
            or node.select_one("a.result__snippet")
            or node.select_one(".result-snippet")
            or node.select_one("div.result__snippet")
        )
        snippet = snippet_node.get_text(" ", strip=True) if snippet_node is not None else ""
        if href.startswith("http") and not href.startswith("https://duckduckgo.com/"):
            rows.append((title, href, snippet))
    if not rows:
        for link in soup.select("a.result__a"):
            href = _clean_redirect(str(link.get("href", "")))
            if href.startswith("http"):
                rows.append((link.get_text(" ", strip=True), href, ""))
    return rows


def parse_duckduckgo_lite(html: str) -> list[tuple[str, str, str]]:
    """Parse the ultra-light DuckDuckGo endpoint."""
    soup = BeautifulSoup(html or "", "html.parser")
    rows: list[tuple[str, str, str]] = []
    for link in soup.select("a.result-link"):
        href = _clean_redirect(str(link.get("href", "")))
        if not href.startswith("http"):
            continue
        title = link.get_text(" ", strip=True)
        snippet = ""
        row = link.find_parent("tr")
        if row is not None:
            next_row = row.find_next_sibling("tr")
            if next_row is not None:
                snippet_cell = next_row.select_one("td.result-snippet") or next_row.select_one("td")
                if snippet_cell is not None:
                    snippet = snippet_cell.get_text(" ", strip=True)
        rows.append((title, href, snippet))
    return rows


def parse_bing(html: str) -> list[tuple[str, str, str]]:
    soup = BeautifulSoup(html or "", "html.parser")
    rows: list[tuple[str, str, str]] = []
    for node in soup.select("li.b_algo"):
        link = node.select_one("h2 a") or node.select_one("a[href]")
        if link is None:
            continue
        href = _clean_redirect(str(link.get("href", "")))
        if not href.startswith("http"):
            continue
        snippet_node = (
            node.select_one("div.b_caption p")
            or node.select_one("p.b_lineclamp2")
            or node.select_one("p")
        )
        snippet = snippet_node.get_text(" ", strip=True) if snippet_node is not None else ""
        rows.append((link.get_text(" ", strip=True), href, snippet))
    return rows


def parse_mojeek(html: str) -> list[tuple[str, str, str]]:
    soup = BeautifulSoup(html or "", "html.parser")
    rows: list[tuple[str, str, str]] = []
    for node in soup.select("ul.results-standard > li, li.result"):
        link = node.select_one("a.title") or node.select_one("h2 a") or node.select_one("a[href]")
        if link is None:
            continue
        href = _clean_redirect(str(link.get("href", "")))
        if not href.startswith("http"):
            continue
        snippet_node = node.select_one("p.s") or node.select_one("p")
        snippet = snippet_node.get_text(" ", strip=True) if snippet_node is not None else ""
        rows.append((link.get_text(" ", strip=True), href, snippet))
    return rows


class _HtmlProvider(SearchProvider):
    """Shared error handling for HTML-scraping providers."""

    def _failure(self, query: str, exc: HttpError) -> SearchResult:
        blocked = exc.status_code in {403, 429}
        return self.make_result(
            query,
            status="blocked" if blocked else "error",
            error=(
                "Provider returned a CAPTCHA/rate-limit response. InstaTrace never "
                "bypasses these; try another provider, lower the rate, or wait."
                if blocked
                else str(exc)
            ),
        )

    def _finish(
        self, query: str, rows: Iterable[tuple[str, str, str]], limit: int, html: str
    ) -> SearchResult:
        hits = self.normalise_hits(rows, query, self.name, limit)
        if hits:
            return self.make_result(query, hits=hits, status="ok")
        if looks_blocked(html):
            return self.make_result(
                query,
                status="blocked",
                error="Provider served a CAPTCHA/consent page instead of results.",
            )
        return self.make_result(query, status="empty", hits=[])


@register_provider
class DuckDuckGoProvider(_HtmlProvider):
    name = "duckduckgo"
    display_name = "DuckDuckGo (HTML endpoint, no key)"

    def dork_url(self, query: str) -> str:
        return f"https://duckduckgo.com/?q={quote_plus(query)}"

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        headers = {"Referer": "https://html.duckduckgo.com/"}
        try:
            response = await request_with_retry(
                client,
                "POST",
                "https://html.duckduckgo.com/html/",
                data={"q": query, "kl": "wt-wt"},
                headers=headers,
                retries=self.config.max_retries,
                rate_limiter=rate_limiter,
            )
            html = response.text
        except HttpError as exc:
            return self._failure(query, exc)

        result = self._finish(query, parse_duckduckgo(html), limit, html)
        if result.hits:
            return result

        # HTML endpoint occasionally serves an empty shell; try the lite endpoint.
        try:
            response = await request_with_retry(
                client,
                "GET",
                "https://lite.duckduckgo.com/lite/",
                params={"q": query},
                retries=self.config.max_retries,
                rate_limiter=rate_limiter,
            )
        except HttpError as exc:
            return self._failure(query, exc) if result.status == "error" else result
        lite_result = self._finish(query, parse_duckduckgo_lite(response.text), limit, response.text)
        return lite_result if lite_result.hits else result


@register_provider
class BingProvider(_HtmlProvider):
    name = "bing"
    display_name = "Bing (HTML endpoint, no key)"

    def dork_url(self, query: str) -> str:
        return f"https://www.bing.com/search?q={quote_plus(query)}"

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        try:
            response = await request_with_retry(
                client,
                "GET",
                "https://www.bing.com/search",
                params={"q": query, "count": min(max(limit, 10), 50), "setlang": "en"},
                retries=self.config.max_retries,
                rate_limiter=rate_limiter,
            )
        except HttpError as exc:
            return self._failure(query, exc)
        return self._finish(query, parse_bing(response.text), limit, response.text)


@register_provider
class MojeekProvider(_HtmlProvider):
    name = "mojeek"
    display_name = "Mojeek (independent index, no key)"

    def dork_url(self, query: str) -> str:
        return f"https://www.mojeek.com/search?q={quote_plus(query)}"

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        try:
            response = await request_with_retry(
                client,
                "GET",
                "https://www.mojeek.com/search",
                params={"q": query},
                retries=self.config.max_retries,
                rate_limiter=rate_limiter,
            )
        except HttpError as exc:
            return self._failure(query, exc)
        return self._finish(query, parse_mojeek(response.text), limit, response.text)


@register_provider
class GoogleCSEProvider(SearchProvider):
    """Google Programmable Search (Custom Search JSON API). Requires a key."""

    name = "google"
    display_name = "Google Programmable Search (API key + CX)"
    requires_key = True

    def dork_url(self, query: str) -> str:
        return f"https://www.google.com/search?q={quote_plus(query)}"

    def availability(self) -> tuple[bool, str]:
        parts = self.config.api_key("google").split("|")
        api_key = parts[0] if parts else ""
        cx = parts[1] if len(parts) > 1 else ""
        if not api_key or not cx:
            return (
                False,
                "Set INSTATRACE_GOOGLE_API_KEY and INSTATRACE_GOOGLE_CX "
                "(or [api_keys] in config/config.toml).",
            )
        return True, "ready"

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        ok, reason = self.availability()
        if not ok:
            return self.make_result(query, status="skipped", error=reason)
        api_key, _, cx = self.config.api_key("google").partition("|")
        hits: list[SearchHit] = []
        seen: set[str] = set()
        pages = max(1, min(3, (limit + 9) // 10))
        try:
            for page in range(pages):
                if len(hits) >= limit:
                    break
                response = await request_with_retry(
                    client,
                    "GET",
                    "https://www.googleapis.com/customsearch/v1",
                    params={
                        "key": api_key,
                        "cx": cx,
                        "q": query,
                        "num": min(10, limit - len(hits)),
                        "start": page * 10 + 1,
                        "hl": "en",
                    },
                    retries=self.config.max_retries,
                    rate_limiter=rate_limiter,
                )
                payload = response.json()
                for item in payload.get("items", []) or []:
                    url = str(item.get("link", ""))
                    if not url or url in seen:
                        continue
                    seen.add(url)
                    hits.append(
                        SearchHit(
                            title=str(item.get("title", "")),
                            url=url,
                            snippet=str(item.get("snippet", "")),
                            engine=self.name,
                            query=query,
                            position=len(hits) + 1,
                        )
                    )
                    if len(hits) >= limit:
                        break
        except HttpError as exc:
            if hits:
                return self.make_result(query, hits=hits, status="ok")
            blocked = exc.status_code in {403, 429}
            return self.make_result(
                query,
                status="blocked" if blocked else "error",
                error=(
                    "Google API rejected the request (quota, key or permission). "
                    "Check your Custom Search credentials."
                    if blocked
                    else str(exc)
                ),
            )
        except ValueError as exc:
            return self.make_result(query, status="error", error=f"Invalid JSON from Google API: {exc}")
        if not hits:
            return self.make_result(query, status="empty")
        return self.make_result(query, hits=hits, status="ok")


@register_provider
class BraveProvider(SearchProvider):
    """Brave Search API (free tier available). Requires a key."""

    name = "brave"
    display_name = "Brave Search API"
    requires_key = True

    def dork_url(self, query: str) -> str:
        return f"https://search.brave.com/search?q={quote_plus(query)}"

    def availability(self) -> tuple[bool, str]:
        if not self.config.api_key("brave"):
            return False, "Set INSTATRACE_BRAVE_API_KEY (or [api_keys].brave_api_key)."
        return True, "ready"

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        ok, reason = self.availability()
        if not ok:
            return self.make_result(query, status="skipped", error=reason)
        try:
            response = await request_with_retry(
                client,
                "GET",
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": min(max(limit, 1), 20), "safesearch": "moderate"},
                headers={
                    "X-Subscription-Token": self.config.api_key("brave"),
                    "Accept": "application/json",
                },
                retries=self.config.max_retries,
                rate_limiter=rate_limiter,
            )
            payload: dict[str, Any] = response.json()
        except HttpError as exc:
            blocked = exc.status_code in {401, 403, 429}
            return self.make_result(
                query,
                status="blocked" if blocked else "error",
                error=(
                    "Brave API rejected the request. Check the subscription token and plan limits."
                    if blocked
                    else str(exc)
                ),
            )
        except ValueError as exc:
            return self.make_result(query, status="error", error=f"Invalid JSON from Brave API: {exc}")

        rows = []
        for item in (payload.get("web", {}) or {}).get("results", []) or []:
            rows.append(
                (
                    str(item.get("title", "")),
                    str(item.get("url", "")),
                    str(item.get("description", "")),
                )
            )
        return self._result(query, rows, limit)

    def _result(self, query: str, rows: list[tuple[str, str, str]], limit: int) -> SearchResult:
        hits = self.normalise_hits(rows, query, self.name, limit)
        return self.make_result(query, hits=hits, status="ok" if hits else "empty")


@register_provider
class SerpApiProvider(SearchProvider):
    """SerpAPI Google results. Requires a key."""

    name = "serpapi"
    display_name = "SerpAPI (Google results JSON)"
    requires_key = True

    def dork_url(self, query: str) -> str:
        return f"https://www.google.com/search?q={quote_plus(query)}"

    def availability(self) -> tuple[bool, str]:
        if not self.config.api_key("serpapi"):
            return False, "Set INSTATRACE_SERPAPI_KEY (or [api_keys].serpapi_key)."
        return True, "ready"

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        ok, reason = self.availability()
        if not ok:
            return self.make_result(query, status="skipped", error=reason)
        try:
            response = await request_with_retry(
                client,
                "GET",
                "https://serpapi.com/search.json",
                params={
                    "engine": "google",
                    "q": query,
                    "num": min(max(limit, 10), 100),
                    "api_key": self.config.api_key("serpapi"),
                },
                retries=self.config.max_retries,
                rate_limiter=rate_limiter,
            )
            payload = response.json()
        except HttpError as exc:
            blocked = exc.status_code in {401, 403, 429}
            return self.make_result(
                query,
                status="blocked" if blocked else "error",
                error=(
                    "SerpAPI rejected the request. Check the key and plan quota."
                    if blocked
                    else str(exc)
                ),
            )
        except ValueError as exc:
            return self.make_result(query, status="error", error=f"Invalid JSON from SerpAPI: {exc}")

        error_message = str(payload.get("error", "") or "")
        if error_message:
            return self.make_result(query, status="blocked", error=f"SerpAPI: {error_message}")

        rows = []
        for item in payload.get("organic_results", []) or []:
            rows.append(
                (
                    str(item.get("title", "")),
                    str(item.get("link", "")),
                    str(item.get("snippet", "")),
                )
            )
        hits = self.normalise_hits(rows, query, self.name, limit)
        return self.make_result(query, hits=hits, status="ok" if hits else "empty")


# Importing the manual provider registers nothing extra, but keeps the module
# self-contained for callers that only import providers.
from .base import ManualProvider  # noqa: E402,F401

__all__ = [
    "BingProvider",
    "BraveProvider",
    "DuckDuckGoProvider",
    "GoogleCSEProvider",
    "MojeekProvider",
    "SerpApiProvider",
    "decode_bing_url",
    "looks_blocked",
    "parse_bing",
    "parse_duckduckgo",
    "parse_duckduckgo_lite",
    "parse_mojeek",
]
