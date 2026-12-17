"""Typed data structures shared by every InstaTrace subsystem."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

#: Canonical content categories understood by the whole pipeline.
CATEGORIES: tuple[str, ...] = (
    "profile",
    "post",
    "reel",
    "igtv",
    "story",
    "hashtag",
    "external",
    "other",
)

#: Verification levels, ordered from strongest to weakest.
VERIFICATIONS: tuple[str, ...] = ("confirmed", "probable", "unverified")

#: Where a URL came from.
ORIGINS: tuple[str, ...] = (
    "profile",
    "search",
    "manual",
    "import:liked",
    "import:comments",
    "import:other",
)

#: Per-origin match confidence. Authorized exports are first-party data.
ORIGIN_CONFIDENCE: dict[str, float] = {
    "profile": 0.95,
    "import:liked": 1.0,
    "import:comments": 1.0,
    "import:other": 0.9,
    "search": 0.0,
    "manual": 0.0,
}


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)


def isoformat(value: datetime | None) -> str:
    """ISO-8601 UTC timestamp with a trailing ``Z`` (stable for reports/DB)."""
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_timestamp(value: Any) -> datetime | None:
    """Best-effort parser for Instagram export timestamps.

    Accepts unix seconds (int/str), ISO-8601 strings and the
    ``2023-04-01T12:00:00+00:00`` variant used by newer exports.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        numeric = float(text)
    except ValueError:
        numeric = None
    if numeric is not None and numeric > 0:
        try:
            return datetime.fromtimestamp(numeric, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    normalised = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalised)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass(slots=True)
class SearchHit:
    """One web-search result returned by a provider."""

    title: str
    url: str
    snippet: str = ""
    engine: str = ""
    query: str = ""
    position: int = 0

    def blob(self) -> str:
        return " ".join(part for part in (self.title, self.snippet) if part).strip()


@dataclass(slots=True)
class DiscoveredURL:
    """A normalised, categorised Instagram (or external) URL."""

    url: str
    normalized_url: str
    category: str
    origin: str = "search"
    module: str = ""
    confidence: float = 0.3
    verification: str = "unverified"
    owner_username: str | None = None
    shortcode: str | None = None
    source_type: str = "search"
    source_url: str | None = None
    query: str | None = None
    engine: str | None = None
    title: str | None = None
    snippet: str | None = None
    status: str = "unknown"
    http_status: int | None = None
    discovered_at: datetime = field(default_factory=utcnow)
    notes: str = ""

    def to_row(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "normalized_url": self.normalized_url,
            "category": self.category,
            "origin": self.origin,
            "module": self.module,
            "confidence": self.confidence,
            "verification": self.verification,
            "owner_username": self.owner_username,
            "shortcode": self.shortcode,
            "source_type": self.source_type,
            "source_url": self.source_url,
            "query": self.query,
            "engine": self.engine,
            "title": self.title,
            "snippet": self.snippet,
            "status": self.status,
            "http_status": self.http_status,
            "discovered_at": isoformat(self.discovered_at),
            "notes": self.notes,
        }


@dataclass(slots=True)
class ProfileInfo:
    """Public profile metadata resolved from Instagram's public web endpoints."""

    username: str
    url: str
    status: str = "unknown"  # ok | private | not_found | error | unavailable
    full_name: str = ""
    biography: str = ""
    is_private: bool = False
    is_verified: bool = False
    is_business: bool = False
    business_category: str = ""
    follower_count: int | None = None
    following_count: int | None = None
    post_count: int | None = None
    profile_pic_url: str = ""
    external_url: str = ""
    external_links: list[str] = field(default_factory=list)
    contact_email: str = ""  # only present for public business accounts
    contact_phone: str = ""
    source: str = ""
    fetched_at: datetime = field(default_factory=utcnow)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "username": self.username,
            "url": self.url,
            "status": self.status,
            "full_name": self.full_name,
            "biography": self.biography,
            "is_private": self.is_private,
            "is_verified": self.is_verified,
            "is_business": self.is_business,
            "business_category": self.business_category,
            "follower_count": self.follower_count,
            "following_count": self.following_count,
            "post_count": self.post_count,
            "profile_pic_url": self.profile_pic_url,
            "external_url": self.external_url,
            "external_links": list(self.external_links),
            "contact_email": self.contact_email,
            "contact_phone": self.contact_phone,
            "source": self.source,
            "fetched_at": isoformat(self.fetched_at),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProfileInfo:
        return cls(
            username=data.get("username", ""),
            url=data.get("url", ""),
            status=data.get("status", "unknown"),
            full_name=data.get("full_name", ""),
            biography=data.get("biography", ""),
            is_private=bool(data.get("is_private")),
            is_verified=bool(data.get("is_verified")),
            is_business=bool(data.get("is_business")),
            business_category=data.get("business_category", ""),
            follower_count=data.get("follower_count"),
            following_count=data.get("following_count"),
            post_count=data.get("post_count"),
            profile_pic_url=data.get("profile_pic_url", ""),
            external_url=data.get("external_url", ""),
            external_links=list(data.get("external_links") or []),
            contact_email=data.get("contact_email", ""),
            contact_phone=data.get("contact_phone", ""),
            source=data.get("source", ""),
            notes=data.get("notes", ""),
        )


@dataclass(slots=True)
class ImportedLike:
    """One liked post recovered from an authorized Instagram data export."""

    url: str
    title: str = ""
    timestamp: datetime | None = None


@dataclass(slots=True)
class ImportedComment:
    """One comment recovered from an authorized Instagram data export."""

    url: str
    text: str = ""
    timestamp: datetime | None = None
    title: str = ""


@dataclass(slots=True)
class ImportResult:
    """Result of parsing an Instagram export file or directory."""

    source: str
    export_type: str = "unknown"  # json | html | directory | unknown
    likes: list[ImportedLike] = field(default_factory=list)
    comments: list[ImportedComment] = field(default_factory=list)
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)
    files_scanned: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.likes) + len(self.comments)

    def warnings_text(self) -> Iterable[str]:
        return tuple(self.warnings)


@dataclass(slots=True)
class ScanSummary:
    """Aggregated counters for one scan."""

    scan_id: int = 0
    username: str = ""
    status: str = "running"
    engine: str = ""
    depth: str = "standard"
    modules: list[str] = field(default_factory=list)
    queries: int = 0
    queries_failed: int = 0
    urls_total: int = 0
    profiles: int = 0
    posts: int = 0
    reels: int = 0
    igtv: int = 0
    mentions: int = 0
    comments: int = 0
    liked: int = 0
    external: int = 0
    confirmed: int = 0
    probable: int = 0
    unverified: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    results_dir: str = ""
    report_path: str = ""
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = {
            field_name: getattr(self, field_name)
            for field_name in self.__slots__  # type: ignore[attr-defined]
        }
        data["started_at"] = isoformat(self.started_at)
        data["finished_at"] = isoformat(self.finished_at)
        return data
