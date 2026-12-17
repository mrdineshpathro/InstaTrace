"""GitHub release detection, semantic versions and channel selection."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .errors import NetworkError, RateLimitError, ReleaseError
from .fsutil import atomic_write_json, read_json
from .paths import UpdatePaths
from .settings import UpdateSettings

GITHUB_API = "https://api.github.com"
CACHE_SECONDS = 900
USER_AGENT = "InstaTrace-Updater"
MAX_RELEASE_NOTES = 20_000
_REPO_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")
_VERSION_RE = re.compile(
    r"^[vV]?(\d+)\.(\d+)\.(\d+)"
    r"(?:[-.]?([A-Za-z]+)(?:[.-]?(\d+))?)?"
    r"(?:\+[0-9A-Za-z.-]+)?$"
)
_ALIASES = {"alpha": "alpha", "a": "alpha", "beta": "beta", "b": "beta", "pre": "rc", "preview": "rc", "rc": "rc", "dev": "dev"}


@dataclass(frozen=True)
class Version:
    """A small, dependency-free semantic version."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()

    @classmethod
    def parse(cls, value: str | Version) -> Version:
        if isinstance(value, Version):
            return value
        text = str(value or "").strip()
        match = _VERSION_RE.match(text)
        if not match:
            raise ReleaseError(f"Invalid semantic version: {text[:80]!r}")
        major, minor, patch = (int(match.group(index)) for index in (1, 2, 3))
        label = (match.group(4) or "").lower()
        number = match.group(5) or ""
        prerelease: tuple[str, ...] = ()
        if label:
            prerelease = (_ALIASES.get(label, label),)
            if number:
                prerelease += (number,)
        return cls(major, minor, patch, prerelease)

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    def _cmp_prerelease(self, other: tuple[str, ...]) -> int:
        if not self.prerelease and not other:
            return 0
        if not self.prerelease:
            return 1
        if not other:
            return -1
        for left, right in zip(self.prerelease, other, strict=False):
            left_key = (0, int(left)) if left.isdigit() else (1, left)
            right_key = (0, int(right)) if right.isdigit() else (1, right)
            if left_key < right_key:
                return -1
            if left_key > right_key:
                return 1
        if len(self.prerelease) == len(other):
            return 0
        return -1 if len(self.prerelease) < len(other) else 1

    def __lt__(self, other: Version) -> bool:
        other = Version.parse(other)
        left_core = (self.major, self.minor, self.patch)
        right_core = (other.major, other.minor, other.patch)
        if left_core != right_core:
            return left_core < right_core
        return self._cmp_prerelease(other.prerelease) < 0

    def __le__(self, other: Version) -> bool:
        return self == Version.parse(other) or self < Version.parse(other)

    def __gt__(self, other: Version) -> bool:
        return Version.parse(other) < self

    def __ge__(self, other: Version) -> bool:
        return self == Version.parse(other) or Version.parse(other) < self

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            return base + "-" + ".".join(self.prerelease)
        return base

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Version('{self}')"


def compare_versions(current: str, latest: str) -> bool:
    """True when ``latest`` is strictly newer than ``current``."""
    try:
        return Version.parse(latest) > Version.parse(current)
    except ReleaseError:
        return False


def read_current_version(root: Path) -> str:
    path = root / "VERSION"
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ReleaseError(f"VERSION file is missing at {path}.") from exc
    Version.parse(text)
    return text


def clean_release_notes(value: Any, limit: int = MAX_RELEASE_NOTES) -> str:
    """Bound and sanitise release notes. They are displayed, never executed."""
    text = str(value or "")
    text = "".join(char for char in text if char in "\n\t" or ord(char) >= 32)
    return text.strip()[:limit]


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _platform_format() -> str:
    return "zip" if os.name == "nt" else "tar.gz"


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    url: str
    size: int = 0
    api_url: str = ""

    @property
    def safe_url(self) -> str:
        text = self.url or self.api_url
        parsed = urlparse(text)
        if parsed.scheme != "https" or not parsed.hostname:
            raise NetworkError(f"Release asset {self.name} does not use an HTTPS URL.")
        return text


@dataclass
class Release:
    version: Version
    tag_name: str
    name: str
    notes: str
    published_at: str
    prerelease: bool
    html_url: str
    assets: dict[str, ReleaseAsset] = field(default_factory=dict)

    @property
    def package_name(self) -> str:
        return f"instatrace-v{self.version}.{_platform_format()}"

    def asset(self, name: str) -> ReleaseAsset:
        try:
            return self.assets[name]
        except KeyError:
            raise ReleaseError(f"Release v{self.version} is missing the required asset {name}.") from None

    def required_assets(self) -> dict[str, ReleaseAsset]:
        names = ["release-manifest.json", "SHA256SUMS", "SHA256SUMS.sig"]
        names.extend([f"instatrace-v{self.version}.tar.gz", f"instatrace-v{self.version}.zip"])
        return {name: self.asset(name) for name in names}

    @property
    def package_asset(self) -> ReleaseAsset:
        return self.asset(self.package_name)

    def to_public_dict(self) -> dict[str, Any]:
        required = set(self.required_assets())
        return {
            "version": str(self.version),
            "tag_name": self.tag_name,
            "name": self.name,
            "notes": self.notes,
            "published_at": self.published_at,
            "prerelease": self.prerelease,
            "release_url": self.html_url,
            "assets": [
                {
                    "name": asset.name,
                    "size": asset.size,
                    "url": asset.url,
                    "selected": asset.name
                    in {self.package_name, "release-manifest.json", "SHA256SUMS", "SHA256SUMS.sig"},
                }
                for asset in self.assets.values()
                if asset.name in required
            ],
            "download_size": self.package_asset.size,
            "download_name": self.package_name,
        }


