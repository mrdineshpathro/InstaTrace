"""Verified, transactional installation of an InstaTrace release."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .backup import BackupInfo, BackupManager
from .checker import Release, Version, read_current_version
from .downloader import DownloadedRelease
from .errors import (
    HealthCheckError,
    InstallError,
    UpdateError,
)
from .fsutil import atomic_write_json, read_json, remove_tree
from .history import HistoryStore
from .layout import CODE_DIRECTORIES, CODE_FILES, MERGE_DIRECTORIES
from .locks import UpdateLock
from .migration import run_in_staged_code
from .paths import UpdatePaths
from .verifier import extract_archive, verify_download

DependencyInstaller = Callable[[Path], None]
MigrationRunner = Callable[[Path, Path], dict[str, Any]]
HealthChecker = Callable[[Path], None]
ProgressCallback = Callable[[str, str, int, int, int], None]


@dataclass
class InstallOptions:
    auto_backup: bool = True
    auto_rollback: bool = True
    install_dependencies: bool = True
    restart_after: bool = True
    actor: str = "cli"
    database_path: Path | None = None
    config_path: Path | None = None


@dataclass
class InstallResult:
    version: str
    previous_version: str
    package_sha256: str
    backup: BackupInfo | None
    duration_ms: int
    restart_required: bool = True
    warnings: list[str] = field(default_factory=list)

    def public_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "previous_version": self.previous_version,
            "package_sha256": self.package_sha256,
            "backup": self.backup.public_dict() if self.backup else None,
            "duration_ms": self.duration_ms,
            "restart_required": self.restart_required,
            "warnings": self.warnings,
        }


def _run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None, timeout: int = 900) -> None:
    environment = dict(os.environ)
    environment.update(env or {})
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd),
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InstallError(f"Update command failed to run: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-2000:]
        raise InstallError(f"Update command failed (exit {result.returncode}): {detail}")


def _default_dependencies(staged_root: Path) -> None:
    requirements = staged_root / "requirements.txt"
    if not requirements.is_file():
        return
    _run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-input",
            "--disable-pip-version-check",
            "--upgrade",
            "--only-binary=:all:",
            "-r",
            str(requirements),
        ],
        cwd=staged_root,
        env={"PIP_NO_INPUT": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"},
        timeout=900,
    )


def _default_health(staged_root: Path) -> None:
    version_file = staged_root / "VERSION"
    if not version_file.is_file():
        raise HealthCheckError("The staged release has no VERSION file.")
    env = {"PYTHONPATH": str(staged_root)}
    _run([sys.executable, "-m", "compileall", "-q", "instatrace", "updater"], cwd=staged_root, env=env, timeout=120)
    _run(
        [
            sys.executable,
            "-c",
            "import instatrace, updater; from instatrace.config import load_config; "
            "print(instatrace.__version__, updater.__version__)",
        ],
        cwd=staged_root,
        env=env,
        timeout=120,
    )


class Installer:
    """Apply a verified release with a journal, backup and automatic rollback."""

    def __init__(
        self,
        paths: UpdatePaths,
        *,
        backup_manager: BackupManager | None = None,
        history: HistoryStore | None = None,
        dependency_installer: DependencyInstaller | None = None,
        migration_runner: MigrationRunner | None = None,
        health_checker: HealthChecker | None = None,
        lock: UpdateLock | None = None,
    ) -> None:
        self.paths = paths
        self.backup_manager = backup_manager or BackupManager(paths)
        self.history = history or HistoryStore(paths)
        self.dependency_installer = dependency_installer or _default_dependencies
        self.migration_runner = migration_runner or self._run_migration
        self.health_checker = health_checker or _default_health
        self.lock = lock or UpdateLock(paths.lock_file)

    def _run_migration(self, staged_root: Path, database_path: Path) -> dict[str, Any]:
        return run_in_staged_code(staged_root, database_path)

    @property
    def current_version(self) -> str:
        return read_current_version(self.paths.root)

    def _journal(self, data: dict[str, Any]) -> None:
        atomic_write_json(self.paths.journal, data, mode=0o600)

    def _read_journal(self) -> dict[str, Any] | None:
        data = read_json(self.paths.journal, default=None)
        return data if isinstance(data, dict) else None

    def _clear_journal(self) -> None:
        self.paths.journal.unlink(missing_ok=True)

    def pending_transaction(self) -> dict[str, Any] | None:
        journal = self._read_journal()
        if journal and journal.get("status") in {"prepared", "installing", "activating", "activated"}:
            return journal
        return None

    def recover_pending(self) -> dict[str, Any]:
        """Recover an interrupted update before the app serves requests."""
        journal = self.pending_transaction()
        if not journal:
            return {"recovered": False}
        backup_id = str(journal.get("backup_id") or "")
        result: dict[str, Any] = {"recovered": False, "journal": journal}
        try:
            self._recover_swaps(journal)
            if backup_id:
                backup = self.backup_manager.get(backup_id)
                self.backup_manager.restore(backup, restore_data=bool(journal.get("restore_data", True)))
            self.history.append(
                "recovered",
                from_version=journal.get("from_version", ""),
                to_version=journal.get("to_version", ""),
                backup_id=backup_id,
                status="restored",
                actor="startup",
            )
            self._clear_journal()
            result.update({"recovered": True, "status": "restored"})
        except Exception as exc:
            self.history.append(
                "recovered",
                from_version=journal.get("from_version", ""),
                to_version=journal.get("to_version", ""),
                backup_id=backup_id,
                status="failed",
                error=str(exc),
                actor="startup",
            )
            result.update({"recovered": False, "status": "manual_intervention", "error": str(exc)})
        return result

    def _recover_swaps(self, journal: dict[str, Any]) -> None:
        for item in reversed(journal.get("activation") or []):
            if not isinstance(item, dict):
                continue
            target = Path(str(item.get("target") or ""))
            old = Path(str(item.get("old") or ""))
            temporary = Path(str(item.get("temporary") or ""))
            if old.exists():
                remove_tree(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(old, target)
            remove_tree(temporary)
        for entry in journal.get("merge_files") or []:
            target = Path(str(entry.get("target") or ""))
            original_text = str(entry.get("original") or "")
            original = Path(original_text) if original_text and original_text not in {".", ".."} else None
            if original is not None and original.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original, target)
            elif original is not None:
                target.unlink(missing_ok=True)

    def _backup(
        self,
        version: str,
        options: InstallOptions,
    ) -> BackupInfo | None:
        if not (options.auto_backup or options.auto_rollback):
            return None
        return self.backup_manager.create(
            version,
            database_path=options.database_path,
            config_path=options.config_path,
            update_config_path=self.paths.update_config,
            reason="pre-update",
        )

    def _activate_directory(self, source: Path, target: Path, token: str, journal: dict[str, Any]) -> None:
        temporary = target.with_name(f".{target.name}.new-{token}")
        old = target.with_name(f".{target.name}.old-{token}")
        remove_tree(temporary)
        remove_tree(old)
        shutil.copytree(source, temporary, symlinks=False)
        journal.setdefault("activation", []).append(
            {"target": str(target), "old": str(old), "temporary": str(temporary)}
        )
        self._journal(journal)
        if target.exists():
            os.replace(target, old)
        try:
            os.replace(temporary, target)
        except Exception:
            if old.exists() and not target.exists():
                os.replace(old, target)
            remove_tree(temporary)
            raise

    def _activate_file(self, source: Path, target: Path, token: str, journal: dict[str, Any]) -> None:
        temporary = target.with_name(f".{target.name}.new-{token}")
        old = target.with_name(f".{target.name}.old-{token}")
        remove_tree(temporary)
        remove_tree(old)
        temporary.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, temporary)
        journal.setdefault("activation", []).append(
            {"target": str(target), "old": str(old), "temporary": str(temporary)}
        )
        self._journal(journal)
        if target.exists():
            os.replace(target, old)
        try:
            os.replace(temporary, target)
        except Exception:
            if old.exists() and not target.exists():
                os.replace(old, target)
            remove_tree(temporary)
            raise

    def _activate(self, staged_root: Path, journal: dict[str, Any]) -> None:
        token = uuid.uuid4().hex[:12]
        for relative in CODE_DIRECTORIES:
            source = staged_root / relative
            target = self.paths.root / relative
            if not source.is_dir():
                continue
            if relative in MERGE_DIRECTORIES:
                target.mkdir(parents=True, exist_ok=True)
                for child in source.rglob("*"):
                    if not child.is_file():
                        continue
                    destination = target / child.relative_to(source)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    original = self.paths.activation / f"merge-{token}-{len(journal.get('merge_files') or [])}"
                    original.parent.mkdir(parents=True, exist_ok=True)
                    if destination.exists():
                        shutil.copy2(destination, original)
                        original_text = str(original)
                    else:
                        original_text = ""
                    journal.setdefault("merge_files", []).append(
                        {"target": str(destination), "original": original_text}
                    )
                    self._journal(journal)
                    shutil.copy2(child, destination)
            else:
                self._activate_directory(source, target, token, journal)
        for relative in CODE_FILES:
            source = staged_root / relative
            target = self.paths.root / relative
            if source.is_file():
                self._activate_file(source, target, token, journal)
        version = (self.paths.root / "VERSION").read_text(encoding="utf-8").strip()
        journal["status"] = "activated"
        journal["activated_version"] = version
        self._journal(journal)

    def _finish_swaps(self, journal: dict[str, Any]) -> None:
        for item in journal.get("activation") or []:
            remove_tree(Path(str(item.get("old") or "")))
            remove_tree(Path(str(item.get("temporary") or "")))
        for entry in journal.get("merge_files") or []:
            original = str(entry.get("original") or "")
            if original:
                remove_tree(Path(original))

    def install(
        self,
        downloaded: DownloadedRelease,
        *,
        release: Release | None = None,
        options: InstallOptions | None = None,
        progress: ProgressCallback | None = None,
    ) -> InstallResult:
        options = options or InstallOptions()
        release = release or downloaded.release
        started = time.perf_counter()
        verified = None
        backup: BackupInfo | None = None
        staging_root: Path | None = None
        with self.lock.held(action="install"):
            previous = self.current_version
            try:
                new_version = Version.parse(str(release.version))
                current_version = Version.parse(previous)
            except Exception as exc:
                raise InstallError("The installed or available version is invalid.") from exc
            if new_version <= current_version:
                raise InstallError(
                    f"Refusing a downgrade or reinstall: installed {previous}, release {release.version}."
                )
            try:
                if progress:
                    progress("verify", "Verifying publisher signature and SHA-256", 0, 0, 5)
                verified = verify_download(downloaded, release)
                staging_root = self.paths.staging / f"v{release.version}-{uuid.uuid4().hex[:10]}"
                staged_root = extract_archive(downloaded.package_path, staging_root, expected_version=str(release.version))
                if progress:
                    progress("verify", "Release verified and extracted", 0, 0, 15)
                backup = self._backup(previous, options)
            except Exception as exc:
                self.history.append(
                    "install_failed",
                    from_version=previous,
                    to_version=str(release.version),
                    status="failed",
                    backup_id=backup.backup_id if backup else "",
                    package_sha256=verified.package_sha256 if verified else "",
                    error=str(exc),
                    actor=options.actor,
                )
                if staging_root is not None:
                    remove_tree(staging_root)
                raise
            journal: dict[str, Any] = {
                "schema": "instatrace-transaction-v1",
                "id": uuid.uuid4().hex,
                "status": "prepared",
                "from_version": previous,
                "to_version": str(release.version),
                "backup_id": backup.backup_id if backup else "",
                "package_sha256": verified.package_sha256,
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "restore_data": True,
                "staging_root": str(staging_root),
            }
            self._journal(journal)
            try:
                journal["status"] = "installing"
                self._journal(journal)
                if progress:
                    progress("dependencies", "Installing dependencies in the application environment", 0, 0, 30)
                self.dependency_installer(staged_root)
                if progress:
                    progress("migration", "Running versioned database migrations", 0, 0, 45)
                migration = self.migration_runner(staged_root, options.database_path or self.paths.root / "database" / "instatrace.db")
                journal["migration"] = migration
                self._journal(journal)
                if progress:
                    progress("health", "Running staged application health checks", 0, 0, 60)
                self.health_checker(staged_root)
                journal["status"] = "activating"
                self._journal(journal)
                if progress:
                    progress("activate", "Activating the verified release", 0, 0, 75)
                self._activate(staged_root, journal)
                if progress:
                    progress("health", "Validating the activated application", 0, 0, 90)
                try:
                    self.health_checker(self.paths.root)
                except Exception as exc:
                    raise HealthCheckError(f"Activated application health check failed: {exc}") from exc
                self._finish_swaps(journal)
                journal["status"] = "completed"
                self._journal(journal)
                duration = int((time.perf_counter() - started) * 1000)
                self.history.append(
                    "installed",
                    from_version=previous,
                    to_version=str(release.version),
                    status="success",
                    backup_id=backup.backup_id if backup else "",
                    package_sha256=verified.package_sha256 if verified else "",
                    signing_key_id=verified.key_id if verified else "",
                    duration_ms=duration,
                    actor=options.actor,
                )
                self._write_restart_marker(str(release.version))
                self._clear_journal()
                remove_tree(staging_root)
                return InstallResult(
                    version=str(release.version),
                    previous_version=previous,
                    package_sha256=verified.package_sha256,
                    backup=backup,
                    duration_ms=duration,
                    restart_required=True,
                )
            except Exception as exc:
                duration = int((time.perf_counter() - started) * 1000)
                journal["status"] = "failed"
                journal["error"] = str(exc)
                self._journal(journal)
                rolled_back = False
                rollback_error = ""
                if options.auto_rollback and backup:
                    try:
                        self._recover_swaps(journal)
                        self.backup_manager.restore(backup, restore_data=True)
                        rolled_back = True
                    except Exception as rollback_exc:  # pragma: no cover - last-resort path
                        rollback_error = str(rollback_exc)
                self.history.append(
                    "install_failed",
                    from_version=previous,
                    to_version=str(release.version),
                    status="rolled_back" if rolled_back else "failed",
                    backup_id=backup.backup_id if backup else "",
                    package_sha256=verified.package_sha256 if verified else "",
                    error=str(exc),
                    rollback_error=rollback_error,
                    rolled_back=rolled_back,
                    duration_ms=duration,
                    actor=options.actor,
                )
                if rolled_back:
                    self._clear_journal()
                if staging_root is not None:
                    remove_tree(staging_root)
                if isinstance(exc, UpdateError):
                    extra = " Previous version restored automatically." if rolled_back else ""
                    raise type(exc)(f"{exc}{extra}") from exc
                raise InstallError(f"Update failed: {exc}") from exc

    def _write_restart_marker(self, version: str) -> None:
        self.paths.restart_marker.parent.mkdir(parents=True, exist_ok=True)
        self.paths.restart_marker.write_text(
            json.dumps(
                {
                    "version": version,
                    "requested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "pid": os.getpid(),
                }
            )
            + "\n",
            encoding="utf-8",
        )
        try:
            self.paths.restart_marker.chmod(0o600)
        except OSError:
            pass

    def restart_required(self) -> bool:
        return self.paths.restart_marker.exists()

    def clear_restart_marker(self) -> None:
        self.paths.restart_marker.unlink(missing_ok=True)


__all__ = [
    "DependencyInstaller",
    "HealthChecker",
    "InstallOptions",
    "InstallResult",
    "Installer",
    "MigrationRunner",
]
