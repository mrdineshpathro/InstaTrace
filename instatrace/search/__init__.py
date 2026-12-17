"""Search engine integrations (public interfaces only)."""

from __future__ import annotations

from .base import (
    ManualProvider,
    SearchProvider,
    SearchResult,
    build_provider,
    build_providers,
    known_providers,
    register_provider,
)
from .providers import (
    BingProvider,
    BraveProvider,
    DuckDuckGoProvider,
    GoogleCSEProvider,
    MojeekProvider,
    SerpApiProvider,
    decode_bing_url,
    parse_bing,
    parse_duckduckgo,
    parse_duckduckgo_lite,
    parse_mojeek,
)

__all__ = [
    "BingProvider",
    "BraveProvider",
    "DuckDuckGoProvider",
    "GoogleCSEProvider",
    "ManualProvider",
    "MojeekProvider",
    "SearchProvider",
    "SearchResult",
    "SerpApiProvider",
    "build_provider",
    "build_providers",
    "decode_bing_url",
    "known_providers",
    "parse_bing",
    "parse_duckduckgo",
    "parse_duckduckgo_lite",
    "parse_mojeek",
    "register_provider",
]
