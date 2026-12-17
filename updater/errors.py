"""Exception hierarchy for the InstaTrace updater."""

from __future__ import annotations


class UpdateError(RuntimeError):
    """Base class for a safe, user-presentable update failure."""


class UpdateDisabledError(UpdateError):
    """The requested action is disabled by user settings."""


class UpdateLockedError(UpdateError):
    """Another update process or an interrupted transaction holds the lock."""


class NetworkError(UpdateError):
    """GitHub or the release asset host could not be reached."""


class RateLimitError(NetworkError):
    """The GitHub API rate limit was exhausted."""


class ReleaseError(UpdateError):
    """Release metadata is missing, malformed or incompatible."""


class SignatureError(UpdateError):
    """The publisher signature or checksum is invalid."""


class ArchiveError(UpdateError):
    """A release archive is unsafe, corrupt or incomplete."""


class BackupError(UpdateError):
    """The installation could not be backed up or restored."""


class MigrationError(UpdateError):
    """A staged release validation failed."""


class HealthCheckError(UpdateError):
    """The staged or activated application failed validation."""


class InstallError(UpdateError):
    """Activation of a verified release failed."""


__all__ = [
    "ArchiveError",
    "BackupError",
    "HealthCheckError",
    "InstallError",
    "MigrationError",
    "NetworkError",
    "RateLimitError",
    "ReleaseError",
    "SignatureError",
    "UpdateDisabledError",
    "UpdateError",
    "UpdateLockedError",
]
