"""Small, dependency-free helpers: input validation and safe file handling."""

from __future__ import annotations

import os
import re
from pathlib import Path

from .models import utcnow

#: Instagram usernames: 1-30 chars, letters, digits, periods and underscores.
USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")

#: Matches a username inside a pasted profile URL.
_PROFILE_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.|m\.)?(?:instagram\.com|instagr\.am)/"
    r"(?P<user>[A-Za-z0-9._]{1,30})/?(?:[?#].*)?$",
    re.IGNORECASE,
)

#: Characters that must never appear in a filesystem path we create.
_UNSAFE_PATH_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class ValidationError(ValueError):
    """Raised when user input cannot be safely processed."""


def validate_username(raw: str) -> str:
    """Validate and normalise a username.

    Accepts plain usernames, ``@username`` and full profile URLs.

    Raises:
        ValidationError: if the input is empty or not a legal Instagram handle.
    """
    if raw is None:
        raise ValidationError("Username is required.")
    value = str(raw).strip()
    if not value:
        raise ValidationError("Username is required.")

    # Strip common copy/paste artefacts.
    value = value.strip().strip("'\"").strip()

    if value.startswith("@") and not value.startswith("@@"):
        value = value[1:]

    url_match = _PROFILE_URL_RE.match(value)
    if url_match:
        value = url_match.group("user")
    elif "/" in value or "instagram.com" in value.lower():
        # Reject deep links: /p/<shortcode> is not a username.
        raise ValidationError(
            f"'{raw}' is not a plain Instagram username. "
            "Provide a handle such as 'example_user'."
        )

    value = value.rstrip("/")
    if not USERNAME_RE.match(value):
        raise ValidationError(
            f"Invalid Instagram username '{value}'. Usernames are 1-30 characters "
            "and may contain letters, numbers, periods and underscores only."
        )
    if value.startswith(".") or value.endswith(".") or ".." in value:
        raise ValidationError(
            f"Invalid Instagram username '{value}'. Periods cannot lead, trail or repeat."
        )
    return value


def normalise_username(raw: str) -> str:
    """Lower-case form used for case-insensitive comparison only."""
    return raw.strip().lstrip("@").lower()


def is_valid_username(value: str) -> bool:
    """Non-raising wrapper around :func:`validate_username`."""
    try:
        validate_username(value)
    except ValidationError:
        return False
    return True


def safe_path_component(value: str, fallback: str = "unknown") -> str:
    """Turn untrusted text into a single safe path component."""
    cleaned = _UNSAFE_PATH_CHARS.sub("_", str(value)).strip().strip(".")
    cleaned = cleaned.replace("..", "_")
    cleaned = re.sub(r"\s+", "_", cleaned)
    if not cleaned:
        return fallback
    return cleaned[:120]


def ensure_dir(path: os.PathLike[str] | str) -> Path:
    """Create a directory (and parents) and return it as a :class:`Path`."""
    directory = Path(path).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def unique_path(path: os.PathLike[str] | str) -> Path:
    """Return ``path`` or the first free ``name_2``, ``name_3``... variant."""
    candidate = Path(path)
    if not candidate.exists():
        return candidate
    stem, suffix, parent = candidate.stem, candidate.suffix, candidate.parent
    index = 2
    while True:
        alternative = parent / f"{stem}_{index}{suffix}"
        if not alternative.exists():
            return alternative
        index += 1


def atomic_write_text(path: os.PathLike[str] | str, content: str, encoding: str = "utf-8") -> Path:
    """Write text atomically so an interrupted scan never leaves half a report."""
    target = Path(path)
    ensure_dir(target.parent)
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding=encoding, newline="\n") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return target


def scan_stamp(moment: object | None = None) -> str:
    """Filesystem-friendly UTC timestamp such as ``20260117T101500Z``."""
    value = moment or utcnow()
    return value.strftime("%Y%m%dT%H%M%SZ")  # type: ignore[attr-defined]


def truncate(text: str, limit: int = 160) -> str:
    """Collapse whitespace and shorten long text for terminal display."""
    compact = " ".join(str(text).split())
    if len(compact) <= limit:
        return compact
    return compact[: max(0, limit - 1)].rstrip() + "…"


def human_number(value: int | None) -> str:
    """Format counters with thousands separators (``None`` -> ``n/a``)."""
    if value is None:
        return "n/a"
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "n/a"


def dedupe_preserving_order(items: list[str]) -> list[str]:
    """Remove duplicates while keeping the original ordering."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def mask_secret(secret: str, visible: int = 4) -> str:
    """Mask an API key for display."""
    if not secret:
        return ""
    if len(secret) <= visible * 2:
        return "*" * len(secret)
    return f"{secret[:visible]}…{secret[-visible:]}"
