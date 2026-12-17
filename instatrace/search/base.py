"""Search provider interface and registry."""

from __future__ import annotations

import abc
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import quote_plus

import httpx

from ..config import AppConfig
from ..http import RateLimiter
from ..models import SearchHit


@dataclass
class SearchResult:
    """Outcome of a single dork query against one provider."""

    engine: str
    query: str
    hits: list[SearchHit] = field(default_factory=list)
    status: str = "ok"  # ok | empty | blocked | error | skipped | manual
    error: str = ""
    dork_url: str = ""

    @property
    def count(self) -> int:
        return len(self.hits)


class SearchProvider(abc.ABC):
    """Base class for every search backend.

    Providers must only use documented, publicly accessible interfaces. They
    must never attempt to solve CAPTCHAs, rotate identities, or otherwise evade
    a provider's access controls.
    """

    name: str = "base"
    display_name: str = "Base provider"
    requires_key: bool = False
    supports_manual: bool = False

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    # ------------------------------------------------------------- metadata
    @property
    def available(self) -> bool:
        """Whether the provider can be used with the current configuration."""
        ok, _ = self.availability()
        return ok

    def availability(self) -> tuple[bool, str]:
        return True, "ready"

    def dork_url(self, query: str) -> str:
        """Human-openable search URL for this provider."""
        raise NotImplementedError

    # --------------------------------------------------------------- search
    @abc.abstractmethod
    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        """Execute one query. Implementations must never raise for HTTP issues."""

    # ------------------------------------------------------------- helpers
    def make_result(self, query: str, **kwargs: object) -> SearchResult:
        result = SearchResult(engine=self.name, query=query, dork_url=self.dork_url(query))
        for key, value in kwargs.items():
            setattr(result, key, value)
        return result

    @staticmethod
    def normalise_hits(
        raw: Iterable[tuple[str, str, str]], query: str, engine: str, limit: int
    ) -> list[SearchHit]:
        """Convert ``(title, url, snippet)`` tuples into hits, de-duplicated."""
        hits: list[SearchHit] = []
        seen: set[str] = set()
        for title, url, snippet in raw:
            if not url or url in seen:
                continue
            seen.add(url)
            hits.append(
                SearchHit(
                    title=" ".join(str(title or "").split()),
                    url=url.strip(),
                    snippet=" ".join(str(snippet or "").split()),
                    engine=engine,
                    query=query,
                    position=len(hits) + 1,
                )
            )
            if len(hits) >= limit:
                break
        return hits


class ManualProvider(SearchProvider):
    """User-driven mode: InstaTrace never queries the engine itself.

    The tool hands the user ready-made dork URLs to open in a browser. Results
    can then be pasted back, or supplied as saved HTML, and are parsed locally.
    """

    name = "manual"
    display_name = "Manual browser search (user opens dork URLs)"
    supports_manual = True

    def dork_url(self, query: str) -> str:
        return f"https://duckduckgo.com/?q={quote_plus(query)}"

    async def search(
        self,
        client: httpx.AsyncClient,
        query: str,
        limit: int = 20,
        rate_limiter: RateLimiter | None = None,
    ) -> SearchResult:
        return self.make_result(
            query,
            status="manual",
            error="Manual mode: open the dork URL and import results yourself.",
        )


PROVIDER_CLASSES: dict[str, type[SearchProvider]] = {}


def register_provider(cls: type[SearchProvider]) -> type[SearchProvider]:
    PROVIDER_CLASSES[cls.name] = cls
    return cls


def known_providers() -> list[str]:
    return sorted(PROVIDER_CLASSES)


def build_provider(name: str, config: AppConfig) -> SearchProvider:
    """Instantiate a provider by name using its registered class."""
    key = (name or "").strip().lower()
    if key == "manual":
        return ManualProvider(config)
    if key not in PROVIDER_CLASSES:
        raise ValueError(
            f"Unknown search provider '{name}'. Known providers: {', '.join(known_providers())}"
        )
    return PROVIDER_CLASSES[key](config)


def build_providers(names: Iterable[str], config: AppConfig) -> list[SearchProvider]:
    providers: list[SearchProvider] = []
    seen: set[str] = set()
    for name in names:
        key = str(name).strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        try:
            providers.append(build_provider(key, config))
        except ValueError:
            continue
    return providers


__all__ = [
    "ManualProvider",
    "PROVIDER_CLASSES",
    "SearchProvider",
    "SearchResult",
    "build_provider",
    "build_providers",
    "known_providers",
    "register_provider",
]
