"""Async bridge between FastAPI and the synchronous secure updater."""

from __future__ import annotations

import asyncio
from typing import Any

from updater import UpdateManager
from updater.checker import compare_versions

_cache: dict[str, Any] = {"checked_at": 0.0, "payload": None}


async def check_for_updates(
    *,
    force: bool = False,
    manager: UpdateManager | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Check for a release without blocking the event loop.

    ``manager`` is supplied by the application so settings, cached channel and
    progress are shared with the Update Center.
    """
    if manager is None:  # pragma: no cover - compatibility fallback
        manager = UpdateManager()
    payload = await asyncio.wait_for(
        asyncio.to_thread(manager.check, force=force),
        timeout=max(5.0, float(timeout)),
    )
    _cache["checked_at"] = payload.get("checked_at", "")
    _cache["payload"] = payload
    return payload


def clear_cache() -> None:
    _cache["checked_at"] = 0.0
    _cache["payload"] = None


__all__ = ["check_for_updates", "clear_cache", "compare_versions"]
