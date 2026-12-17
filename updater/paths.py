"""Filesystem layout for updates, backups, logs and the centralized VERSION."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def installation_root(root: Path | str | None = None) -> Path:
    """Resolve the installation root without importing the app package."""
    if root is not None:
        return Path(root).expanduser().resolve()
    env_home = os.environ.get("INSTATRACE_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    candidate = Path(__file__).resolve().parent.parent
    if (candidate / "instatrace").is_dir():
        return candidate
    return Path.cwd().resolve()


@dataclass(frozen=True)
class UpdatePaths:
    """All mutable update paths, rooted inside the installation."""

    root: Path

    @classmethod
    def for_root(cls, root: Path | str | None = None) -> UpdatePaths:
        return cls(installation_root(root))

    @property
    def version_file(self) -> Path:
        return self.root / "VERSION"

    @property
    def updates(self) -> Path:
        return self.root / "updates"

    @property
    def downloads(self) -> Path:
        return self.updates / "downloads"

    @property
    def staging(self) -> Path:
        return self.updates / "staging"

    @property
    def activation(self) -> Path:
        return self.updates / "activation"

    @property
    def cache(self) -> Path:
        return self.updates / "cache"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def update_config(self) -> Path:
        return self.root / "config" / "update.json"

    @property
    def history(self) -> Path:
        return self.updates / "history.json"

    @property
    def state_file(self) -> Path:
        return self.updates / "state.json"

    @property
    def lock_file(self) -> Path:
        return self.updates / "update.lock"

    @property
    def journal(self) -> Path:
        return self.updates / "transaction.json"

    @property
    def restart_marker(self) -> Path:
        return self.updates / "restart-required"

    @property
    def log_file(self) -> Path:
        return self.logs / "updater.log"

    def ensure(self) -> UpdatePaths:
        for directory in (
            self.updates,
            self.downloads,
            self.staging,
            self.activation,
            self.cache,
            self.backups,
            self.logs,
            self.update_config.parent,
        ):
            directory.mkdir(parents=True, exist_ok=True)
            try:
                directory.chmod(0o700)
            except OSError:  # pragma: no cover - Windows / restricted filesystems
                pass
        return self

    def relative(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.root))
        except (OSError, ValueError):
            return str(path)


__all__ = ["UpdatePaths", "installation_root"]
