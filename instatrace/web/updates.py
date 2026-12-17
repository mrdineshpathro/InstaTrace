"""GitHub release update check (read-only, no telemetry)."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from .. import GITHUB_URL, __version__

RELEASES_API = "https://api.github.com/repos/mrdineshpathro/InstaTrace/releases/latest"
RELEASES_PAGE = "https://github.com/mrdineshpathro/InstaTrace/releases"
CACHE_SECONDS = 900

_cache: dict[str, Any] = {"checked_at": 0.0, "payload": None}


def _version_tuple(value: str) -> tuple[int, int, int]:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", value or "")
    if not match:
        return (0, 0, 0)
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def compare_versions(current: str, latest: str) -> bool:
    """True when ``latest`` is newer than ``current``."""
    return _version_tuple(latest) > _version_tuple(current)


def _clean_notes(notes: str | None) -> str:
    text = (notes or "").strip()
    return text[:4000]


async def check_for_updates(*, force: bool = False, timeout: float = 8.0) -> dict[str, Any]:
    """Query the GitHub releases API and compare against the running version."""
    now = time.time()
    cached = _cache.get("payload")
    if (
        not force
        and isinstance(cached, dict)
        and (now - float(_cache.get("checked_at") or 0)) < CACHE_SECONDS
    ):
        return dict(cached)

    payload: dict[str, Any] = {
        "current": __version__,
        "latest": __version__,
        "update_available": False,
        "release_url": RELEASES_PAGE,
        "published_at": "",
        "notes": "",
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "error": "",
        "repository": GITHUB_URL + "/InstaTrace",
    }
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"InstaTrace/{__version__} (+{GITHUB_URL})",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(RELEASES_API, headers=headers)
        if response.status_code == 404:
            payload["error"] = "No published release was found yet."
        elif response.status_code == 403:
            payload["error"] = "GitHub API rate limit reached; try again later."
        elif response.status_code >= 400:
            payload["error"] = f"GitHub returned HTTP {response.status_code}."
        else:
            data = response.json()
            tag = str(data.get("tag_name") or data.get("name") or "").strip()
            latest = tag.lstrip("vV") or __version__
            payload.update(
                {
                    "latest": latest,
                    "update_available": compare_versions(__version__, latest),
                    "release_url": str(data.get("html_url") or RELEASES_PAGE),
                    "published_at": str(data.get("published_at") or ""),
                    "notes": _clean_notes(data.get("body")),
                    "name": str(data.get("name") or tag),
                }
            )
    except (httpx.HTTPError, ValueError, OSError) as exc:
        payload["error"] = f"Update check failed: {exc.__class__.__name__}: {exc}"
    _cache["checked_at"] = now
    _cache["payload"] = payload
    return dict(payload)


def clear_cache() -> None:
    """Reset the update cache (used by tests)."""
    _cache["checked_at"] = 0.0
    _cache["payload"] = None


__all__ = ["CACHE_SECONDS", "RELEASES_API", "RELEASES_PAGE", "check_for_updates", "clear_cache", "compare_versions"]
