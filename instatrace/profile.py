"""Public Instagram profile discovery.

Uses only public, unauthenticated endpoints:

1. ``/api/v1/users/web_profile_info/`` (the public web profile JSON endpoint)
2. the public profile HTML page (Open Graph metadata)

InstaTrace never authenticates, never uses session cookies and never tries to
read beyond what a logged-out browser can see. When Instagram gates an endpoint
the tool records that fact instead of guessing.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import unquote

import httpx
from bs4 import BeautifulSoup

from .config import AppConfig
from .extract import normalize_url
from .http import HttpError, RateLimiter, request_with_retry
from .models import ProfileInfo, utcnow
from .utils import normalise_username

#: Public web app identifier used by instagram.com itself for this endpoint.
IG_APP_ID = "936619743392459"

API_ENDPOINT = "https://i.instagram.com/api/v1/users/web_profile_info/"
PAGE_ENDPOINT = "https://www.instagram.com/{username}/"

_JSON_HEADERS = {
    "x-ig-app-id": IG_APP_ID,
    "Accept": "*/*",
    "Referer": "https://www.instagram.com/",
    "X-Requested-With": "XMLHttpRequest",
}

_COUNT_RE = r"([\d.,]+\s*[KMB]?)"
_FOLLOWERS_RE = re.compile(_COUNT_RE + r"\s+Followers?", re.IGNORECASE)
_FOLLOWING_RE = re.compile(_COUNT_RE + r"\s+Following", re.IGNORECASE)
_POSTS_RE = re.compile(_COUNT_RE + r"\s+Posts?", re.IGNORECASE)
_EDGE_FOLLOWERS_RE = re.compile(r'"edge_followed_by"\s*:\s*\{\s*"count"\s*:\s*(\d+)')
_EDGE_FOLLOWING_RE = re.compile(r'"edge_follow"\s*:\s*\{\s*"count"\s*:\s*(\d+)')
_EDGE_MEDIA_RE = re.compile(
    r'"edge_owner_to_timeline_media"\s*:\s*\{\s*"count"\s*:\s*(\d+)'
)
_BIO_LINK_RE = re.compile(r'"external_url"\s*:\s*"([^"]+)"')

NOT_FOUND_MARKERS = (
    "sorry, this page isn't available",
    "the link you followed may be broken",
    "page not found",
    "user not found",
)

PRIVATE_MARKERS = (
    "this account is private",
    "this account's privacy settings",
    "account is private",
)

LOGIN_MARKERS = (
    "login • instagram",
    '"require_login":true',
    "log in to continue",
    "you must log in",
)


def parse_count(value: str) -> int | None:
    """Parse Instagram's ``1,234`` / ``1.2K`` / ``12M`` counters."""
    if value is None:
        return None
    text = str(value).strip().replace("\u00a0", " ")
    match = re.match(r"^([\d.,]+)\s*([KMB])?$", text, re.IGNORECASE)
    if not match:
        return None
    number_part, suffix = match.group(1), (match.group(2) or "").upper()
    if suffix:
        number_part = number_part.replace(",", "")
    else:
        number_part = number_part.replace(",", "").replace(".", "")
    try:
        number = float(number_part)
    except ValueError:
        return None
    multiplier = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[suffix]
    return int(number * multiplier)


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\\u0026", "&").split())


def _extract_links(user: dict[str, Any]) -> list[str]:
    links: list[str] = []
    external = _clean_text(user.get("external_url"))
    if external:
        links.append(external)
    for item in user.get("bio_links") or []:
        if isinstance(item, dict):
            candidate = _clean_text(item.get("url") or item.get("lynx_url"))
            if candidate:
                links.append(candidate)
        elif isinstance(item, str):
            links.append(item)
    cleaned: list[str] = []
    for link in links:
        normalised = normalize_url(link)
        if normalised and normalised not in cleaned:
            cleaned.append(normalised)
    return cleaned


