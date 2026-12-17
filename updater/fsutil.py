"""Small, auditable filesystem and JSON helpers used by the updater."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .errors import UpdateError


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_bytes(path: Path, data: bytes, *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            temp_path.chmod(mode)
        except OSError:  # pragma: no cover - Windows
            pass
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def atomic_write_json(path: Path, data: Any, *, mode: int = 0o600) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def copy_tree(src: Path, dst: Path, *, ignore_names: set[str] | None = None) -> None:
    ignore = shutil.ignore_patterns(*(ignore_names or set()))
    shutil.copytree(src, dst, symlinks=False, ignore=ignore, dirs_exist_ok=False)


def remove_tree(path: Path) -> None:
    # ``Path("")`` is the current directory. Update journals use an empty
    # sentinel for "no original file", so an unguarded rmtree(".") could erase
    # the installation (or the developer's repository). Never accept an
    # ambiguous relative root here.
    text = str(path)
    if text in {"", ".", ".."}:
        return
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.exists():
        shutil.rmtree(path, ignore_errors=True)


def safe_relative(path: Path, root: Path) -> Path:
    """Resolve ``path`` and ensure it remains under ``root``."""
    resolved_root = root.resolve()
    resolved = path.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise UpdateError(f"Refusing to access a path outside {resolved_root}: {resolved}")
    return resolved


def is_within(path: Path, root: Path) -> bool:
    try:
        safe_relative(path, root)
        return True
    except UpdateError:
        return False


__all__ = [
    "atomic_write_bytes",
    "atomic_write_json",
    "copy_tree",
    "is_within",
    "read_json",
    "remove_tree",
    "safe_relative",
    "sha256_file",
]
