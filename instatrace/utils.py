"""Small, dependency-free helpers: validation, paths and text utilities."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

#: Instagram usernames: 1-30 chars, letters, digits, periods and underscores.
USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
_PROFILE_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?instagram\.com/"
    r"(?P<user>[A-Za-z0-9._]{1,30})/?(?:[?#].*)?$",
    re.IGNORECASE,
)
_UNSAFE_PATH_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class ValidationError(ValueError):
    """Raised when user input cannot be safely processed."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def validate_username(raw: str) -> str:
    """Validate and normalise a plain username or Instagram profile URL."""
    if raw is None:
        raise ValidationError("Username is required.")
    value = str(raw).strip().strip("'\"").strip()
    if not value:
        raise ValidationError("Username is required.")
    if value.startswith("@") and not value.startswith("@@"):
        value = value[1:]
    match = _PROFILE_URL_RE.match(value)
    if match:
        value = match.group("user")
    elif "/" in value or "instagram.com" in value.lower():
        raise ValidationError(
            f"'{raw}' is not a plain Instagram username. "
            "Provide a handle such as 'example_user'."
        )
    value = value.rstrip("/")
    if not USERNAME_RE.match(value):
        raise ValidationError(
            f"Invalid Instagram username '{value}'. Use 1-30 letters, numbers, "
            "periods or underscores."
        )
    if value.startswith(".") or value.endswith(".") or ".." in value:
        raise ValidationError(
            f"Invalid Instagram username '{value}'. Periods cannot lead, trail or repeat."
        )
    return value


def normalise_username(raw: str) -> str:
    """Lower-case form used for case-insensitive comparisons only."""
    return str(raw or "").strip().lstrip("@").lower()


def is_valid_username(value: str) -> bool:
    try:
        validate_username(value)
    except ValidationError:
        return False
    return True


def safe_path_component(value: str, fallback: str = "unknown") -> str:
    """Turn untrusted text into one safe filesystem path component."""
    cleaned = _UNSAFE_PATH_CHARS.sub("_", str(value)).strip().strip(".")
    cleaned = cleaned.replace("..", "_")
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:120] or fallback


def ensure_dir(path: os.PathLike[str] | str) -> Path:
    directory = Path(path).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def atomic_write_text(path: os.PathLike[str] | str, content: str, encoding: str = "utf-8") -> Path:
    """Write text atomically so an interruption never leaves a partial file."""
    target = Path(path)
    ensure_dir(target.parent)
    temporary = target.with_name(target.name + ".tmp")
    with open(temporary, "w", encoding=encoding, newline="\n") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)
    return target


def append_line(path: os.PathLike[str] | str, line: str, encoding: str = "utf-8") -> None:
    """Append one line and flush it immediately."""
    target = Path(path)
    ensure_dir(target.parent)
    with open(target, "a", encoding=encoding, newline="\n") as handle:
        handle.write(line.rstrip("\n") + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def dedupe_preserving_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def human_number(value: int | None) -> str:
    try:
        return f"{int(value or 0):,}"
    except (TypeError, ValueError):
        return "0"


def truncate(text: str, limit: int = 160) -> str:
    compact = " ".join(str(text).split())
    return compact if len(compact) <= limit else compact[: max(0, limit - 1)].rstrip() + "…"


def mentions_username(text: str, username: str) -> bool:
    """Case-insensitive exact-handle mention check (prevents prefix matches)."""
    if not text or not username:
        return False
    target = re.escape(normalise_username(username))
    pattern = re.compile(
        rf"(?<![A-Za-z0-9_.])@?{target}(?![A-Za-z0-9_]|\.[A-Za-z0-9_])",
        re.IGNORECASE,
    )
    return bool(pattern.search(text))


__all__ = [
    "USERNAME_RE",
    "ValidationError",
    "append_line",
    "atomic_write_text",
    "dedupe_preserving_order",
    "ensure_dir",
    "human_number",
    "is_valid_username",
    "mentions_username",
    "normalise_username",
    "safe_path_component",
    "truncate",
    "utcnow",
    "validate_username",
]
