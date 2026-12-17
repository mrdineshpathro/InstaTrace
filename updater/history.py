"""Bounded, atomic update history (separate from user scan data)."""

from __future__ import annotations

import time
from typing import Any

from .fsutil import atomic_write_json, read_json
from .paths import UpdatePaths


class HistoryStore:
    def __init__(self, paths: UpdatePaths, *, limit: int = 100) -> None:
        self.paths = paths
        self.limit = max(10, int(limit))

    def load(self) -> list[dict[str, Any]]:
        data = read_json(self.paths.history, default=[])
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def append(self, event: str, **fields: Any) -> dict[str, Any]:
        entry = {
            "event": event,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            **fields,
        }
        entries = self.load()
        entries.insert(0, entry)
        atomic_write_json(self.paths.history, entries[: self.limit], mode=0o600)
        return entry

    def recent(self, limit: int = 30) -> list[dict[str, Any]]:
        return self.load()[: max(1, min(self.limit, int(limit)))]


__all__ = ["HistoryStore"]
