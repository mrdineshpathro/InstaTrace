"""Strict Instagram URL parsing, canonicalisation and TXT persistence."""

from __future__ import annotations

import html
import re
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .utils import USERNAME_RE, append_line, atomic_write_text, normalise_username, safe_path_component

INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
INSTAGRAM_URL_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/[^\s<>\"'`\\]+",
    re.IGNORECASE,
)
_TRAILING_PUNCTUATION = ".,;:!?)]}'\""

CATEGORIES: tuple[str, ...] = (
    "profile",
    "post",
    "reel",
    "mention",
    "liked",
    "commented",
    "unverified",
)
CONFIRMED_CATEGORIES: tuple[str, ...] = tuple(name for name in CATEGORIES if name != "unverified")
CATEGORY_FILES: dict[str, str] = {
    "profile": "profile_links.txt",
    "post": "post_links.txt",
    "reel": "reel_links.txt",
    "mention": "mention_links.txt",
    "liked": "liked_post_links.txt",
    "commented": "commented_post_links.txt",
    "unverified": "unverified_links.txt",
}
ALL_FILE = "all_instagram_links.txt"
REQUIRED_FILES: tuple[str, ...] = (*CATEGORY_FILES.values(), ALL_FILE)
#: v7 result names kept readable so an upgrade does not lose saved links.
LEGACY_CATEGORY_FILES: dict[str, str] = {
    "mention": "public_mentions.txt",
}
LEGACY_ALL_FILES: tuple[str, ...] = ("all_links.txt",)

#: Paths Instagram reserves for its own product pages. They are never usernames.
RESERVED_PATHS = {
    "about",
    "accounts",
    "api",
    "blog",
    "business",
    "careers",
    "challenge",
    "creators",
    "developer",
    "direct",
    "directory",
    "downloads",
    "emoji",
    "explore",
    "features",
    "help",
    "legal",
    "locations",
    "notifications",
    "oauth",
    "p",
    "press",
    "privacy",
    "reel",
    "reels",
    "session",
    "shopping",
    "stories",
    "terms",
    "tv",
    "web",
}


@dataclass(frozen=True)
class ParsedLink:
    """A validated Instagram URL plus its harmless structural metadata."""

    url: str
    kind: str  # profile, post or reel
    owner: str | None  # username in the path, when present
    shortcode: str | None

    @property
    def category(self) -> str:
        return {"profile": "profile", "post": "post", "reel": "reel"}[self.kind]


def clean_text(value: str) -> str:
    text = html.unescape(str(value or ""))
    return text.replace("\\/", "/").strip()


def _clean_path_segment(segment: str) -> str:
    return unquote(segment).strip().strip("/")


def parse_instagram_url(raw: str) -> ParsedLink | None:
    """Return a canonical link only for allowed instagram.com paths.

    Accepted shapes::

        https://www.instagram.com/<username>/
        https://www.instagram.com/p/<shortcode>/
        https://www.instagram.com/<username>/p/<shortcode>/
        https://www.instagram.com/reel/<shortcode>/
        https://www.instagram.com/reels/<shortcode>/   (normalised to /reel/)
    """
    if not raw:
        return None
    value = clean_text(raw).strip().strip("<>()[]{}\"'")
    value = value.rstrip(_TRAILING_PUNCTUATION)
    if not value:
        return None
    if value.startswith("//"):
        value = "https:" + value
    elif not re.match(r"^https?://", value, re.IGNORECASE):
        if re.match(r"^(?:www\.)?instagram\.com/", value, re.IGNORECASE):
            value = "https://" + value
        else:
            return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    try:
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if host not in INSTAGRAM_HOSTS or port is not None:
        return None
    if parsed.username or parsed.password:
        return None

    segments = [part for part in (_clean_path_segment(p) for p in parsed.path.split("/")) if part]
    if not segments:
        return None
    lowered = [segment.lower() for segment in segments]

    # /p/<code>/ or /<owner>/p/<code>/
    for marker, kind in (("p", "post"), ("reel", "reel"), ("reels", "reel")):
        if lowered[0] == marker:
            if len(segments) != 2 or not SHORTCODE_RE.match(segments[1]):
                return None
            code = segments[1]
            return ParsedLink(
                url=f"https://www.instagram.com/{'reel' if kind == 'reel' else 'p'}/{code}/",
                kind=kind,
                owner=None,
                shortcode=code,
            )
        if len(segments) == 3 and lowered[1] == marker:
            owner = segments[0]
            if not USERNAME_RE.match(owner) or owner.lower() in RESERVED_PATHS:
                return None
            if owner.startswith(".") or owner.endswith(".") or ".." in owner:
                return None
            if not SHORTCODE_RE.match(segments[2]):
                return None
            code = segments[2]
            return ParsedLink(
                url=f"https://www.instagram.com/{'reel' if kind == 'reel' else 'p'}/{code}/",
                kind=kind,
                owner=normalise_username(owner),
                shortcode=code,
            )

    if len(segments) != 1:
        return None
    owner = segments[0]
    if not USERNAME_RE.match(owner):
        return None
    if owner.startswith(".") or owner.endswith(".") or ".." in owner:
        return None
    if owner.lower() in RESERVED_PATHS:
        return None
    return ParsedLink(
        url=f"https://www.instagram.com/{normalise_username(owner)}/",
        kind="profile",
        owner=normalise_username(owner),
        shortcode=None,
    )


