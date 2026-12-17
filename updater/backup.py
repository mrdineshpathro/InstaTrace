"""Versioned installation, database and configuration backups."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import BackupError
from .fsutil import atomic_write_json, read_json, remove_tree
from .layout import CODE_DIRECTORIES, CODE_FILES, EXCLUDED_NAMES
from .paths import UpdatePaths


def _timestamp() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


@dataclass
class BackupInfo:
    backup_id: str
    version: str
    created_at: str
    path: Path
    database_path: str
    config_path: str
    restore_data: bool
    files: int
    bytes: int

    def public_dict(self) -> dict[str, Any]:
        return {
            "backup_id": self.backup_id,
            "version": self.version,
            "created_at": self.created_at,
            "path": str(self.path),
            "database": self.database_path,
            "config": self.config_path,
            "restore_data": self.restore_data,
            "files": self.files,
            "bytes": self.bytes,
        }


class BackupManager:
    """Create and restore backups without touching user result directories."""

    def __init__(self, paths: UpdatePaths, *, keep: int = 5) -> None:
        self.paths = paths
        self.keep = max(1, int(keep))

    def _ignore(self, directory: str, names: list[str]) -> set[str]:
        ignored = {name for name in names if name in EXCLUDED_NAMES or name.endswith(".pyc")}
        return ignored

    def _code_files(self) -> list[str]:
        root = self.paths.root
        found: list[str] = []
        for directory in CODE_DIRECTORIES:
            if (root / directory).exists():
                found.append(directory)
        for filename in CODE_FILES:
            if (root / filename).is_file():
                found.append(filename)
        return found

    def _copy_sqlite(self, source: Path, destination: Path) -> None:
        if not source.is_file():
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(source), timeout=30.0) as src, sqlite3.connect(str(destination)) as dst:
            src.backup(dst)
            dst.commit()
        try:
            destination.chmod(0o600)
        except OSError:  # pragma: no cover - Windows
            pass

    def create(
        self,
        version: str,
        *,
        database_path: Path | None = None,
        config_path: Path | None = None,
        update_config_path: Path | None = None,
        reason: str = "pre-update",
    ) -> BackupInfo:
        """Snapshot code plus consistent copies of the database and config."""
        self.paths.ensure()
        backup_id = f"{_timestamp()}-v{version}"
        base = self.paths.backups / backup_id
        suffix = 1
        while base.exists():
            suffix += 1
            base = self.paths.backups / f"{backup_id}-{suffix}"
        code_dir = base / "code"
        data_dir = base / "data"
        code_dir.mkdir(parents=True, exist_ok=False)
        data_dir.mkdir(parents=True, exist_ok=True)
        files = 0
        total_bytes = 0
        try:
            for relative in self._code_files():
                source = self.paths.root / relative
                destination = code_dir / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(source, destination, ignore=self._ignore, symlinks=False)
                elif source.is_file():
                    shutil.copy2(source, destination)
                for child in destination.rglob("*") if destination.is_dir() else [destination]:
                    if child.is_file():
                        files += 1
                        total_bytes += child.stat().st_size
            relative_db = ""
            if database_path and Path(database_path).exists():
                relative_db = "database/" + Path(database_path).name
                self._copy_sqlite(Path(database_path), data_dir / relative_db)
                files += 1
                total_bytes += (data_dir / relative_db).stat().st_size
                for suffix_name in ("-wal", "-shm"):
                    sidecar = Path(str(database_path) + suffix_name)
                    if sidecar.exists():
                        shutil.copy2(sidecar, data_dir / relative_db.replace(".db", ".db" + suffix_name))
            relative_config = ""
            if config_path and Path(config_path).exists():
                relative_config = "config.toml"
                shutil.copy2(Path(config_path), data_dir / relative_config)
                try:
                    (data_dir / relative_config).chmod(0o600)
                except OSError:
                    pass
                files += 1
                total_bytes += (data_dir / relative_config).stat().st_size
            if update_config_path and Path(update_config_path).exists():
                shutil.copy2(Path(update_config_path), data_dir / "update.json")
                files += 1
            metadata = {
                "schema": "instatrace-backup-v1",
                "backup_id": backup_id,
                "version": version,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "reason": reason,
                "database_path": str(database_path or ""),
                "config_path": str(config_path or ""),
                "update_config_path": str(update_config_path or ""),
                "relative_database": relative_db,
                "relative_config": relative_config,
                "code_paths": self._code_files(),
                "files": files,
                "bytes": total_bytes,
                "python": os.sys.version.split()[0],
            }
            atomic_write_json(base / "metadata.json", metadata, mode=0o600)
            try:
                base.chmod(0o700)
            except OSError:
                pass
            self.prune()
            return BackupInfo(
                backup_id=backup_id,
                version=version,
                created_at=metadata["created_at"],
                path=base,
                database_path=str(database_path or ""),
                config_path=str(config_path or ""),
                restore_data=bool(relative_db or relative_config),
                files=files,
                bytes=total_bytes,
            )
        except Exception as exc:
            remove_tree(base)
            raise BackupError(f"Could not create a safe backup: {exc}") from exc

    def prunes(self) -> None:
        self.prune()

    def prune(self) -> None:
        if not self.paths.backups.exists():
            return
        backups = sorted(
            [path for path in self.paths.backups.iterdir() if path.is_dir() and (path / "metadata.json").exists()],
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for old in backups[self.keep :]:
            remove_tree(old)

    def list(self) -> list[BackupInfo]:
        items: list[BackupInfo] = []
        if not self.paths.backups.exists():
            return items
        for directory in sorted(self.paths.backups.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True):
            if not directory.is_dir():
                continue
            metadata = read_json(directory / "metadata.json", default=None)
            if not isinstance(metadata, dict):
                continue
            items.append(
                BackupInfo(
                    backup_id=str(metadata.get("backup_id") or directory.name),
                    version=str(metadata.get("version") or ""),
                    created_at=str(metadata.get("created_at") or ""),
                    path=directory,
                    database_path=str(metadata.get("database_path") or ""),
                    config_path=str(metadata.get("config_path") or ""),
                    restore_data=bool(metadata.get("relative_database") or metadata.get("relative_config")),
                    files=int(metadata.get("files") or 0),
                    bytes=int(metadata.get("bytes") or 0),
                )
            )
        return items

    def get(self, backup_id: str | None = None) -> BackupInfo:
        items = self.list()
        if not items:
            raise BackupError("No installation backup is available.")
        if not backup_id or backup_id == "latest":
            return items[0]
        for item in items:
            if item.backup_id == backup_id:
                return item
        raise BackupError(f"Backup {backup_id} was not found.")

    def restore(self, backup: BackupInfo, *, restore_data: bool = False) -> None:
        """Restore code; database/config only when rollback requires it."""
        metadata = read_json(backup.path / "metadata.json", default=None)
        if not isinstance(metadata, dict):
            raise BackupError("The selected backup metadata is unreadable.")
        code_root = backup.path / "code"
        if not code_root.is_dir():
            raise BackupError("The selected backup has no code snapshot.")
        for relative in metadata.get("code_paths") or []:
            source = code_root / relative
            target = self.paths.root / relative
            if not source.exists():
                continue
            temporary = target.with_name(f".{target.name}.restore-new")
            old = target.with_name(f".{target.name}.restore-old")
            remove_tree(temporary)
            remove_tree(old)
            if source.is_dir():
                shutil.copytree(source, temporary, symlinks=False)
                if target.exists():
                    os.replace(target, old)
                os.replace(temporary, target)
                remove_tree(old)
            else:
                temporary.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, temporary)
                os.replace(temporary, target)
        if restore_data:
            data_root = backup.path / "data"
            relative_db = str(metadata.get("relative_database") or "")
            original_db = str(metadata.get("database_path") or "")
            if relative_db and original_db:
                source = data_root / relative_db
                if source.is_file():
                    destination = Path(original_db)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
                    for suffix_name in ("-wal", "-shm"):
                        Path(str(destination) + suffix_name).unlink(missing_ok=True)
            relative_config = str(metadata.get("relative_config") or "")
            original_config = str(metadata.get("config_path") or "")
            if relative_config and original_config:
                source = data_root / relative_config
                if source.is_file():
                    shutil.copy2(source, original_config)
            update_config = str(metadata.get("update_config_path") or "")
            source = data_root / "update.json"
            if update_config and source.is_file():
                shutil.copy2(source, update_config)

    def verify(self, backup: BackupInfo) -> bool:
        metadata = read_json(backup.path / "metadata.json", default=None)
        if not isinstance(metadata, dict):
            return False
        code_root = backup.path / "code"
        return code_root.is_dir() and (code_root / "VERSION").is_file()


__all__ = ["BackupInfo", "BackupManager"]
