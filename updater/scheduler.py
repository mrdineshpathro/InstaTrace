"""Opt-in startup and periodic update checks for the dashboard."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from .errors import UpdateError
from .manager import UpdateManager


class UpdateScheduler:
    """A small daemon thread; no inference, scanning or installation by default."""

    def __init__(self, manager: UpdateManager, *, logger: logging.Logger | None = None) -> None:
        self.manager = manager
        self.logger = logger or manager.logger
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_run: float = 0.0
        self.last_result: dict[str, Any] | None = None

    def start(self, *, startup_delay: float = 2.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        settings = self.manager.settings
        if not settings.auto_check:
            return
        self._thread = threading.Thread(
            target=self._loop,
            args=(max(0.0, startup_delay),),
            name="instatrace-update-scheduler",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.5)

    def _loop(self, startup_delay: float) -> None:
        if startup_delay:
            if self._stop.wait(startup_delay):
                return
        settings = self.manager.settings
        if settings.check_on_startup:
            self._run_once()
        while not self._stop.wait(60.0):
            settings = self.manager.reload_settings()
            if not settings.auto_check:
                continue
            interval = max(1, int(settings.check_interval_hours)) * 3600
            last = float(settings.last_check_epoch or 0.0)
            if time.time() - last >= interval:
                self._run_once()

    def _run_once(self) -> None:
        try:
            result = self.manager.check(force=False, persist_channel=False)
            self.last_result = result
            self.last_run = time.time()
            if result.get("update_available") and self.manager.settings.auto_download:
                self.manager.download()
            settings = self.manager.settings
            if (
                settings.auto_install
                and not settings.ask_before_install
                and result.get("update_available")
            ):
                self.manager.install(actor="auto", confirm=True)
        except UpdateError as exc:
            self.logger.warning("Scheduled update check skipped: %s", exc)
        except Exception as exc:  # pragma: no cover - defensive scheduler isolation
            self.logger.error("Scheduled update check failed: %s", exc)


__all__ = ["UpdateScheduler"]
