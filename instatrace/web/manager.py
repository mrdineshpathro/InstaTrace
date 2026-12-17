"""Background scan manager for the web dashboard.

One asyncio task runs each scan through the existing :class:`Scanner`, while the
manager exposes pause/resume/cancel controls and a fan-out event bus consumed by
WebSocket clients.
"""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import DEPTHS, AppConfig
from ..context import ScanOptions
from ..control import ScanCancelled, ScanControl
from ..database import Database
from ..dorks import expand_modules
from ..models import isoformat, utcnow
from ..modules import module_names
from ..plugins import load_plugins
from ..scanner import Scanner, ScannerError
from ..search import known_providers
from ..utils import ValidationError, validate_username

log = logging.getLogger("instatrace.web.manager")

ALLOWED_FORMATS = {"html", "csv", "json", "all"}
RESUMABLE_STATUSES = {"running", "paused", "interrupted", "partial"}


class ManagerError(RuntimeError):
    """Client-facing manager error (maps to an HTTP 4xx response)."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ScanJob:
    """In-memory state of one scan started through the dashboard."""

    job_id: str
    username: str
    options: ScanOptions
    control: ScanControl
    state: str = "queued"
    scan_id: int | None = None
    message: str = "Queued"
    progress: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    started_at: str = field(default_factory=lambda: isoformat(utcnow()))
    finished_at: str = ""
    task: asyncio.Task[Any] | None = None
    db: Database | None = None
    created: float = field(default_factory=time.time)
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=400))
    subscribers: set[asyncio.Queue[dict[str, Any]]] = field(default_factory=set)

    @property
    def terminal(self) -> bool:
        return self.state in {"completed", "partial", "failed", "cancelled", "interrupted"}

    @property
    def active(self) -> bool:
        return self.state in {"queued", "running", "paused", "cancelling"}

    def public_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "scan_id": self.scan_id,
            "username": self.username,
            "state": self.state,
            "status": self.state,
            "message": self.message,
            "progress": self.progress,
            "result": self.result,
            "error": self.error,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "active": self.active,
            "options": {
                "modules": list(self.options.modules),
                "engines": list(self.options.engines),
                "depth": self.options.depth,
                "formats": list(self.options.formats),
                "resume": self.options.resume,
                "validate_network": self.options.validate_network,
            },
        }


class ScanManager:
    """Runs scans in the background and fans progress out to WebSockets."""

    def __init__(self, config: AppConfig, *, keep_jobs: int = 50) -> None:
        self.config = config
        self.keep_jobs = keep_jobs
        self.jobs: dict[str, ScanJob] = {}
        self._by_scan: dict[int, str] = {}
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._started = time.time()

    # ------------------------------------------------------------- lifecycle
    def bind_loop(self) -> None:
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover - called inside FastAPI
            self._loop = None

    def recover_stale(self) -> int:
        """Mark scans left ``running`` by a previous crash as interrupted."""
        try:
            with Database(self.config.database()) as db:
                return db.mark_stale_scans()
        except Exception:  # pragma: no cover - never block startup
            log.exception("Could not check stale scans")
            return 0

    async def shutdown(self) -> None:
        active = [job for job in self.jobs.values() if job.active and job.task]
        for job in active:
            job.control.cancel()
        if active:
            try:
                await asyncio.wait([job.task for job in active if job.task], timeout=8)
            except Exception:  # pragma: no cover
                pass
        for job in active:
            if job.task and not job.task.done():
                job.task.cancel()
            if job.scan_id:
                try:
                    with Database(self.config.database()) as db:
                        db.update_scan(job.scan_id, status="interrupted")
                        db.add_scan_note(job.scan_id, "Server stopped while the scan was running.")
                except Exception:  # pragma: no cover
                    pass

    # --------------------------------------------------------------- helpers
    def _cleanup(self) -> None:
        if len(self.jobs) <= self.keep_jobs:
            return
        finished = sorted(
            (job for job in self.jobs.values() if job.terminal),
            key=lambda job: job.created,
        )
        for job in finished[: max(0, len(self.jobs) - self.keep_jobs)]:
            self.jobs.pop(job.job_id, None)
            if job.scan_id:
                self._by_scan.pop(job.scan_id, None)

    def active_jobs(self) -> list[dict[str, Any]]:
        return [job.public_dict() for job in self.jobs.values() if job.active]

    def get_job(self, job_id: str) -> ScanJob:
        job = self.jobs.get(job_id)
        if job is None:
            raise ManagerError("Unknown scan job", 404)
        return job

    def job_for_scan(self, scan_id: int, *, required: bool = True) -> ScanJob | None:
        job_id = self._by_scan.get(int(scan_id))
        job = self.jobs.get(job_id or "")
        if job is None and required:
            raise ManagerError(
                "This scan is not currently managed by the dashboard. "
                "Use resume to continue it in the background.",
                409,
            )
        return job

    def find_active_for(self, username: str) -> ScanJob | None:
        lowered = username.lower()
        for job in self.jobs.values():
            if job.username.lower() == lowered and job.active:
                return job
        return None

    # --------------------------------------------------------------- start
    async def start(
        self,
        *,
        username: str,
        modules: list[str] | None = None,
        engines: list[str] | None = None,
        depth: str | None = None,
        formats: list[str] | None = None,
        validate_network: bool = False,
        import_files: dict[str, Path] | None = None,
        resume: bool = False,
        archive: bool = True,
    ) -> ScanJob:
        try:
            target = validate_username(username)
        except ValidationError as exc:
            raise ManagerError(str(exc), 422) from exc

        existing = self.find_active_for(target)
        if existing is not None and not resume:
            raise ManagerError(
                f"A scan for @{target} is already running (job {existing.job_id}). "
                "Pause or cancel it first.",
                409,
            )

        plugins = load_plugins(config=self.config)
        selected = modules or ["all"]
        try:
            expanded = expand_modules(selected, extra=plugins.names)
        except ValueError as exc:
            raise ManagerError(str(exc), 422) from exc
        if not expanded:
            raise ManagerError("Select at least one module.", 422)

        depth_name = (depth or self.config.default_depth or "standard").lower()
        if depth_name not in DEPTHS:
            raise ManagerError(f"Unknown depth '{depth_name}'. Use: {', '.join(DEPTHS)}", 422)

        engine_names = [str(name).strip().lower() for name in (engines or self.config.providers)]
        known = set(known_providers()) | {"manual"}
        unknown = [name for name in engine_names if name not in known]
        if unknown:
            raise ManagerError(f"Unknown search engine(s): {', '.join(unknown)}", 422)
        if not engine_names:
            engine_names = ["manual"]

        chosen_formats = [str(item).lower() for item in (formats or ["html", "csv", "json"])]
        invalid_formats = [item for item in chosen_formats if item not in ALLOWED_FORMATS]
        if invalid_formats:
            raise ManagerError(f"Unknown format(s): {', '.join(invalid_formats)}", 422)

        clean_imports: dict[str, Path] = {}
        for key, value in (import_files or {}).items():
            path = Path(value).expanduser()
            if not path.exists():
                raise ManagerError(f"Import file not found: {path}", 422)
            clean_imports[str(key)] = path

        options = ScanOptions(
            username=target,
            modules=expanded,
            engines=engine_names,
            depth=depth_name,
            formats=chosen_formats,
            resume=resume,
            archive=archive,
            validate_network=bool(validate_network),
            import_files=clean_imports,
        )
        job = ScanJob(
            job_id=uuid.uuid4().hex[:12],
            username=target,
            options=options,
            control=ScanControl(),
        )
        job.control.add_listener(lambda state: self._on_control_state(job, state))
        job.progress = {
            "username": target,
            "scan_id": None,
            "total_queries": 0,
            "queries_done": 0,
            "urls": 0,
            "modules_total": len(expanded),
            "modules_done": 0,
            "current_module": "",
            "current_label": "",
            "state": "queued",
            "last_message": "Queued",
            "percent": 0.0,
        }
        self.jobs[job.job_id] = job
        self.bind_loop()
        job.task = asyncio.create_task(self._run(job), name=f"instatrace-scan-{job.job_id}")
        self._publish(job, "queued", f"Scan queued for @{target}", {"job": job.public_dict()})
        self._cleanup()
        return job

    async def _run(self, job: ScanJob) -> None:
        job.state = "running"
        job.message = f"Scanning @{job.username}"
        job.progress["state"] = "running"
        self._publish(job, "state", job.message, {"state": "running", "job": job.public_dict()})
        db = Database(self.config.database())
        db.connect()
        job.db = db
        try:
            scanner = Scanner(
                self.config,
                db=db,
                emit=lambda event, message, data=None: self._on_event(job, event, message, data or {}),
                control=job.control,
            )
            result = await scanner.run(job.options)
            job.scan_id = result.scan_id
            job.result = {
                "scan_id": result.scan_id,
                "status": result.summary.status,
                "urls": result.summary.urls_total,
                "files": {name: str(path) for name, path in result.files.items()},
                "summary": result.summary.to_dict(),
                "cancelled": result.cancelled,
                "resumed": result.resumed,
            }
            job.state = result.summary.status if result.summary.status != "running" else "completed"
            job.message = (
                f"Scan #{result.scan_id} {job.state}: {result.summary.urls_total} URLs discovered"
            )
            job.finished_at = isoformat(utcnow())
            event = "cancelled" if result.cancelled else "finished"
            self._publish(
                job,
                event,
                job.message,
                {"job": job.public_dict(), "result": job.result, "status": job.state},
            )
        except ScanCancelled:
            job.state = "cancelled"
            job.message = "Scan cancelled"
            job.finished_at = isoformat(utcnow())
            self._publish(job, "cancelled", job.message, {"job": job.public_dict()})
        except ScannerError as exc:
            job.state = "failed"
            job.message = str(exc)
            job.error = str(exc)
            job.finished_at = isoformat(utcnow())
            self._publish(job, "failed", str(exc), {"job": job.public_dict(), "error": str(exc)})
        except Exception as exc:  # pragma: no cover - unexpected crash
            job.state = "failed"
            job.error = f"{type(exc).__name__}: {exc}"
            job.message = "Scan failed unexpectedly"
            job.finished_at = isoformat(utcnow())
            log.error("Scan job %s failed: %s\n%s", job.job_id, exc, traceback.format_exc())
            if job.scan_id:
                try:
                    db.update_scan(job.scan_id, status="failed")
                    db.add_scan_note(job.scan_id, f"Scan crashed: {job.error}")
                except Exception:
                    pass
            self._publish(
                job,
                "failed",
                job.error,
                {"job": job.public_dict(), "error": job.error},
            )
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass
            job.db = None
            if job.scan_id and not job.finished_at:
                job.finished_at = isoformat(utcnow())

    # ------------------------------------------------------------- controls
    async def pause(self, scan_id: int | None = None, job_id: str | None = None) -> ScanJob:
        job = self._resolve(scan_id, job_id)
        if job is None:
            raise ManagerError("No active scan to pause.", 409)
        if job.state != "running":
            raise ManagerError(f"Scan is {job.state}; it cannot be paused.", 409)
        job.control.pause()
        return job

    async def resume(
        self, scan_id: int | None = None, job_id: str | None = None
    ) -> ScanJob:
        job = self._resolve(scan_id, job_id, required=False)
        if job is not None:
            if job.state == "paused":
                job.control.resume()
                return job
            if job.state in {"running", "queued"}:
                return job
            raise ManagerError(f"Scan is {job.state}; start a new scan instead.", 409)

        if scan_id is None:
            raise ManagerError("A scan id is required to resume.", 422)
        with Database(self.config.database()) as db:
            row = db.get_scan(scan_id)
            if row is None:
                raise ManagerError(f"Scan #{scan_id} does not exist.", 404)
            status = str(row["status"] or "")
            if status not in RESUMABLE_STATUSES:
                raise ManagerError(
                    f"Scan #{scan_id} is {status}; only paused/interrupted/partial scans can resume.",
                    409,
                )
            username = str(row["username"])
            modules = [part for part in str(row["modules"] or "").split(",") if part]
            engines = [part for part in str(row["engine"] or "").split(",") if part] or ["manual"]
            depth = str(row["depth"] or "standard")
            if depth not in DEPTHS:
                depth = "standard"
        return await self.start(
            username=username,
            modules=modules or ["all"],
            engines=engines,
            depth=depth,
            formats=["html", "csv", "json"],
            resume=True,
            archive=False,
        )

    async def cancel(self, scan_id: int | None = None, job_id: str | None = None) -> dict[str, Any]:
        job = self._resolve(scan_id, job_id, required=False)
        if job is not None:
            if job.state in {"queued", "running", "paused"}:
                job.control.cancel()
                return {"cancelled": True, "job": job.public_dict(), "managed": True}
            return {"cancelled": job.state == "cancelled", "job": job.public_dict(), "managed": True}
        if scan_id is None:
            raise ManagerError("A scan id is required to cancel.", 422)
        with Database(self.config.database()) as db:
            row = db.get_scan(scan_id)
            if row is None:
                raise ManagerError(f"Scan #{scan_id} does not exist.", 404)
            status = str(row["status"] or "")
            if status not in RESUMABLE_STATUSES | {"cancelling"}:
                raise ManagerError(f"Scan #{scan_id} is already {status}.", 409)
            db.set_scan_status(scan_id, "cancelled", finish=True)
            db.add_scan_note(scan_id, "Scan cancelled from the web dashboard.")
        return {"cancelled": True, "scan_id": scan_id, "managed": False}

    def _resolve(
        self,
        scan_id: int | None,
        job_id: str | None,
        *,
        required: bool = True,
    ) -> ScanJob | None:
        if job_id:
            return self.get_job(job_id)
        if scan_id is None:
            raise ManagerError("Provide a scan id or job id.", 422)
        return self.job_for_scan(scan_id, required=required)

    # ---------------------------------------------------------------- events
    def _on_control_state(self, job: ScanJob, state: str) -> None:
        job.state = state
        labels = {
            "paused": "Scan paused",
            "running": "Scan resumed",
            "cancelling": "Cancelling scan…",
        }
        job.message = labels.get(state, state.title())
        if job.progress:
            job.progress["state"] = state
            job.progress["last_message"] = job.message
        if job.scan_id and job.db is not None and state in {"paused", "running"}:
            try:
                job.db.set_scan_status(job.scan_id, state)
                job.db.add_scan_note(
                    job.scan_id,
                    "Scan paused from the dashboard." if state == "paused" else "Scan resumed from the dashboard.",
                )
            except Exception:  # pragma: no cover - status is best effort
                log.exception("Could not persist scan state")
        self._publish(
            job,
            "state",
            job.message,
            {"state": state, "job": job.public_dict(), "progress": dict(job.progress)},
        )

    def _on_event(self, job: ScanJob, event: str, message: str, data: dict[str, Any]) -> None:
        if isinstance(data.get("scan_id"), int):
            job.scan_id = int(data["scan_id"])
            self._by_scan[job.scan_id] = job.job_id
            job.progress["scan_id"] = job.scan_id
        if isinstance(data.get("progress"), dict):
            job.progress = dict(data["progress"])
            job.progress["scan_id"] = job.scan_id
        if event == "started":
            job.state = "running"
            job.message = message
            job.progress["state"] = "running"
            job.progress["total_queries"] = int(data.get("total_queries") or 0)
            job.progress["modules_total"] = len(data.get("modules") or [])
        elif event == "stage":
            job.progress["current_module"] = str(data.get("module") or "")
            job.progress["current_label"] = str(data.get("label") or "")
        elif event == "finished":
            status = str(data.get("status") or "completed")
            job.state = status
            job.message = message
            job.finished_at = isoformat(utcnow())
            if isinstance(data.get("summary"), dict):
                job.result = {
                    "scan_id": job.scan_id,
                    "status": status,
                    "summary": data["summary"],
                    "urls": data.get("urls", 0),
                }
        elif event == "cancelled":
            job.state = "cancelling"
        if message:
            job.progress["last_message"] = message
        self._publish(job, event, message, data)

    def _publish(self, job: ScanJob, event: str, message: str, data: dict[str, Any]) -> None:
        payload = {
            "type": event,
            "event": event,
            "message": message,
            "data": data,
            "job": job.public_dict(),
            "timestamp": isoformat(utcnow()),
        }
        job.events.append(payload)
        for queue in list(job.subscribers):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:  # pragma: no cover - slow client
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    queue.put_nowait(payload)
                except asyncio.QueueFull:
                    pass

    def subscribe(self, job_id: str) -> tuple[ScanJob, asyncio.Queue[dict[str, Any]]]:
        job = self.get_job(job_id)
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)
        job.subscribers.add(queue)
        return job, queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        job = self.jobs.get(job_id)
        if job is not None:
            job.subscribers.discard(queue)

    def recent_events(self, job_id: str, limit: int = 50) -> list[dict[str, Any]]:
        job = self.get_job(job_id)
        return list(job.events)[-limit:]

    def stats(self) -> dict[str, Any]:
        return {
            "jobs": len(self.jobs),
            "active": len([job for job in self.jobs.values() if job.active]),
            "uptime_seconds": round(time.time() - self._started, 1),
            "modules": module_names(),
        }


__all__ = ["ManagerError", "ScanJob", "ScanManager"]
