"""Persistent, least-privilege update preferences (``config/update.json``)."""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .errors import ReleaseError
from .fsutil import atomic_write_json, read_json

DEFAULT_REPOSITORY = "https://github.com/mrdineshpathro/InstaTrace"
CHANNELS = ("stable", "beta")
_OWNER_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def normalise_repository(value: str | None) -> str:
    """Return a canonical https://github.com/owner/repo URL.

    Only GitHub repository URLs are accepted so an update can never be pointed
    at an arbitrary host by a typo or a malicious config file.
    """
    text = (value or DEFAULT_REPOSITORY).strip().rstrip("/")
    if text.endswith(".git"):
        text = text[:-4]
    parsed = urlparse(text)
    if parsed.scheme not in {"https", "http"}:
        raise ReleaseError("Update repository must be an https://github.com URL.")
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in {"github.com", "www.github.com"}:
        raise ReleaseError("Update repository must be hosted on github.com over HTTPS.")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ReleaseError("Update repository URL must not contain credentials, a query or a fragment.")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2 or not _OWNER_REPO.match("/".join(parts)):
        raise ReleaseError("Update repository must have the form https://github.com/owner/repository.")
    return f"https://github.com/{parts[0]}/{parts[1]}"


@dataclass
class UpdateSettings:
    """User-controlled update policy.

    Automatic installation is deliberately disabled by default. Merely checking
    for releases is safe and can be enabled independently.
    """

    auto_check: bool = True
    check_on_startup: bool = True
    check_interval_hours: int = 24
    notify: bool = True
    auto_download: bool = False
    auto_install: bool = False
    channel: str = "stable"
    ask_before_install: bool = True
    auto_backup: bool = True
    auto_rollback: bool = True
    repository: str = DEFAULT_REPOSITORY
    retain_backups: int = 5
    last_check: str = ""
    last_check_epoch: float = 0.0

    def normalised(self) -> UpdateSettings:
        channel = str(self.channel or "stable").strip().lower()
        if channel not in CHANNELS:
            channel = "stable"
        interval = max(1, min(720, int(self.check_interval_hours or 24)))
        retain = max(1, min(20, int(self.retain_backups or 5)))
        return UpdateSettings(
            auto_check=bool(self.auto_check),
            check_on_startup=bool(self.check_on_startup),
            check_interval_hours=interval,
            notify=bool(self.notify),
            auto_download=bool(self.auto_download),
            auto_install=bool(self.auto_install),
            channel=channel,
            ask_before_install=bool(self.ask_before_install),
            auto_backup=bool(self.auto_backup),
            auto_rollback=bool(self.auto_rollback),
            repository=normalise_repository(self.repository),
            retain_backups=retain,
            last_check=str(self.last_check or ""),
            last_check_epoch=max(0.0, float(self.last_check_epoch or 0.0)),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.normalised())

    def public_dict(self) -> dict[str, Any]:
        """Settings safe to return to the dashboard."""
        data = self.to_dict()
        data["auto_install_effective"] = bool(data["auto_install"] and not data["ask_before_install"])
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> UpdateSettings:
        raw = data or {}
        base = cls()
        values: dict[str, Any] = {}
        for field in fields(cls):
            if field.name not in raw:
                continue
            value = raw[field.name]
            if field.type is bool or field.name in {
                "auto_check",
                "check_on_startup",
                "notify",
                "auto_download",
                "auto_install",
                "ask_before_install",
                "auto_backup",
                "auto_rollback",
            }:
                value = _as_bool(value, bool(getattr(base, field.name)))
            elif field.name in {"check_interval_hours", "retain_backups"}:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    value = getattr(base, field.name)
            elif field.name == "last_check_epoch":
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    value = 0.0
            else:
                value = str(value or "")
            values[field.name] = value
        return cls(**values).normalised()

    @classmethod
    def load(cls, path: Path, *, env: dict[str, str] | None = None) -> UpdateSettings:
        raw = read_json(path, default=None)
        settings = cls.from_dict(raw if isinstance(raw, dict) else None)
        environment = env if env is not None else os.environ
        repo = environment.get("INSTATRACE_UPDATE_REPOSITORY", "").strip()
        channel = environment.get("INSTATRACE_UPDATE_CHANNEL", "").strip().lower()
        if repo:
            settings.repository = normalise_repository(repo)
        if channel in CHANNELS:
            settings.channel = channel
        return settings.normalised()

    def save(self, path: Path) -> None:
        atomic_write_json(path, self.to_dict(), mode=0o600)

    def mark_checked(self, timestamp: str, epoch: float) -> None:
        self.last_check = timestamp
        self.last_check_epoch = float(epoch)


__all__ = [
    "CHANNELS",
    "DEFAULT_REPOSITORY",
    "UpdateSettings",
    "normalise_repository",
]
