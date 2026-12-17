"""Secure, local-first self-update support for InstaTrace OSINT.

The updater never executes release notes, never runs a remote shell command,
never elevates privileges and refuses unsigned packages. All user data paths
(``results``, ``database``, ``config``) are outside the activation allow-list.
"""

from __future__ import annotations

from pathlib import Path

from .backup import BackupInfo, BackupManager
from .checker import GitHubChecker, Release, ReleaseAsset, Version, compare_versions, read_current_version
from .downloader import DownloadedRelease, Downloader
from .errors import (
    ArchiveError,
    BackupError,
    HealthCheckError,
    InstallError,
    MigrationError,
    NetworkError,
    RateLimitError,
    ReleaseError,
    SignatureError,
    UpdateDisabledError,
    UpdateError,
    UpdateLockedError,
)
from .installer import Installer, InstallOptions, InstallResult
from .manager import Progress, UpdateManager
from .rollback import RollbackManager
from .scheduler import UpdateScheduler
from .settings import CHANNELS, DEFAULT_REPOSITORY, UpdateSettings
from .verifier import VerifiedRelease, extract_archive, verify_download, verify_signature


def _version() -> str:
    for candidate in (
        Path(__file__).resolve().parent.parent / "VERSION",
        Path(__file__).resolve().parent / "VERSION",
    ):
        try:
            text = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text
    try:
        from importlib.metadata import version

        return version("instatrace")
    except Exception:  # pragma: no cover - source tree always has VERSION
        return "0.0.0"


__version__ = _version()

__all__ = [
    "ArchiveError",
    "BackupError",
    "BackupInfo",
    "BackupManager",
    "CHANNELS",
    "DEFAULT_REPOSITORY",
    "DownloadedRelease",
    "Downloader",
    "GitHubChecker",
    "HealthCheckError",
    "InstallError",
    "InstallOptions",
    "InstallResult",
    "Installer",
    "MigrationError",
    "NetworkError",
    "Progress",
    "RateLimitError",
    "Release",
    "ReleaseAsset",
    "ReleaseError",
    "RollbackManager",
    "SignatureError",
    "UpdateDisabledError",
    "UpdateError",
    "UpdateLockedError",
    "UpdateManager",
    "UpdateScheduler",
    "UpdateSettings",
    "VerifiedRelease",
    "Version",
    "__version__",
    "compare_versions",
    "extract_archive",
    "read_current_version",
    "verify_download",
    "verify_signature",
]