def parse_profile_api(payload: Any, username: str) -> ProfileInfo | None:
    """Extract a :class:`ProfileInfo` from the web_profile_info JSON payload."""
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    user = data.get("user") if isinstance(data, dict) else None
    if not isinstance(user, dict):
        return None

    found_username = _clean_text(user.get("username"))
    if not found_username:
        return None
    if normalise_username(found_username) != normalise_username(username):
        return None  # Defensive: never attribute another account's data.

    followers = following = posts = None
    edge_followed_by = user.get("edge_followed_by")
    if isinstance(edge_followed_by, dict):
        followers = parse_count(str(edge_followed_by.get("count", "")))
    edge_follow = user.get("edge_follow")
    if isinstance(edge_follow, dict):
        following = parse_count(str(edge_follow.get("count", "")))
    edge_media = user.get("edge_owner_to_timeline_media")
    if isinstance(edge_media, dict):
        posts = parse_count(str(edge_media.get("count", "")))

    is_private = bool(user.get("is_private"))
    info = ProfileInfo(
        username=found_username,
        url=PAGE_ENDPOINT.format(username=found_username),
        status="private" if is_private else "ok",
        full_name=_clean_text(user.get("full_name")),
        biography=_clean_text(user.get("biography")),
        is_private=is_private,
        is_verified=bool(user.get("is_verified")),
        is_business=bool(user.get("is_business_account")),
        business_category=_clean_text(
            user.get("business_category_name") or user.get("category_name")
        ),
        follower_count=followers,
        following_count=following,
        post_count=posts,
        profile_pic_url=_clean_text(user.get("profile_pic_url_hd") or user.get("profile_pic_url")),
        external_url=_clean_text(user.get("external_url")),
        external_links=_extract_links(user),
        contact_email=_clean_text(user.get("business_email")),
        contact_phone=_clean_text(user.get("business_phone_number")),
        source="public web_profile_info API",
        notes="" if not is_private else "Profile is private; only public metadata was read.",
    )
    return info


def parse_profile_html(html: str, username: str) -> ProfileInfo:
    """Best-effort profile metadata from the public HTML page."""
    info = ProfileInfo(
        username=username,
        url=PAGE_ENDPOINT.format(username=username),
        source="public profile HTML page",
    )
    text = html or ""
    lowered = text.lower()

    if any(marker in lowered for marker in NOT_FOUND_MARKERS):
        info.status = "not_found"
        info.notes = "Instagram reports this page as unavailable or removed."
        return info

    soup = BeautifulSoup(text, "html.parser")
    meta_description = ""
    og_description = ""
    og_title = ""
    for tag in soup.find_all("meta"):
        prop = (tag.get("property") or tag.get("name") or "").lower()
        content = tag.get("content") or ""
        if prop == "og:description":
            og_description = content
        elif prop == "description":
            meta_description = content
        elif prop == "og:title":
            og_title = content
        elif prop == "og:image" and not info.profile_pic_url:
            info.profile_pic_url = content

    description = og_description or meta_description
    if description:
        followers = _FOLLOWERS_RE.search(description)
        following = _FOLLOWING_RE.search(description)
        posts = _POSTS_RE.search(description)
        info.follower_count = parse_count(followers.group(1)) if followers else None
        info.following_count = parse_count(following.group(1)) if following else None
        info.post_count = parse_count(posts.group(1)) if posts else None
        if " - " in description:
            tail = description.split(" - ", 1)[1]
            info.biography = info.biography or _clean_text(tail)

    if og_title:
        title_match = re.match(r"^(?P<name>.*?)\s*\(@(?P<user>[A-Za-z0-9._]+)\)", og_title)
        if title_match:
            info.full_name = _clean_text(title_match.group("name"))
            if normalise_username(title_match.group("user")) != normalise_username(username):
                info.notes = "Page title references a different handle; treat with caution."

    for pattern, attribute in (
        (_EDGE_FOLLOWERS_RE, "follower_count"),
        (_EDGE_FOLLOWING_RE, "following_count"),
        (_EDGE_MEDIA_RE, "post_count"),
    ):
        if getattr(info, attribute) is None:
            match = pattern.search(text)
            if match:
                setattr(info, attribute, parse_count(match.group(1)))

    bio_link = _BIO_LINK_RE.search(text)
    if bio_link:
        candidate = bio_link.group(1).replace("\\/", "/").replace("\\u0026", "&")
        info.external_url = unquote(candidate)
        links = _extract_links({"external_url": info.external_url})
        info.external_links = links

    is_private = any(marker in lowered for marker in PRIVATE_MARKERS)
    login_wall = any(marker in lowered for marker in LOGIN_MARKERS)

    if is_private:
        info.status = "private"
        info.is_private = True
        info.notes = "Profile is private; only public metadata was read."
    elif info.follower_count is not None or info.full_name or info.biography:
        info.status = "ok"
        info.notes = info.notes or "Metadata parsed from the public HTML page."
    elif login_wall:
        info.status = "login_wall"
        info.notes = (
            "Instagram served a login wall for the public page. "
            "InstaTrace does not bypass authentication; results are limited to "
            "search-engine indexed data."
        )
    else:
        info.status = "unknown"
        info.notes = "No public metadata could be parsed; the page layout may have changed."

    info.is_business = bool(info.business_category)
    return info