def _asset_from_api(item: dict[str, Any]) -> ReleaseAsset | None:
    name = str(item.get("name") or "").strip()
    if not name:
        return None
    try:
        size = int(item.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    return ReleaseAsset(
        name=name,
        url=str(item.get("browser_download_url") or item.get("url") or ""),
        size=size,
        api_url=str(item.get("url") or ""),
    )


def _release_from_api(item: dict[str, Any]) -> Release | None:
    try:
        tag = str(item.get("tag_name") or item.get("name") or "").strip()
        version = Version.parse(tag)
    except ReleaseError:
        return None
    assets: dict[str, ReleaseAsset] = {}
    for raw in item.get("assets") or []:
        if not isinstance(raw, dict):
            continue
        asset = _asset_from_api(raw)
        if asset and asset.name not in assets:
            assets[asset.name] = asset
    prerelease = bool(item.get("prerelease")) or version.is_prerelease
    return Release(
        version=version,
        tag_name=tag,
        name=str(item.get("name") or tag),
        notes=clean_release_notes(item.get("body")),
        published_at=str(item.get("published_at") or item.get("created_at") or ""),
        prerelease=prerelease,
        html_url=str(item.get("html_url") or ""),
        assets=assets,
    )


class GitHubChecker:
    """Read GitHub releases through a small, rate-limit-aware client."""

    def __init__(
        self,
        paths: UpdatePaths,
        settings: UpdateSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 10.0,
        token: str | None = None,
    ) -> None:
        self.paths = paths
        self.settings = settings.normalised()
        self.timeout = max(3.0, float(timeout))
        self.transport = transport
        self.token = (token if token is not None else os.environ.get("INSTATRACE_GITHUB_TOKEN", "")).strip()
        self.current_version = read_current_version(paths.root)
        match = _REPO_RE.match(self.settings.repository)
        if not match:  # pragma: no cover - normalisation already validates
            raise ReleaseError("Invalid GitHub repository configuration.")
        self.owner, self.repo = match.groups()
        self.releases_page = f"{self.settings.repository}/releases"

    @property
    def api_releases_url(self) -> str:
        return f"{GITHUB_API}/repos/{self.owner}/{self.repo}/releases?per_page=50"

    @property
    def cache_file(self) -> Path:
        return self.paths.cache / f"releases-{self.settings.channel}.json"

    @property
    def check_cache_file(self) -> Path:
        return self.paths.cache / f"last-check-{self.settings.channel}.json"

    def _headers(self, *, accept: str = "application/vnd.github+json") -> dict[str, str]:
        headers = {
            "Accept": accept,
            "User-Agent": f"{USER_AGENT}/{self.current_version}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, follow_redirects=False, transport=self.transport)

    def connectivity(self) -> bool:
        try:
            with self._client() as client:
                response = client.get(f"{GITHUB_API}/zen", headers=self._headers(accept="text/plain"))
            return response.status_code < 500
        except (httpx.HTTPError, OSError):
            return False

    def _request_releases(self) -> list[dict[str, Any]]:
        try:
            with self._client() as client:
                response = client.get(self.api_releases_url, headers=self._headers())
        except (httpx.TimeoutException, httpx.HTTPError, OSError) as exc:
            raise NetworkError(f"Could not reach GitHub: {exc.__class__.__name__}.") from exc
        if response.status_code in {403, 429}:
            remaining = response.headers.get("x-ratelimit-remaining", "")
            reset = response.headers.get("x-ratelimit-reset", "")
            if remaining == "0" or response.status_code == 429:
                when = ""
                try:
                    when = datetime.fromtimestamp(int(reset), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                except (TypeError, ValueError, OSError):
                    pass
                suffix = f" Try again after {when}." if when else ""
                raise RateLimitError(
                    "GitHub API rate limit reached. Set INSTATRACE_GITHUB_TOKEN for a higher limit." + suffix
                )
        if response.status_code == 404:
            raise ReleaseError(f"GitHub repository {self.owner}/{self.repo} was not found.")
        if response.status_code >= 400:
            raise NetworkError(f"GitHub returned HTTP {response.status_code}.")
        try:
            data = response.json()
        except ValueError as exc:
            raise NetworkError("GitHub returned invalid JSON.") from exc
        if not isinstance(data, list):
            raise NetworkError("GitHub returned an unexpected release payload.")
        return [item for item in data if isinstance(item, dict)]

    def releases(self, *, force: bool = False) -> tuple[list[Release], bool]:
        """Return parsed releases and whether a fresh cache was used."""
        cached = read_json(self.cache_file, default=None)
        if not force and isinstance(cached, dict):
            fetched_at = float(cached.get("fetched_at") or 0)
            if time.time() - fetched_at < CACHE_SECONDS:
                releases = [item for item in (_release_from_api(raw) for raw in cached.get("releases") or []) if item]
                if releases:
                    return releases, True
        try:
            raw = self._request_releases()
        except NetworkError:
            if isinstance(cached, dict) and cached.get("releases"):
                releases = [item for item in (_release_from_api(item) for item in cached["releases"]) if item]
                if releases:
                    return releases, True
            raise
        atomic_write_json(
            self.cache_file,
            {"fetched_at": time.time(), "releases": raw},
            mode=0o600,
        )
        releases = [item for item in (_release_from_api(item) for item in raw) if item]
        return releases, False

    def select(self, releases: Iterable[Release], channel: str | None = None) -> Release:
        channel = (channel or self.settings.channel).lower()
        candidates = [release for release in releases if not release.prerelease] if channel == "stable" else list(releases)
        if channel == "stable":
            candidates = [release for release in candidates if not release.version.is_prerelease]
        if not candidates:
            label = "stable " if channel == "stable" else ""
            raise ReleaseError(f"No {label}release with a semantic version was found on GitHub.")
        return max(candidates, key=lambda item: item.version)

    def latest_stable(self, releases: Iterable[Release]) -> Release | None:
        candidates = [release for release in releases if not release.prerelease and not release.version.is_prerelease]
        return max(candidates, key=lambda item: item.version) if candidates else None

    @staticmethod
    def compatibility(release: Release) -> tuple[bool, str]:
        required = [
            "release-manifest.json",
            "SHA256SUMS",
            "SHA256SUMS.sig",
            f"instatrace-v{release.version}.tar.gz",
            f"instatrace-v{release.version}.zip",
        ]
        missing = [name for name in required if name not in release.assets]
        if missing:
            return False, "Missing signed release assets: " + ", ".join(missing)
        return True, ""

    def check(self, *, force: bool = False, channel: str | None = None) -> dict[str, Any]:
        channel = (channel or self.settings.channel).lower()
        current = read_current_version(self.paths.root)
        payload: dict[str, Any] = {
            "current": current,
            "latest": current,
            "latest_stable": "",
            "update_available": False,
            "channel": channel,
            "compatible": False,
            "compatibility_error": "",
            "release_url": self.releases_page,
            "published_at": "",
            "notes": "",
            "release": None,
            "assets": [],
            "download_size": 0,
            "checked_at": _iso_now(),
            "connectivity": True,
            "cached": False,
            "error": "",
            "rate_limit_reset": "",
            "repository": self.settings.repository,
        }
        try:
            releases, cached = self.releases(force=force)
            selected = self.select(releases, channel=channel)
            stable = self.latest_stable(releases)
            compatible, reason = self.compatibility(selected)
            public = selected.to_public_dict()
            payload.update(
                {
                    "latest": str(selected.version),
                    "latest_stable": str(stable.version) if stable else "",
                    "update_available": selected.version > Version.parse(current),
                    "compatible": compatible,
                    "compatibility_error": reason,
                    "release_url": selected.html_url or self.releases_page,
                    "published_at": selected.published_at,
                    "notes": selected.notes,
                    "release": public,
                    "assets": public["assets"],
                    "download_size": public["download_size"],
                    "cached": cached,
                }
            )
        except RateLimitError as exc:
            payload.update({"error": str(exc), "connectivity": True, "rate_limit_reset": str(exc)})
        except NetworkError as exc:
            payload.update({"error": str(exc), "connectivity": False})
        except (ReleaseError, ValueError) as exc:
            payload.update({"error": str(exc), "connectivity": True})
        payload["current"] = current
        self.settings.last_check = str(payload["checked_at"])
        self.settings.last_check_epoch = time.time()
        atomic_write_json(self.check_cache_file, payload, mode=0o600)
        return payload

    def cached_check(self, channel: str | None = None) -> dict[str, Any] | None:
        channel = (channel or self.settings.channel).lower()
        path = self.paths.cache / f"last-check-{channel}.json"
        data = read_json(path, default=None)
        return data if isinstance(data, dict) else None


def check_repository_connectivity() -> bool:
    """Best-effort connectivity probe with no credentials or telemetry."""
    try:
        with httpx.Client(timeout=4.0, follow_redirects=False) as client:
            response = client.get(f"{GITHUB_API}/zen", headers={"User-Agent": USER_AGENT})
        return response.status_code < 500
    except (httpx.HTTPError, OSError):
        return False


__all__ = [
    "CACHE_SECONDS",
    "GITHUB_API",
    "GitHubChecker",
    "Release",
    "ReleaseAsset",
    "Version",
    "check_repository_connectivity",
    "clean_release_notes",
    "compare_versions",
    "read_current_version",
]
