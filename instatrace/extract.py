"""URL extraction, normalisation, categorisation and confidence scoring.

This module is deliberately free of network and UI code so it can be unit
tested exhaustively. Every URL InstaTrace stores passes through here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import parse_qs, unquote, urlparse, urlunparse

from .models import DiscoveredURL, SearchHit, isoformat, utcnow
from .utils import USERNAME_RE, normalise_username

#: Hosts that serve Instagram content.
INSTAGRAM_HOSTS: frozenset[str] = frozenset(
    {"instagram.com", "www.instagram.com", "m.instagram.com", "l.instagram.com", "instagr.am", "www.instagr.am"}
)

#: Query parameters that never change *which* resource a URL points to.
TRACKING_PARAMS: frozenset[str] = frozenset(
    {
        "igsh",
        "igshid",
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "utm_id",
        "fbclid",
        "gclid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "ref",
        "refsrc",
        "ref_url",
        "share_id",
        "si",
        "hl",
        "locale",
    }
)

SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
URL_RE = re.compile(
    r"(?:https?://)?(?:www\.|m\.|l\.)?(?:instagram\.com|instagr\.am)/[^\s\"'<>()\[\]]+",
    re.IGNORECASE,
)
EXTERNAL_URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]]+", re.IGNORECASE)

#: Path prefixes that never identify a profile/post and are ignored.
_RESERVED_ROOTS = frozenset(
    {
        "accounts",
        "about",
        "api",
        "challenge",
        "developer",
        "direct",
        "directory",
        "emails",
        "explore",
        "graphql",
        "legal",
        "oauth",
        "p",
        "press",
        "privacy",
        "reel",
        "reels",
        "session",
        "stories",
        "tags",
        "terms",
        "tv",
        "web",
    }
)


def _unwrap_redirect(url: str) -> str:
    """Unwrap DuckDuckGo/Bing/Instagram redirect wrappers when recognisable."""
    candidate = url.strip()
    if not candidate:
        return candidate
    if candidate.startswith("//"):
        candidate = "https:" + candidate
    parsed = urlparse(candidate)
    query = parse_qs(parsed.query)
    for key in ("uddg", "u", "url", "q", "target"):
        values = query.get(key)
        if not values:
            continue
        inner = unquote(values[0])
        if inner.startswith("http://") or inner.startswith("https://"):
            return inner
    return candidate


def _clean_instagram_host(host: str) -> bool:
    host = host.lower().split(":")[0]
    return host in INSTAGRAM_HOSTS


def classify_instagram_url(url: str) -> dict[str, str | None] | None:
    """Classify an Instagram URL.

    Returns ``None`` when the URL is not Instagram or cannot be safely used.
    The returned mapping contains ``category``, ``shortcode``,
    ``owner_username`` and ``normalized``.
    """
    candidate = _unwrap_redirect(url)
    if not candidate:
        return None
    if candidate.startswith("//"):
        candidate = "https:" + candidate
    if not re.match(r"^https?://", candidate, re.IGNORECASE):
        if candidate.lower().startswith(("instagram.com", "www.instagram.com", "instagr.am")):
            candidate = "https://" + candidate
        else:
            return None

    parsed = urlparse(candidate)
    if not parsed.netloc or not _clean_instagram_host(parsed.netloc):
        return None

    host = parsed.netloc.lower().split(":")[0]
    if host in {"instagr.am", "www.instagr.am"}:
        host = "www.instagram.com"
    if host == "l.instagram.com":
        # Unwrap could not resolve; refuse to store opaque redirects.
        return None
    if host == "m.instagram.com":
        host = "www.instagram.com"

    raw_segments = [segment for segment in parsed.path.split("/") if segment]
    if not raw_segments:
        return None
    segments = [unquote(segment) for segment in raw_segments]

    category = "other"
    shortcode: str | None = None
    owner: str | None = None
    keep_segments: list[str] = []

    first = segments[0].lower()
    if first in {"p", "reel", "tv"} and len(segments) >= 2:
        kind = {"p": "post", "reel": "reel", "tv": "igtv"}[first]
        code = segments[1]
        if not SHORTCODE_RE.match(code):
            return None
        category, shortcode, keep_segments = kind, code, [first, code]
    elif first == "reels" and len(segments) == 2 and segments[1] not in {"audio", "tag"}:
        code = segments[1]
        if not SHORTCODE_RE.match(code):
            return None
        category, shortcode, keep_segments = "reel", code, ["reel", code]
    elif first == "explore" and len(segments) >= 3 and segments[1].lower() == "tags":
        tag = segments[2]
        if not re.match(r"^[\w.-]{1,100}$", tag):
            return None
        category, keep_segments = "hashtag", ["explore", "tags", tag]
    elif first == "stories" and len(segments) >= 2:
        handle = segments[1]
        if handle.lower() == "highlights" or not USERNAME_RE.match(handle):
            return None
        category, owner, keep_segments = "story", handle, ["stories", handle]
    elif first not in _RESERVED_ROOTS and USERNAME_RE.match(segments[0]):
        handle = segments[0]
        owner = handle
        if len(segments) >= 3 and segments[1].lower() in {"p", "reel", "tv"}:
            kind = {"p": "post", "reel": "reel", "tv": "igtv"}[segments[1].lower()]
            code = segments[2]
            if not SHORTCODE_RE.match(code):
                return None
            category, shortcode = kind, code
            owner = handle
            keep_segments = [handle, segments[1].lower(), code]
        elif len(segments) == 1:
            category = "profile"
            keep_segments = [handle]
        else:
            return None
    else:
        return None

    # Rebuild a canonical URL: https + www host + path, no query, no fragment.
    path = "/" + "/".join(keep_segments) + ("/" if category == "profile" else "/")
    normalized = urlunparse(("https", "www.instagram.com", path, "", "", ""))
    return {
        "category": category,
        "shortcode": shortcode,
        "owner_username": owner,
        "normalized": normalized,
    }


def normalize_external_url(url: str) -> str | None:
    """Normalise a non-Instagram URL, stripping tracking parameters."""
    candidate = _unwrap_redirect(url)
    if not candidate:
        return None
    if candidate.startswith("//"):
        candidate = "https:" + candidate
    if not re.match(r"^https?://", candidate, re.IGNORECASE):
        return None
    parsed = urlparse(candidate)
    if not parsed.netloc or "." not in parsed.netloc:
        return None
    if _clean_instagram_host(parsed.netloc):
        return None
    query_pairs = parse_qs(parsed.query, keep_blank_values=True)
    kept = {
        key: values
        for key, values in query_pairs.items()
        if key.lower() not in TRACKING_PARAMS and not key.lower().startswith("utm_")
    }
    rebuilt_query = "&".join(f"{key}={value}" for key, values in kept.items() for value in values)
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path,
            parsed.params,
            rebuilt_query,
            "",
        )
    )


def normalize_url(url: str) -> str | None:
    """Normalise any supported URL; returns ``None`` when unusable."""
    instagram = classify_instagram_url(url)
    if instagram:
        return instagram["normalized"]
    return normalize_external_url(url)


def extract_instagram_urls(text: str) -> list[str]:
    """Extract every Instagram URL appearing in free text (deduplicated)."""
    if not text:
        return []
    seen: set[str] = set()
    found: list[str] = []
    for match in URL_RE.finditer(text):
        raw = match.group(0).rstrip(".,;:!?)]}'\"")
        normalized = normalize_url(raw)
        if normalized and normalized not in seen:
            seen.add(normalized)
            found.append(normalized)
    return found


def extract_external_urls(text: str) -> list[str]:
    """Extract non-Instagram URLs from free text (deduplicated)."""
    if not text:
        return []
    seen: set[str] = set()
    found: list[str] = []
    for match in EXTERNAL_URL_RE.finditer(text):
        raw = match.group(0).rstrip(".,;:!?)]}'\"")
        normalized = normalize_external_url(raw)
        if normalized and normalized not in seen:
            seen.add(normalized)
            found.append(normalized)
    return found


def mentions_username(text: str, username: str) -> bool:
    """Case-insensitive check for ``username`` or ``@username`` in text."""
    if not text or not username:
        return False
    target = re.escape(normalise_username(username))
    pattern = re.compile(rf"(?<![A-Za-z0-9_.])@?{target}(?![A-Za-z0-9_]|\.[A-Za-z0-9_])", re.IGNORECASE)
    return bool(pattern.search(text))


def score_match(
    *,
    target: str,
    category: str,
    owner_username: str | None,
    blob: str,
    origin: str,
) -> tuple[float, str]:
    """Assign a match confidence and verification label.

    Rules (documented in README):
      * authorized exports -> ``confirmed`` 1.0
      * profile/deep link whose owner equals the target -> ``confirmed`` 1.0
      * target mentioned in the result title/snippet -> ``probable`` 0.6
      * anything else -> ``unverified`` 0.2
    """
    if origin.startswith("import:"):
        return 1.0, "confirmed"

    target_norm = normalise_username(target)
    if owner_username and normalise_username(owner_username) == target_norm:
        return 1.0, "confirmed"
    if category == "profile" and owner_username and normalise_username(owner_username) != target_norm:
        # A different profile found while searching for the target.
        return 0.2, "unverified"
    if blob and mentions_username(blob, target_norm):
        return 0.6, "probable"
    return 0.2, "unverified"


def make_discovered_url(
    url: str,
    *,
    target: str,
    origin: str = "search",
    source_type: str = "search",
    source_url: str | None = None,
    query: str | None = None,
    engine: str | None = None,
    title: str | None = None,
    snippet: str | None = None,
    module: str = "",
    notes: str = "",
) -> DiscoveredURL | None:
    """Build a fully populated :class:`DiscoveredURL` or ``None`` if invalid."""
    info = classify_instagram_url(url)
    if info:
        category = info["category"] or "other"
        normalized = info["normalized"] or ""
        shortcode = info["shortcode"]
        owner = info["owner_username"]
        confidence, verification = score_match(
            target=target,
            category=category,
            owner_username=owner,
            blob=" ".join(part for part in (title, snippet, url) if part),
            origin=origin,
        )
    else:
        normalized = normalize_external_url(url) or ""
        if not normalized:
            return None
        category, shortcode, owner = "external", None, None
        confidence, verification = score_match(
            target=target,
            category=category,
            owner_username=None,
            blob=" ".join(part for part in (title, snippet, url) if part),
            origin=origin,
        )
        # An external page never *is* the account, so it cannot be confirmed.
        confidence = min(confidence, 0.5)
        if verification == "confirmed":
            verification = "probable"

    return DiscoveredURL(
        url=url,
        normalized_url=normalized,
        category=category,
        origin=origin,
        module=module,
        confidence=confidence,
        verification=verification,
        owner_username=owner,
        shortcode=shortcode,
        source_type=source_type,
        source_url=source_url,
        query=query,
        engine=engine,
        title=title,
        snippet=snippet,
        notes=notes,
    )


def discover_from_hit(hit: SearchHit, target: str, module: str = "") -> list[DiscoveredURL]:
    """Turn a single search hit into the list of URLs it references."""
    discovered: list[DiscoveredURL] = []
    seen: set[str] = set()

    candidates: list[tuple[str, str]] = [(hit.url, "search-result")]
    for embedded in extract_instagram_urls(hit.blob()):
        candidates.append((embedded, "snippet-mention"))

    for raw_url, source_kind in candidates:
        item = make_discovered_url(
            raw_url,
            target=target,
            origin="search",
            source_type=source_kind,
            source_url=hit.url,
            query=hit.query,
            engine=hit.engine,
            title=hit.title,
            snippet=hit.snippet,
            module=module,
        )
        if item is None or item.normalized_url in seen:
            continue
        seen.add(item.normalized_url)
        discovered.append(item)
    return discovered


def dedupe_discovered(items: Iterable[DiscoveredURL]) -> list[DiscoveredURL]:
    """Merge duplicates, keeping the highest-confidence representation."""
    by_key: dict[tuple[str, str], DiscoveredURL] = {}
    order: list[tuple[str, str]] = []
    for item in items:
        key = (item.normalized_url, item.origin)
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = item
            order.append(key)
            continue
        if item.confidence > existing.confidence:
            by_key[key] = item
        elif item.confidence == existing.confidence and not existing.snippet and item.snippet:
            by_key[key] = item
    return [by_key[key] for key in order]


def build_url_record(
    *,
    target: str,
    url: str,
    origin: str,
    source_type: str,
    source_url: str | None = None,
    query: str | None = None,
    engine: str | None = None,
    title: str | None = None,
    snippet: str | None = None,
    module: str = "",
    discovered_at: object | None = None,
    status: str = "unknown",
) -> DiscoveredURL | None:
    """Convenience constructor used by importer/profile modules."""
    record = make_discovered_url(
        url,
        target=target,
        origin=origin,
        source_type=source_type,
        source_url=source_url,
        query=query,
        engine=engine,
        title=title,
        snippet=snippet,
        module=module,
    )
    if record is None:
        return None
    record.status = status
    if discovered_at is not None:
        record.discovered_at = discovered_at  # type: ignore[assignment]
    return record


__all__ = [
    "INSTAGRAM_HOSTS",
    "TRACKING_PARAMS",
    "build_url_record",
    "classify_instagram_url",
    "dedupe_discovered",
    "discover_from_hit",
    "extract_external_urls",
    "extract_instagram_urls",
    "isoformat",
    "make_discovered_url",
    "mentions_username",
    "normalize_external_url",
    "normalize_url",
    "score_match",
    "utcnow",
]