async def fetch_profile(
    client: httpx.AsyncClient,
    username: str,
    config: AppConfig,
    rate_limiter: RateLimiter | None = None,
) -> ProfileInfo:
    """Resolve public profile metadata, trying the JSON API then the HTML page."""
    notes: list[str] = []

    try:
        response = await request_with_retry(
            client,
            "GET",
            API_ENDPOINT,
            params={"username": username},
            headers=_JSON_HEADERS,
            retries=config.max_retries,
            rate_limiter=rate_limiter,
        )
        try:
            payload = response.json()
        except (json.JSONDecodeError, ValueError):
            payload = None
        info = parse_profile_api(payload, username)
        if info is not None:
            return info
        notes.append("Public profile JSON returned no usable user object.")
    except HttpError as exc:
        if exc.status_code == 404:
            return ProfileInfo(
                username=username,
                url=PAGE_ENDPOINT.format(username=username),
                status="not_found",
                source="public web_profile_info API",
                notes="Instagram returned 404 for this username.",
                fetched_at=utcnow(),
            )
        notes.append(f"Profile JSON request failed ({exc}).")

    try:
        response = await request_with_retry(
            client,
            "GET",
            PAGE_ENDPOINT.format(username=username),
            headers={"Accept": "text/html,application/xhtml+xml"},
            retries=config.max_retries,
            rate_limiter=rate_limiter,
        )
        info = parse_profile_html(response.text, username)
    except HttpError as exc:
        status = "not_found" if exc.status_code == 404 else "error"
        return ProfileInfo(
            username=username,
            url=PAGE_ENDPOINT.format(username=username),
            status=status,
            source="public profile HTML page",
            notes="; ".join(notes + [f"Public page request failed ({exc})."]),
        )

    if notes:
        info.notes = "; ".join(notes + ([info.notes] if info.notes else []))
    return info


def profile_links(profile: ProfileInfo, target: str) -> list[str]:
    """All Instagram URLs mentioned by the public profile itself."""
    from .extract import extract_instagram_urls

    links: list[str] = [profile.url]
    for value in (profile.external_url, *profile.external_links):
        if not value:
            continue
        normalized = normalize_url(value)
        if normalized and "instagram.com" in normalized:
            links.append(normalized)
        for ig_url in extract_instagram_urls(value):
            links.append(ig_url)
    ordered: list[str] = []
    for link in links:
        if link not in ordered:
            ordered.append(link)
    return ordered


def profile_is_relevant(profile: ProfileInfo, target: str) -> bool:
    return normalise_username(profile.username) == normalise_username(target)


__all__ = [
    "API_ENDPOINT",
    "IG_APP_ID",
    "PAGE_ENDPOINT",
    "fetch_profile",
    "parse_count",
    "parse_profile_api",
    "parse_profile_html",
    "profile_is_relevant",
    "profile_links",
]
