"""Cooperative pause/cancel control and live progress for scans.

The web dashboard needs to pause, resume and cancel a running scan without
killing the process or losing already collected evidence.  Every checkpoint in
the orchestrator and in the query pipeline calls :meth:`ScanControl.checkpoint`;
while the control is paused that await blocks, and a cancel raises
:class:`ScanCancelled` so the scanner can write partial reports and close its
client cleanly.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

StateCallback = Callable[[str], None]


class ScanCancelled(Exception):
    """Raised at the next cooperative checkpoint after a cancel request."""


@dataclass
class ScanProgress:
    """Mutable progress counters shared by the scanner and the web layer."""

    username: str = ""
    scan_id: int | None = None
    total_queries: int = 0
    queries_done: int = 0
    urls: int = 0
    modules_total: int = 0
    modules_done: int = 0
    current_module: str = ""
    current_label: str = ""
    state: str = "running"
    last_message: str = ""

    @property
    def percent(self) -> float:
        if self.total_queries:
            return min(100.0, round(self.queries_done / self.total_queries * 100, 1))
        if self.modules_total:
            return min(100.0, round(self.modules_done / self.modules_total * 100, 1))
        return 0.0

    def snapshot(self) -> dict[str, Any]:
        data = asdict(self)
        data["percent"] = self.percent
        return data


class ScanControl:
    """Pause/resume/cancel gate shared between the API and a scan task."""

    def __init__(self, on_state: StateCallback | None = None) -> None:
        self._resume = asyncio.Event()
        self._resume.set()
        self._cancelled = False
        self._state = "running"
        self._on_state = on_state
        self._listeners: list[StateCallback] = []
        if on_state is not None:
            self._listeners.append(on_state)

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> str:
        return self._state

    @property
    def paused(self) -> bool:
        return not self._resume.is_set() and not self._cancelled

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def add_listener(self, callback: StateCallback) -> None:
        self._listeners.append(callback)

    def _set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        for callback in list(self._listeners):
            try:
                callback(state)
            except Exception:  # a UI listener must never break a scan
                continue

    # --------------------------------------------------------------- commands
    def pause(self) -> bool:
        """Request a pause. Returns ``False`` when the scan is already stopping."""
        if self._cancelled or self._resume.is_set() is False:
            return not self._cancelled
        self._resume.clear()
        self._set_state("paused")
        return True

    def resume(self) -> bool:
        if self._cancelled:
            return False
        if not self._resume.is_set():
            self._resume.set()
            self._set_state("running")
        return True

    def cancel(self) -> bool:
        if self._cancelled:
            return False
        self._cancelled = True
        self._resume.set()
        self._set_state("cancelling")
        return True

    # -------------------------------------------------------------- checkpoint
    async def checkpoint(self) -> None:
        """Block while paused; raise :class:`ScanCancelled` when cancelled."""
        if self._cancelled:
            raise ScanCancelled("Scan cancelled by user")
        if not self._resume.is_set():
            await self._resume.wait()
        if self._cancelled:
            raise ScanCancelled("Scan cancelled by user")

    def check(self) -> None:
        """Synchronous variant for code that cannot await."""
        if self._cancelled:
            raise ScanCancelled("Scan cancelled by user")


@dataclass
class JobState:
    """Serialisable state of one web-managed scan job."""

    job_id: str
    username: str
    status: str = "queued"
    scan_id: int | None = None
    started_at: str = ""
    finished_at: str = ""
    message: str = "Queued"
    progress: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


__all__ = ["JobState", "ScanCancelled", "ScanControl", "ScanProgress", "StateCallback"]
