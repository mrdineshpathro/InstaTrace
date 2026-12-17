"""High-level orchestration for checks, downloads, installs and rollbacks."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .backup import BackupManager
from .checker import GitHubChecker, Release, ReleaseAsset, Version, check_repository_connectivity
from .downloader import DownloadedRelease, Downloader
from .errors import ReleaseError, UpdateDisabledError, UpdateError, UpdateLockedError
from .history import HistoryStore
from .installer import Installer, InstallOptions, InstallResult
from .locks import UpdateLock
from .paths import UpdatePaths
from .rollback import RollbackManager
from .settings import CHANNELS, UpdateSettings, normalise_repository
from .verifier import verify_download


def _logger(paths: UpdatePaths) -> logging.Logger:
    logger = logging.getLogger("instatrace.updater")
    if not logger.handlers:
        paths.logs.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(paths.log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


@dataclass
class Progress:
    stage: str = "idle"
    message: str = "Ready"
    percent: int = 0
    downloaded: int = 0
    total: int = 0
    updated_at: float = field(default_factory=time.time)
    error: str = ""
    running: bool = False

    def update(self, stage: str, message: str, downloaded: int = 0, total: int = 0, percent: int | None = None) -> None:
        self.stage = stage
        self.message = message
        self.downloaded = max(0, int(downloaded))
        self.total = max(0, int(total))
        if percent is not None:
            self.percent = max(0, min(100, int(percent)))
        elif self.total:
            self.percent = max(0, min(100, int(self.downloaded * 100 / self.total)))
        self.error = "" if stage != "failed" else self.error
        self.running = stage not in {"idle", "completed", "failed", "rolled_back"}
        self.updated_at = time.time()

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "message": self.message,
            "percent": self.percent,
            "downloaded": self.downloaded,
            "total": self.total,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.updated_at)),
            "error": self.error,
            "running": self.running,
        }


class UpdateManager:
    """Coordinates the updater while keeping every step explicit and auditable."""

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        settings: UpdateSettings | None = None,
        database_path: Path | None = None,
        config_path: Path | None = None,
        dependency_installer: Callable[[Path], None] | None = None,
        migration_runner: Callable[[Path, Path], dict[str, Any]] | None = None,
        health_checker: Callable[[Path], None] | None = None,
        restore_validator: Callable[[], None] | None = None,
    ) -> None:
        self.paths = UpdatePaths.for_root(root)
        self.paths.ensure()
        self.logger = _logger(self.paths)
        self.settings = (settings or UpdateSettings.load(self.paths.update_config)).normalised()
        self.transport = transport
        self.database_path = Path(database_path) if database_path else self.paths.root / "database" / "instatrace.db"
        self.config_path = Path(config_path) if config_path else self.paths.root / "config" / "config.toml"
        self.progress = Progress()
        self._progress_lock = threading.RLock()
        self._busy = threading.Lock()
        self._selected_release: Release | None = None
        self._last_check: dict[str, Any] | None = None
        self._downloaded: DownloadedRelease | None = None
        self.history = HistoryStore(self.paths)
        self.backup_manager = BackupManager(self.paths, keep=self.settings.retain_backups)
        self.lock = UpdateLock(self.paths.lock_file)
        self.checker = self._make_checker()
        self.downloader = Downloader(self.paths, transport=transport)
        self.installer = Installer(
            self.paths,
            backup_manager=self.backup_manager,
            history=self.history,
            dependency_installer=dependency_installer,
            migration_runner=migration_runner,
            health_checker=health_checker,
            lock=self.lock,
        )
        self.rollback_manager = RollbackManager(
            self.paths,
            backup_manager=self.backup_manager,
            history=self.history,
            lock=self.lock,
            validator=restore_validator,
        )
        cached = self.checker.cached_check()
        self._last_check = cached if isinstance(cached, dict) else None

    @property
    def current_version(self) -> str:
        try:
            return self.checker.current_version
        except UpdateError:
            return "unknown"

    def _make_checker(self) -> GitHubChecker:
        return GitHubChecker(self.paths, self.settings, transport=self.transport)

    def _set_progress(self, stage: str, message: str, downloaded: int = 0, total: int = 0, percent: int | None = None) -> None:
        with self._progress_lock:
            self.progress.update(stage, message, downloaded, total, percent)
        self.logger.info("%s: %s (%s%%)", stage, message, self.progress.percent)

    def progress_dict(self) -> dict[str, Any]:
        with self._progress_lock:
            return self.progress.to_dict()

    def _begin(self) -> None:
        if not self._busy.acquire(blocking=False):
            raise UpdateLockedError("Another update operation is already running in this application.")
        with self._progress_lock:
            self.progress = Progress()
            self.progress.update("starting", "Starting update operation", percent=0)

    def _end(self, error: str = "") -> None:
        with self._progress_lock:
            if error:
                self.progress.stage = "failed"
                self.progress.error = error
                self.progress.message = error
                self.progress.running = False
            elif self.progress.stage not in {"completed", "rolled_back"}:
                self.progress.stage = "idle"
                self.progress.message = "Ready"
                self.progress.running = False
            self.progress.updated_at = time.time()
        try:
            self._busy.release()
        except RuntimeError:  # pragma: no cover - defensive
            pass

    def reload_settings(self) -> UpdateSettings:
        self.settings = UpdateSettings.load(self.paths.update_config).normalised()
        self.backup_manager.keep = self.settings.retain_backups
        self.checker = self._make_checker()
        return self.settings

    def update_settings(self, changes: dict[str, Any]) -> UpdateSettings:
        data = self.settings.to_dict()
        allowed = set(data)
        for key, value in (changes or {}).items():
            if key in allowed:
                data[key] = value
        try:
            candidate = UpdateSettings.from_dict(data)
        except Exception as exc:
            raise UpdateError(f"Invalid update settings: {exc}") from exc
        if "repository" in changes:
            candidate.repository = normalise_repository(str(changes["repository"]))
        self.settings = candidate.normalised()
        self.settings.save(self.paths.update_config)
        self.backup_manager.keep = self.settings.retain_backups
        self.checker = self._make_checker()
        self.logger.info("Update settings saved")
        return self.settings

    def check(self, *, force: bool = False, channel: str | None = None, persist_channel: bool = False) -> dict[str, Any]:
        if not self.settings.auto_check and not force:
            raise UpdateDisabledError("Automatic update checks are disabled in Update settings.")
        if channel:
            channel = channel.lower()
            if channel not in CHANNELS:
                raise ReleaseError("Update channel must be 'stable' or 'beta'.")
            if persist_channel:
                self.update_settings({"channel": channel})
        self._begin()
        try:
            self._set_progress("checking", "Contacting the GitHub release API", percent=2)
            result = self.checker.check(force=force, channel=channel)
            self._last_check = result
            self.settings.last_check = str(result.get("checked_at") or "")
            self.settings.last_check_epoch = time.time()
            try:
                self.settings.save(self.paths.update_config)
            except OSError:
                pass
            self._set_progress(
                "completed",
                "Update check complete" if not result.get("error") else str(result["error"]),
                percent=100,
            )
            if result.get("error"):
                self.progress.running = False
            return result
        except Exception as exc:
            self._set_progress("failed", str(exc), percent=100)
            raise
        finally:
            self._end()

    def summary(self) -> dict[str, Any]:
        cached = self._last_check or self.checker.cached_check() or {}
        update_available = bool(cached.get("update_available"))
        if cached.get("error"):
            status = "error"
        elif update_available:
            status = "update_available"
        elif cached:
            status = "current"
        else:
            status = "not_checked"
        return {
            "current": self.current_version,
            "status": status,
            "update_available": update_available,
            "latest": cached.get("latest") or "",
            "latest_stable": cached.get("latest_stable") or "",
            "channel": self.settings.channel,
            "checked_at": cached.get("checked_at") or "",
            "published_at": cached.get("published_at") or "",
            "release_url": cached.get("release_url") or "",
            "notes": cached.get("notes") or "",
            "download_size": int(cached.get("download_size") or 0),
            "compatible": bool(cached.get("compatible")) if cached.get("update_available") else True,
            "compatibility_error": cached.get("compatibility_error") or "",
            "cached": bool(cached),
            "error": cached.get("error") or "",
            "notify": bool(update_available and self.settings.notify),
            "restart_required": self.installer.restart_required(),
        }

    def _release_from_check(self, payload: dict[str, Any]) -> Release:
        release_data = payload.get("release") if isinstance(payload.get("release"), dict) else {}
        version_text = str(release_data.get("version") or payload.get("latest") or "")
        version = Version.parse(version_text)
        assets: dict[str, ReleaseAsset] = {}
        for item in release_data.get("assets") or payload.get("assets") or []:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            name = str(item["name"])
            assets[name] = ReleaseAsset(
                name=name,
                url=str(item.get("url") or ""),
                size=int(item.get("size") or 0),
            )
        return Release(
            version=version,
            tag_name=str(release_data.get("tag_name") or f"v{version}"),
            name=str(release_data.get("name") or f"v{version}"),
            notes=str(release_data.get("notes") or payload.get("notes") or ""),
            published_at=str(release_data.get("published_at") or payload.get("published_at") or ""),
            prerelease=bool(release_data.get("prerelease")),
            html_url=str(release_data.get("release_url") or payload.get("release_url") or ""),
            assets=assets,
        )

    def download(self, *, force_check: bool = False, progress: bool = True) -> DownloadedRelease:
        self._begin()
        try:
            payload = self._last_check
            if force_check or not payload:
                payload = self.checker.check(force=True)
                self._last_check = payload
            if payload.get("error"):
                raise UpdateError(str(payload["error"]))
            if not payload.get("update_available"):
                raise UpdateError("The installed version is already the latest available release.")
            if not payload.get("compatible"):
                raise UpdateError(str(payload.get("compatibility_error") or "This release is not compatible."))
            release = self._release_from_check(payload)
            self._selected_release = release
            self._set_progress("downloading", "Downloading signed release assets", percent=5)
            callback = (
                lambda stage, message, done, total, percent: self._set_progress(stage, message, done, total, percent)
            ) if progress else None
            downloaded = self.downloader.download_release(release, progress=callback)
            self._set_progress("verifying", "Verifying signature and checksums", percent=90)
            verify_download(downloaded, release)
            self._downloaded = downloaded
            self.downloader.cleanup(parts=2)
            self._set_progress("completed", f"Verified v{release.version} is ready to install", percent=100)
            return downloaded
        except Exception as exc:
            self._set_progress("failed", str(exc), percent=100)
            raise
        finally:
            self._end()

    def prepare(self, *, force_check: bool = False) -> dict[str, Any]:
        """Check and download in one explicit user action."""
        self.check(force=force_check, persist_channel=False)
        downloaded = self.download(force_check=False)
        return downloaded.public_dict()

    def install(
        self,
        *,
        actor: str = "cli",
        restart_after: bool = True,
        confirm: bool = True,
    ) -> InstallResult:
        if not confirm:
            raise UpdateError("Installation requires explicit confirmation.")
        downloaded = self._downloaded or self.downloader.latest_download()
        if downloaded is None:
            # Downloading owns the busy flag; finish it before starting install.
            downloaded = self.download(force_check=True)
        self._begin()
        try:
            payload = self._last_check or self.checker.cached_check() or {}
            if payload.get("error"):
                raise UpdateError(str(payload["error"]))
            release = downloaded.release
            current = Version.parse(self.current_version)
            if release.version <= current:
                raise UpdateError(
                    f"Refusing a downgrade or reinstall: installed {current}, package {release.version}."
                )
            self._set_progress("backup", "Creating a rollback backup", percent=5)
            options = InstallOptions(
                auto_backup=self.settings.auto_backup,
                auto_rollback=self.settings.auto_rollback,
                restart_after=restart_after,
                actor=actor,
                database_path=self.database_path,
                config_path=self.config_path,
            )
            def callback(stage: str, message: str, done: int, total: int, percent: int) -> None:
                self._set_progress(stage, message, done, total, percent)

            result = self.installer.install(downloaded, release=release, options=options, progress=callback)
            self._downloaded = None
            self.reload_settings()
            self._set_progress("completed", f"Installed v{result.version}; restart required", percent=100)
            return result
        except Exception as exc:
            self._set_progress("failed", str(exc), percent=100)
            raise
        finally:
            self._end()

    def rollback(self, backup_id: str | None = None, *, actor: str = "cli", restore_data: bool = False) -> dict[str, Any]:
        self._begin()
        try:
            self._set_progress("rolling_back", "Restoring the previous installation", percent=20)
            result = self.rollback_manager.rollback(backup_id, restore_data=restore_data, actor=actor)
            self._set_progress("rolled_back", f"Rolled back to v{result['to_version']}", percent=100)
            return result
        except Exception as exc:
            self._set_progress("failed", str(exc), percent=100)
            raise
        finally:
            self._end()

    def recover_pending(self) -> dict[str, Any]:
        try:
            result = self.installer.recover_pending()
            if result.get("recovered"):
                self.logger.warning("Recovered an interrupted update transaction")
            return result
        except Exception as exc:
            self.logger.error("Update recovery failed: %s", exc)
            return {"recovered": False, "error": str(exc)}

    def status(self) -> dict[str, Any]:
        return {
            "current": self.current_version,
            "settings": self.settings.public_dict(),
            "summary": self.summary(),
            "progress": self.progress_dict(),
            "history": self.history.recent(limit=30),
            "backups": self.rollback_manager.list(),
            "restart_required": self.installer.restart_required(),
            "busy": self._busy.locked(),
            "lock": self.lock.read(),
            "paths": {
                "updates": str(self.paths.updates),
                "backups": str(self.paths.backups),
                "logs": str(self.paths.logs),
                "update_config": str(self.paths.update_config),
            },
        }

    def center(self, *, force: bool = False) -> dict[str, Any]:
        """Read-only dashboard snapshot; does not contact GitHub unless forced."""
        if force:
            self.check(force=True)
        return self.status()

    def connectivity(self) -> bool:
        return check_repository_connectivity()

    def auto(self, *, actor: str = "auto") -> dict[str, Any]:
        """Execute the user's configured policy; never installs by default."""
        result: dict[str, Any] = {"checked": False, "downloaded": False, "installed": False}
        payload = self.check(force=True)
        result["checked"] = True
        result["update_available"] = bool(payload.get("update_available"))
        result["latest"] = payload.get("latest")
        if not payload.get("update_available"):
            return result
        if self.settings.auto_download:
            self.download()
            result["downloaded"] = True
        if self.settings.auto_install and not self.settings.ask_before_install:
            self.install(actor=actor, confirm=True)
            result["installed"] = True
        return result

    def start_download(self, *, actor: str = "web") -> dict[str, Any]:
        self._start_thread("download", lambda: self.download(), actor)
        return self.progress_dict()

    def start_install(self, *, actor: str = "web") -> dict[str, Any]:
        self._start_thread("install", lambda: self.install(actor=actor, confirm=True), actor)
        return self.progress_dict()

    def _start_thread(self, action: str, function: Callable[[], Any], actor: str) -> None:
        if self._busy.locked():
            raise UpdateLockedError("An update operation is already running.")
        def runner() -> None:
            try:
                function()
            except Exception as exc:
                self.logger.error("%s failed: %s", action, exc)
        thread = threading.Thread(target=runner, name=f"instatrace-update-{action}", daemon=True)
        thread.start()

    def mark_restart(self) -> None:
        self.installer._write_restart_marker(self.current_version)

    def clear_restart_marker(self) -> None:
        self.installer.clear_restart_marker()


__all__ = ["Progress", "UpdateManager"]
