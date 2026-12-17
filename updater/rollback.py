"""Manual rollback to a verified pre-update backup."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from .backup import BackupInfo, BackupManager
from .checker import read_current_version
from .errors import BackupError, UpdateError
from .history import HistoryStore
from .locks import UpdateLock
from .paths import UpdatePaths


class RollbackManager:
    def __init__(
        self,
        paths: UpdatePaths,
        *,
        backup_manager: BackupManager | None = None,
        history: HistoryStore | None = None,
        lock: UpdateLock | None = None,
        validator: Callable[[], None] | None = None,
    ) -> None:
        self.paths = paths
        self.backup_manager = backup_manager or BackupManager(paths)
        self.history = history or HistoryStore(paths)
        self.lock = lock or UpdateLock(paths.lock_file)
        self.validator = validator

    def list(self) -> list[dict[str, Any]]:
        return [item.public_dict() for item in self.backup_manager.list()]

    def _write_restart_marker(self, version: str) -> None:
        self.paths.restart_marker.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": version,
            "requested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "reason": "rollback",
        }
        self.paths.restart_marker.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        try:
            self.paths.restart_marker.chmod(0o600)
        except OSError:
            pass

    def rollback(
        self,
        backup_id: str | None = None,
        *,
        restore_data: bool = False,
        actor: str = "cli",
    ) -> dict[str, Any]:
        """Restore code from a backup.

        Manual rollback restores code only by default so newly collected scans
        are not discarded. Automatic failure recovery can restore the database
        and configuration from the transaction backup.
        """
        with self.lock.held(action="rollback"):
            current = read_current_version(self.paths.root)
            backup = self.backup_manager.get(backup_id)
            if not self.backup_manager.verify(backup):
                raise BackupError("The selected backup failed validation.")
            try:
                target_version = (backup.path / "code" / "VERSION").read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise BackupError("The selected backup has no VERSION file.") from exc
            if not target_version:
                raise BackupError("The selected backup has an empty VERSION file.")
            safety: BackupInfo | None = None
            try:
                safety = self.backup_manager.create(
                    current,
                    reason="pre-rollback",
                )
            except UpdateError:
                safety = None
            self.backup_manager.restore(backup, restore_data=restore_data)
            if self.validator:
                try:
                    self.validator()
                except Exception as exc:
                    if safety is not None:
                        try:
                            self.backup_manager.restore(safety, restore_data=restore_data)
                        except Exception:
                            pass
                    raise UpdateError(f"Rollback validation failed: {exc}") from exc
            self._write_restart_marker(target_version)
            entry = self.history.append(
                "rolled_back",
                from_version=current,
                to_version=target_version,
                status="success",
                backup_id=backup.backup_id,
                safety_backup_id=safety.backup_id if safety else "",
                restore_data=bool(restore_data),
                actor=actor,
            )
            return {
                "rolled_back": True,
                "from_version": current,
                "to_version": target_version,
                "backup": backup.public_dict(),
                "safety_backup": safety.public_dict() if safety else None,
                "restart_required": True,
                "history": entry,
            }


__all__ = ["RollbackManager"]
