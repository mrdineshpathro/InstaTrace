"""Cross-platform single-writer lock with stale-owner recovery."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .errors import UpdateLockedError


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":  # pragma: no cover - Windows branch
        try:
            import ctypes

            process = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if process:
                ctypes.windll.kernel32.CloseHandle(process)
                return True
            return False
        except Exception:
            return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class UpdateLock:
    """An O_EXCL lock file carrying PID, action and start time."""

    def __init__(self, path: Path, *, stale_seconds: float = 6 * 60 * 60) -> None:
        self.path = path
        self.stale_seconds = stale_seconds

    def read(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def is_locked(self) -> bool:
        data = self.read()
        if not data:
            return self.path.exists()
        pid = int(data.get("pid") or 0)
        if pid and not _pid_alive(pid):
            return False
        started = float(data.get("started_at") or 0)
        if started and time.time() - started > self.stale_seconds:
            return False
        return True

    def acquire(self, *, action: str = "update") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"pid": os.getpid(), "action": action, "started_at": time.time(), "host": os.uname().nodename if hasattr(os, "uname") else ""},
            sort_keys=True,
        ).encode("utf-8")
        for attempt in range(2):
            try:
                descriptor = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if attempt == 0 and not self.is_locked():
                    self.path.unlink(missing_ok=True)
                    continue
                holder = self.read()
                detail = f" (pid {holder.get('pid')}, action {holder.get('action')})" if holder else ""
                raise UpdateLockedError(
                    f"Another update operation is in progress{detail}. Wait for it to finish."
                ) from None
            else:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                return

    def release(self) -> None:
        holder = self.read()
        if holder.get("pid") not in {None, os.getpid()}:
            return
        self.path.unlink(missing_ok=True)

    @contextmanager
    def held(self, *, action: str = "update") -> Iterator[None]:
        self.acquire(action=action)
        try:
            yield
        finally:
            self.release()


__all__ = ["UpdateLock"]