def canonicalize(raw: str) -> str | None:
    """Return the canonical URL, or ``None`` when the input must be rejected."""
    parsed = parse_instagram_url(raw)
    return parsed.url if parsed else None


def extract_instagram_links(text: str) -> list[ParsedLink]:
    """Extract validated links while keeping the owner from the original path."""
    if not text:
        return []
    found: list[ParsedLink] = []
    seen: set[tuple[str, str | None]] = set()
    for match in INSTAGRAM_URL_RE.finditer(clean_text(text)):
        candidate = match.group(0).rstrip(_TRAILING_PUNCTUATION)
        parsed = parse_instagram_url(candidate)
        if parsed is None:
            continue
        key = (parsed.url, parsed.owner)
        if key not in seen:
            seen.add(key)
            found.append(parsed)
    return found


def extract_instagram_urls(text: str) -> list[str]:
    """Extract canonical Instagram URLs from arbitrary search-result text."""
    urls: list[str] = []
    for parsed in extract_instagram_links(text):
        if parsed.url not in urls:
            urls.append(parsed.url)
    return urls


def _write_urls(path: Path, urls: list[str]) -> None:
    content = "\n".join(urls)
    if content:
        content += "\n"
    atomic_write_text(path, content)


class LinkStore:
    """A small, crash-safe store of URL-only text files for one username."""

    def __init__(self, results_root: Path | str, username: str):
        self.username = safe_path_component(username, "unknown")
        self.directory = Path(results_root).expanduser().resolve() / self.username
        self.directory.mkdir(parents=True, exist_ok=True)
        for filename in REQUIRED_FILES:
            (self.directory / filename).touch(exist_ok=True)
        self._files: dict[str, list[str]] = {
            category: self._read_file(self.file_path(category)) for category in CATEGORIES
        }
        self._all: list[str] = self._read_file(self.directory / ALL_FILE)
        self._extras: list[str] = []
        self._migrate_legacy_files()
        self._migrate_legacy_all()

    def file_path(self, category: str) -> Path:
        if category not in CATEGORY_FILES:
            raise ValueError(f"Unknown category: {category}")
        return self.directory / CATEGORY_FILES[category]

    @staticmethod
    def _read_file(path: Path) -> list[str]:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            return []
        urls: list[str] = []
        seen: set[str] = set()
        for line in text.splitlines():
            canonical = canonicalize(line.strip())
            if canonical and canonical not in seen:
                seen.add(canonical)
                urls.append(canonical)
        return urls

    @property
    def confirmed(self) -> OrderedDict[str, None]:
        ordered: OrderedDict[str, None] = OrderedDict()
        for category in CONFIRMED_CATEGORIES:
            for url in self._files[category]:
                ordered.setdefault(url, None)
        for url in self._extras:
            ordered.setdefault(url, None)
        return ordered

    @property
    def unverified(self) -> list[str]:
        return list(self._files["unverified"])

    def _migrate_legacy_files(self) -> None:
        """Read v7 filenames only when the new equivalent is still empty."""
        for category, filename in LEGACY_CATEGORY_FILES.items():
            if self._files[category]:
                continue
            legacy = self.directory / filename
            if legacy.is_file():
                urls = self._read_file(legacy)
                if urls:
                    self._files[category] = urls
                    _write_urls(self.file_path(category), urls)
        if not self._all:
            for filename in LEGACY_ALL_FILES:
                legacy = self.directory / filename
                if legacy.is_file():
                    urls = self._read_file(legacy)
                    if urls:
                        self._all = urls
                        break

    def _migrate_legacy_all(self) -> None:
        """Preserve v7's ``all_instagram_links.txt`` without losing entries."""
        known = set(self.confirmed)
        unverified = set(self.unverified)
        changed: set[str] = set()
        for url in self._all:
            if url in known or url in unverified:
                continue
            parsed = parse_instagram_url(url)
            if parsed is None:
                continue
            category = parsed.category
            if url not in self._files[category]:
                self._files[category].append(url)
                changed.add(category)
            known.add(url)
        for category in CONFIRMED_CATEGORIES:
            if category in changed:
                _write_urls(self.file_path(category), self._files[category])
        self._extras = [
            url
            for url in self._all
            if url not in self.confirmed and url not in unverified
        ]
        self._rebuild_all(write=bool(self._all))

    def _rebuild_all(self, write: bool = True) -> None:
        merged: OrderedDict[str, None] = OrderedDict()
        for category in CONFIRMED_CATEGORIES:
            for url in self._files[category]:
                merged.setdefault(url, None)
        for url in self._extras:
            merged.setdefault(url, None)
        self._all = list(merged)
        if write:
            _write_urls(self.directory / ALL_FILE, self._all)

    def add(self, raw_url: str, category: str, *, confirmed: bool = True) -> str:
        """Validate and save one link immediately.

        Returns ``added``, ``skipped`` or ``invalid``.
        """
        if category not in CATEGORY_FILES:
            raise ValueError(f"Unknown category: {category}")
        canonical = canonicalize(raw_url)
        if canonical is None:
            return "invalid"
        if not confirmed:
            if category != "unverified":
                category = "unverified"
            if canonical in self.confirmed or canonical in self._files["unverified"]:
                return "skipped"
            self._files["unverified"].append(canonical)
            append_line(self.file_path("unverified"), canonical)
            return "added"

        if canonical in self._files[category]:
            return "skipped"
        if canonical in self._files["unverified"]:
            self._files["unverified"].remove(canonical)
            _write_urls(self.file_path("unverified"), self._files["unverified"])
        self._files[category].append(canonical)
        append_line(self.file_path(category), canonical)
        self._rebuild_all()
        return "added"

    def add_many(
        self, urls: list[str], category: str, *, confirmed: bool = True
    ) -> tuple[int, int, int]:
        added = skipped = invalid = 0
        for url in urls:
            outcome = self.add(url, category, confirmed=confirmed)
            if outcome == "added":
                added += 1
            elif outcome == "invalid":
                invalid += 1
            else:
                skipped += 1
        return added, skipped, invalid

    def counts(self) -> dict[str, int]:
        values = {category: len(self._files[category]) for category in CATEGORIES}
        values["all"] = len(self.confirmed)
        return values

    def view(self) -> dict[str, list[str]]:
        data = {category: list(self._files[category]) for category in CATEGORIES}
        data["all"] = list(self.confirmed)
        return data

    def dedupe(self) -> int:
        """Normalize each file, remove duplicate lines and stale unverified links.

        The same URL may legitimately appear in two categories (for example a
        post that was also imported as liked). ``all_instagram_links.txt`` is
        always the unique union.
        """
        removed = 0
        for category in CONFIRMED_CATEGORIES:
            cleaned: list[str] = []
            for original in self._files[category]:
                canonical = canonicalize(original)
                if canonical is None or canonical in cleaned:
                    removed += 1
                    continue
                cleaned.append(canonical)
            self._files[category] = cleaned
            _write_urls(self.file_path(category), cleaned)
        confirmed = set(self.confirmed)
        unverified_cleaned: list[str] = []
        for original in self._files["unverified"]:
            canonical = canonicalize(original)
            if canonical is None or canonical in confirmed or canonical in unverified_cleaned:
                removed += 1
                continue
            unverified_cleaned.append(canonical)
        self._files["unverified"] = unverified_cleaned
        _write_urls(self.file_path("unverified"), unverified_cleaned)
        self._extras = []
        self._rebuild_all()
        return removed

    def summary_lines(self) -> list[tuple[str, str, int]]:
        labels = [
            ("Profile links", "profile"),
            ("Post links", "post"),
            ("Reel links", "reel"),
            ("Public mention links", "mention"),
            ("Liked post links (authorized export)", "liked"),
            ("Commented post links (authorized export)", "commented"),
            ("Unverified matches", "unverified"),
        ]
        counts = self.counts()
        return [(label, key, counts[key]) for label, key in labels]


__all__ = [
    "ALL_FILE",
    "CATEGORIES",
    "CATEGORY_FILES",
    "CONFIRMED_CATEGORIES",
    "INSTAGRAM_HOSTS",
    "INSTAGRAM_URL_RE",
    "LEGACY_ALL_FILES",
    "LEGACY_CATEGORY_FILES",
    "LinkStore",
    "ParsedLink",
    "REQUIRED_FILES",
    "RESERVED_PATHS",
    "canonicalize",
    "extract_instagram_links",
    "extract_instagram_urls",
    "parse_instagram_url",
]
