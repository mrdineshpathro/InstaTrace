"""JSON API and live event socket for the InstaTrace dashboard."""

from __future__ import annotations

import asyncio
import io
import platform
import sys
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from updater import UpdateError, UpdateManager

from .. import (
    APP_NAME,
    DEVELOPER,
    DISCLAIMER,
    GITHUB_URL,
    INSTAGRAM_URL,
    SUPPORT_URL,
    WEB_DASHBOARD_URL,
    __version__,
)
from ..ai import AIAnalyzer, AIError
from ..ai.client import validate_base_url
from ..ai.reporting import render_ai_markdown
from ..config import DEPTHS, AppConfig, ConfigError, init_config, load_config, set_config_value
from ..database import SCHEMA_VERSION, Database
from ..dorks import build_dorks, dorks_as_text, expand_modules
from ..importer import ImportError_, import_export
from ..models import isoformat, utcnow
from ..modules import module_names, module_registry
from ..report import ReportError, ReportGenerator, regenerate
from ..search import build_provider, known_providers
from ..services import ServiceError, store_parsed_import
from ..utils import ValidationError, safe_path_component, validate_username
from .auth import is_authenticated, websocket_authenticated
from .manager import ManagerError, ScanManager
from .schemas import (
    AIAnalyzeRequest,
    AIAskRequest,
    AIDorkRequest,
    AIModelRequest,
    ScanRequest,
    SettingsUpdate,
    UpdateActionRequest,
    UpdateSettingsUpdate,
)
from .system import system_metrics
from .updates import check_for_updates

router = APIRouter(prefix="/api")

DOWNLOADABLE_SUFFIXES = {".html", ".htm", ".csv", ".json", ".txt", ".log", ".md"}
EXPORT_TYPES = {
    "html": ("text/html; charset=utf-8", "html"),
    "json": ("application/json; charset=utf-8", "json"),
    "csv": ("text/csv; charset=utf-8", "csv"),
    "txt": ("text/plain; charset=utf-8", "txt"),
    "md": ("text/markdown; charset=utf-8", "md"),
}
FEATURE_LIST = (
    "FastAPI backend with WebSocket scan progress",
    "Pause, resume and cancel background scans",
    "Public profile, post, Reel, mention and indexed-comment discovery",
    "Instagram dork generator with ready-to-open engine URLs",
    "Authorized likes/comments export import",
    "SQLite scan history with duplicate detection",
    "Searchable/filterable dashboard with source attribution",
    "Dark and light themes",
    "TXT, JSON, CSV, Markdown and HTML downloads, plus ZIP bundles",
    "Optional local AI analyst via Ollama (no cloud calls)",
    "AI result classification, false-positive and duplicate detection",
    "AI scan summaries, research notes and source-cited reports",
    "Natural-language questions against saved local results",
    "AI dork suggestions and model/GPU/context controls",
    "Settings, system monitoring, version and update checks",
)


# --------------------------------------------------------------- dependencies
def get_config(request: Request) -> AppConfig:
    return request.app.state.config


def get_manager(request: Request) -> ScanManager:
    return request.app.state.manager


def get_db(request: Request) -> Iterator[Database]:
    config: AppConfig = request.app.state.config
    db = Database(config.database())
    db.connect()
    try:
        yield db
    finally:
        db.close()


DB = Annotated[Database, Depends(get_db)]
CFG = Annotated[AppConfig, Depends(get_config)]
MGR = Annotated[ScanManager, Depends(get_manager)]


def get_update_manager(request: Request) -> UpdateManager:
    return request.app.state.update_manager


UPD = Annotated[UpdateManager, Depends(get_update_manager)]


def _safe_username(value: str) -> str:
    try:
        return validate_username(value)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _scan_row(db: Database, scan_id: int) -> Any:
    row = db.get_scan(scan_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"Scan #{scan_id} does not exist.")
    return row


def _brief(scan_id: int, summary: dict[str, Any], row: Any, manager: ScanManager) -> dict[str, Any]:
    job = manager.job_for_scan(int(scan_id), required=False)
    brief = dict(summary)
    brief.update(
        {
            "id": int(scan_id),
            "scan_id": int(scan_id),
            "username": str(row["username"]),
            "report_path": str(row["report_path"] or ""),
            "results_dir": str(row["results_dir"] or ""),
            "tool_version": str(row["tool_version"] or ""),
            "job_id": job.job_id if job else None,
            "job_state": job.state if job else None,
            "active": bool(job and job.active),
        }
    )
    return brief


def _artifact_dir(config: AppConfig, row: Any, username: str) -> Path:
    raw = str(row["results_dir"] or "").strip()
    base = Path(raw).expanduser() if raw else config.output_dir / safe_path_component(username)
    return base


def _download_headers(filename: str) -> dict[str, str]:
    safe = filename.replace('"', "").replace("\\", "").replace("/", "_")
    return {"Content-Disposition": f'attachment; filename="{safe}"', "Cache-Control": "no-store"}


# ------------------------------------------------------------------- basics
@router.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"status": "ok", "app": APP_NAME, "version": __version__, "time": isoformat(utcnow())}


@router.get("/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    token = str(getattr(request.app.state, "web_token", "") or "")
    return {
        "auth_required": bool(token),
        "authenticated": is_authenticated(request, token),
    }


@router.get("/version")
def version_info(request: Request, db: DB, config: CFG, manager: MGR) -> dict[str, Any]:
    stats = db.aggregate_stats()
    db_size = 0
    try:
        db_size = db.path.stat().st_size
    except OSError:
        pass
    return {
        "app": APP_NAME,
        "version": __version__,
        "developer": DEVELOPER,
        "github": GITHUB_URL,
        "instagram": INSTAGRAM_URL,
        "support": SUPPORT_URL,
        "disclaimer": DISCLAIMER,
        "dashboard": request.app.state.web_settings.url,
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "database": {
            "path": str(db.path),
            "schema_version": db.schema_version(),
            "expected_schema": SCHEMA_VERSION,
            "size_bytes": db_size,
            "scans": stats.get("scans", 0),
            "accounts": stats.get("users", 0),
            "urls": stats.get("urls", 0),
            "imports": stats.get("imports", 0),
        },
        "paths": {
            "root": str(config.root),
            "results": str(config.output_dir),
            "config": str(config.config_path),
        },
        "web": {
            **request.app.state.web_settings.public_dict(),
            "manager": manager.stats(),
        },
        "features": list(FEATURE_LIST),
        "modules": module_names(),
        "depth": DEPTHS,
        "ai": config.to_public_dict().get("ai", {}),
        "updates": request.app.state.update_manager.summary(),
    }


@router.get("/system")
def system_info(config: CFG, manager: MGR) -> dict[str, Any]:
    data = system_metrics(config.root)
    data["manager"] = manager.stats()
    try:
        data["database_bytes"] = config.database().stat().st_size
    except OSError:
        data["database_bytes"] = 0
    return data


@router.get("/updates/check")
async def update_check(request: Request, force: bool = False) -> dict[str, Any]:
    manager: UpdateManager = request.app.state.update_manager
    return await check_for_updates(force=force, manager=manager)


@router.get("/providers")
def providers(config: CFG) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for name in known_providers():
        try:
            provider = build_provider(name, config)
            ok, reason = provider.availability()
            items.append(
                {
                    "name": name,
                    "display_name": provider.display_name,
                    "requires_key": provider.requires_key,
                    "available": bool(ok),
                    "reason": reason,
                    "kind": "api" if provider.requires_key else "html",
                    "default": name in config.providers,
                }
            )
        except Exception as exc:  # pragma: no cover - defensive
            items.append(
                {
                    "name": name,
                    "display_name": name,
                    "requires_key": False,
                    "available": False,
                    "reason": str(exc),
                    "kind": "unknown",
                    "default": False,
                }
            )
    items.append(
        {
            "name": "manual",
            "display_name": "Manual dork URLs",
            "requires_key": False,
            "available": True,
            "reason": "No automated search requests; opens dork URLs for the user.",
            "kind": "manual",
            "default": "manual" in config.providers,
        }
    )
    return {
        "providers": items,
        "defaults": list(config.providers),
        "known": list(known_providers()) + ["manual"],
    }


@router.get("/modules")
def modules(config: CFG) -> dict[str, Any]:
    registry = module_registry()
    items = [
        {
            "name": name,
            "label": registry[name].label,
            "description": registry[name].description,
            "offline": bool(registry[name].offline),
        }
        for name in module_names()
        if name in registry
    ]
    return {"modules": items, "defaults": ["profile", "posts", "reels", "mentions", "comments"]}


@router.get("/dorks")
def dorks(
    username: str,
    modules: list[str] | None = Query(default=None),
    engines: list[str] | None = Query(default=None),
    config: AppConfig = Depends(get_config),
) -> dict[str, Any]:
    target = _safe_username(username)
    selected = modules or ["dorks"]
    try:
        expanded = expand_modules(selected)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    engine_names = engines or list(config.providers)
    dork_set = build_dorks(target, expanded, engine_names, config)
    grouped: dict[str, list[dict[str, str]]] = {}
    for dork in dork_set.dorks:
        grouped.setdefault(dork.module, []).append({"query": dork.query, "engine": dork.engine, "url": dork.url})
    return {
        "username": target,
        "count": len(dork_set),
        "queries": dork_set.queries(),
        "grouped": grouped,
        "text": dorks_as_text(dork_set),
    }


# -------------------------------------------------------------------- scans
@router.post("/scans")
async def start_scan(payload: ScanRequest, manager: MGR) -> dict[str, Any]:
    try:
        job = await manager.start(
            username=payload.username,
            modules=payload.modules,
            engines=payload.engines,
            depth=payload.depth,
            formats=payload.formats,
            validate_network=payload.validate_network,
            resume=payload.resume,
        )
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"job": job.public_dict(), "dashboard": WEB_DASHBOARD_URL}


@router.get("/scans")
def list_scans(
    db: DB,
    manager: MGR,
    limit: int = Query(default=30, ge=1, le=200),
    username: str | None = None,
) -> dict[str, Any]:
    target = _safe_username(username) if username else None
    rows = db.list_scans(limit=limit, username=target)
    scans = []
    for row in rows:
        scan_id = int(row["id"])
        try:
            summary = db.scan_summary(scan_id).to_dict()
        except Exception:  # pragma: no cover - corrupt row should not break history
            continue
        scans.append(_brief(scan_id, summary, row, manager))
    return {"scans": scans, "total": len(scans)}


@router.get("/scans/{scan_id}")
def scan_detail(scan_id: int, db: DB, config: CFG, manager: MGR) -> dict[str, Any]:
    row = _scan_row(db, scan_id)
    generator = ReportGenerator(config, db)
    try:
        data = generator.collect(scan_id)
    except ReportError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    job = manager.job_for_scan(scan_id, required=False)
    files = _file_list(db.path, row)
    payload = {
        "scan": data["scan"],
        "summary": data["summary"],
        "counts": data["counts"],
        "profile": data["profile"],
        "queries": data["queries"],
        "imports": data["imports"],
        "public_comments": data["public_comments"],
        "notes": data["scan"].get("notes", []),
        "files": files,
        "job": job.public_dict() if job else None,
    }
    return payload


def _file_list(db_path: Path, row: Any) -> list[dict[str, Any]]:
    base = Path(str(row["results_dir"] or ""))
    if not base.exists() or not base.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(base.iterdir()):
        if not path.is_file() or path.suffix.lower() not in DOWNLOADABLE_SUFFIXES:
            continue
        if path.name.startswith("."):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        items.append(
            {
                "name": path.name,
                "size": size,
                "url": f"/api/scans/{int(row['id'])}/download/{path.name}",
            }
        )
    return items


@router.get("/scans/{scan_id}/results")
def scan_results(
    scan_id: int,
    db: DB,
    config: CFG,
    q: str = "",
    category: list[str] | None = Query(default=None),
    verification: list[str] | None = Query(default=None),
    origin: list[str] | None = Query(default=None),
    module: list[str] | None = Query(default=None),
    status: list[str] | None = Query(default=None),
    sort: str = "first_seen",
    direction: str = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    _scan_row(db, scan_id)
    try:
        data = ReportGenerator(config, db).collect(scan_id)
    except ReportError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    items = list(data["urls"])
    ai_map = db.ai_finding_map(scan_id)
    for item in items:
        verdict = ai_map.get(int(item["id"]))
        if verdict:
            item["ai"] = {
                "category": verdict.get("category"),
                "original_category": verdict.get("original_category"),
                "verification": verdict.get("verification"),
                "false_positive": bool(verdict.get("false_positive")),
                "duplicate_of": verdict.get("duplicate_of"),
                "confidence": verdict.get("confidence"),
                "reason": verdict.get("reason"),
                "model": verdict.get("model"),
            }
    needle = q.strip().lower()

    def matches(row: dict[str, Any]) -> bool:
        if category and str(row.get("category")) not in category:
            return False
        if verification and str(row.get("verification")) not in verification:
            return False
        if origin and str(row.get("origin")) not in origin:
            return False
        if module and str(row.get("module")) not in module:
            return False
        if status and str(row.get("status")) not in status:
            return False
        if not needle:
            return True
        haystack = " ".join(
            str(row.get(key) or "")
            for key in ("url", "title", "snippet", "query", "engine", "owner_username", "module")
        )
        for source in row.get("sources") or []:
            haystack += " " + " ".join(str(source.get(key) or "") for key in ("source_url", "title", "snippet", "query"))
        return needle in haystack.lower()

    filtered = [row for row in items if matches(row)]
    reverse = direction.lower() != "asc"
    sort_key = sort if sort in {"first_seen", "last_seen", "confidence", "category", "verification", "status", "url"} else "first_seen"
    rank = {"confirmed": 3, "probable": 2, "unverified": 1}
    if sort_key == "verification":
        filtered.sort(key=lambda row: rank.get(str(row.get("verification")), 0), reverse=reverse)
    elif sort_key == "confidence":
        filtered.sort(key=lambda row: float(row.get("confidence") or 0.0), reverse=reverse)
    else:
        filtered.sort(key=lambda row: str(row.get(sort_key) or ""), reverse=reverse)

    total = len(filtered)
    start = (page - 1) * page_size
    page_items = filtered[start : start + page_size]
    unique = len({str(row.get("normalized_url") or row.get("url")) for row in items})
    # Duplicate *references* are merged at storage time: one URL row can carry
    # several search-source records.  Expose how many references that removed.
    source_refs = sum(max(1, len(row.get("sources") or [])) for row in items)
    return {
        "scan_id": scan_id,
        "items": page_items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
        "counts": data["counts"],
        "summary": data["summary"],
        "facets": {
            "categories": _facet(items, "category"),
            "verifications": _facet(items, "verification"),
            "origins": _facet(items, "origin"),
            "modules": _facet(items, "module"),
            "statuses": _facet(items, "status"),
        },
        "records": len(items),
        "unique_urls": unique,
        "duplicates_merged": max(0, source_refs - unique),
    }


def _facet(items: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        value = str(item.get(key) or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


@router.get("/scans/{scan_id}/queries")
def scan_queries(scan_id: int, db: DB, config: CFG) -> dict[str, Any]:
    _scan_row(db, scan_id)
    data = ReportGenerator(config, db).collect(scan_id)
    return {"scan_id": scan_id, "queries": data["queries"], "stats": db.scan_query_stats(scan_id)}


@router.get("/scans/{scan_id}/comments")
def scan_comments(scan_id: int, db: DB, config: CFG) -> dict[str, Any]:
    _scan_row(db, scan_id)
    data = ReportGenerator(config, db).collect(scan_id)
    return {
        "scan_id": scan_id,
        "public_comments": data["public_comments"],
        "imported": data["import_comments"],
        "imports": data["imports"],
    }


# ---------------------------------------------------------------- downloads
@router.get("/scans/{scan_id}/files")
def scan_files(scan_id: int, db: DB) -> dict[str, Any]:
    row = _scan_row(db, scan_id)
    return {"scan_id": scan_id, "files": _file_list(db.path, row)}


@router.get("/scans/{scan_id}/download/{artifact}")
def download_artifact(scan_id: int, artifact: str, db: DB, config: CFG) -> Response:
    row = _scan_row(db, scan_id)
    base = _artifact_dir(config, row, str(row["username"]))
    if not base.exists():
        raise HTTPException(status_code=404, detail="Result folder does not exist.")
    candidate = (base / artifact).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid artifact path.") from exc
    if not candidate.is_file() or candidate.suffix.lower() not in DOWNLOADABLE_SUFFIXES:
        raise HTTPException(status_code=404, detail="Artifact not found.")
    media = {
        ".html": "text/html; charset=utf-8",
        ".htm": "text/html; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".log": "text/plain; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
    }.get(candidate.suffix.lower(), "application/octet-stream")
    return Response(
        candidate.read_bytes(),
        media_type=media,
        headers=_download_headers(f"instatrace-{scan_id}-{candidate.name}"),
    )


@router.get("/scans/{scan_id}/bundle")
def download_bundle(scan_id: int, db: DB, config: CFG) -> StreamingResponse:
    row = _scan_row(db, scan_id)
    username = str(row["username"])
    base = _artifact_dir(config, row, username)
    if not base.exists():
        raise HTTPException(status_code=404, detail="Result folder does not exist.")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(base.iterdir()):
            if not path.is_file() or path.name.startswith("."):
                continue
            if path.suffix.lower() not in DOWNLOADABLE_SUFFIXES:
                continue
            bundle.write(path, arcname=f"instatrace-{username}-scan-{scan_id}/{path.name}")
        # Add a fresh machine-readable export even when the scan predates it.
        try:
            export = ReportGenerator(config, db).export(scan_id, "json")
            bundle.writestr(f"instatrace-{username}-scan-{scan_id}/export.json", export)
        except ReportError:
            pass
    buffer.seek(0)
    filename = f"instatrace-{safe_path_component(username)}-scan-{scan_id}.zip"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers=_download_headers(filename),
    )


@router.get("/scans/{scan_id}/export/{fmt}")
def export_scan(scan_id: int, fmt: str, db: DB, config: CFG) -> Response:
    if fmt.lower() not in EXPORT_TYPES:
        raise HTTPException(status_code=422, detail="Use one of: html, json, csv, txt.")
    row = _scan_row(db, scan_id)
    username = str(row["username"])
    try:
        text = ReportGenerator(config, db).export(scan_id, fmt.lower())
    except ReportError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    media, suffix = EXPORT_TYPES[fmt.lower()]
    filename = f"instatrace-{safe_path_component(username)}-scan-{scan_id}.{suffix}"
    return Response(text, media_type=media, headers=_download_headers(filename))


# ------------------------------------------------------------------ control
@router.post("/scans/{scan_id}/pause")
async def pause_scan(scan_id: int, manager: MGR) -> dict[str, Any]:
    try:
        job = await manager.pause(scan_id=scan_id)
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"job": job.public_dict(), "paused": True}


@router.post("/scans/{scan_id}/resume")
async def resume_scan(scan_id: int, manager: MGR) -> dict[str, Any]:
    try:
        job = await manager.resume(scan_id=scan_id)
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"job": job.public_dict(), "resumed": True}


@router.post("/scans/{scan_id}/cancel")
async def cancel_scan(scan_id: int, manager: MGR) -> dict[str, Any]:
    try:
        result = await manager.cancel(scan_id=scan_id)
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return result


@router.get("/jobs")
def list_jobs(manager: MGR, include_finished: bool = True) -> dict[str, Any]:
    jobs = [
        job.public_dict()
        for job in manager.jobs.values()
        if include_finished or job.active
    ]
    jobs.sort(key=lambda item: item.get("started_at") or "", reverse=True)
    return {"jobs": jobs, "active": manager.active_jobs()}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, manager: MGR) -> dict[str, Any]:
    try:
        job = manager.get_job(job_id)
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"job": job.public_dict(), "events": manager.recent_events(job_id, 25)}


@router.get("/jobs/{job_id}/events")
def get_job_events(job_id: str, manager: MGR, limit: int = Query(default=100, ge=1, le=400)) -> dict[str, Any]:
    try:
        return {"job": manager.get_job(job_id).public_dict(), "events": manager.recent_events(job_id, limit)}
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/pause")
async def pause_job(job_id: str, manager: MGR) -> dict[str, Any]:
    try:
        job = await manager.pause(job_id=job_id)
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"job": job.public_dict(), "paused": True}


@router.post("/jobs/{job_id}/resume")
async def resume_job(job_id: str, manager: MGR) -> dict[str, Any]:
    try:
        job = await manager.resume(job_id=job_id)
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"job": job.public_dict(), "resumed": True}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, manager: MGR) -> dict[str, Any]:
    try:
        result = await manager.cancel(job_id=job_id)
    except ManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return result


# ------------------------------------------------------------------ imports
@router.post("/imports")
async def upload_import(
    request: Request,
    manager: MGR,
    file: UploadFile = File(...),
    username: str = Form(...),
    kind: str = Form("both"),
) -> dict[str, Any]:
    target = _safe_username(username)
    if kind not in {"both", "likes", "comments"}:
        raise HTTPException(status_code=422, detail="kind must be both, likes or comments")
    filename = Path(file.filename or "export.zip").name
    suffix = Path(filename).suffix.lower()
    if suffix not in {".zip", ".json", ".html", ".htm"}:
        raise HTTPException(status_code=422, detail="Upload a .zip, .json or .html Instagram export.")
    config: AppConfig = request.app.state.config
    upload_dir = config.root / "database" / "imports"
    upload_dir.mkdir(parents=True, exist_ok=True)
    temp = upload_dir / f"{int(time.time())}-{safe_path_component(target)}{suffix}"
    size = 0
    limit = 100 * 1024 * 1024
    try:
        with temp.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail="Export is larger than 100 MB.")
                handle.write(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="The uploaded export is empty.")

        def parse_and_store() -> Any:
            with Database(config.database()) as db:
                try:
                    parsed = import_export(temp, target)
                except ImportError_ as exc:
                    raise ServiceError(str(exc)) from exc
                return store_parsed_import(
                    config,
                    db,
                    target=target,
                    export_path=Path(filename),
                    parsed=parsed,
                    kind=kind,
                    formats=("html", "csv", "json"),
                )

        stored = await run_in_threadpool(parse_and_store)
    except ServiceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
    return {"import": stored.to_dict(), "dashboard": WEB_DASHBOARD_URL}


# ----------------------------------------------------------------- settings
def _settings_payload(config: AppConfig, web: Any) -> dict[str, Any]:
    public = config.to_public_dict()
    keys = dict(public.get("api_keys") or {})
    return {
        "general": {
            "output_dir": str(config.output_dir),
            "request_timeout": config.request_timeout,
            "max_retries": config.max_retries,
            "rate_limit": config.rate_limit,
            "concurrency": config.concurrency,
            "verify_tls": config.verify_tls,
            "proxy": config.proxy or "",
            "open_reports": config.open_reports,
        },
        "search": {"providers": list(config.providers), "default_depth": config.default_depth},
        "api_keys": keys,
        "configured_keys": {name: bool(value) for name, value in (config.api_keys or {}).items()},
        "ai": public.get("ai") or {},
        "web": web.public_dict(),
        "paths": {
            "config": str(config.config_path),
            "database": str(config.database_path),
            "results": str(config.output_dir),
            "root": str(config.root),
        },
        "depths": DEPTHS,
        "warnings": list(config.warnings),
    }


@router.get("/settings")
def get_settings(request: Request, config: CFG) -> dict[str, Any]:
    return _settings_payload(config, request.app.state.web_settings)


@router.put("/settings")
def update_settings(
    payload: SettingsUpdate,
    request: Request,
    config: CFG,
    manager: MGR,
) -> dict[str, Any]:
    path = config.config_path
    init_config(path, overwrite=False)
    changed: list[str] = []
    try:
        if payload.general:
            for key, value in payload.general.model_dump(exclude_none=True).items():
                set_config_value(path, f"general.{key}", value)
                changed.append(f"general.{key}")
        if payload.search:
            data = payload.search.model_dump(exclude_none=True)
            if "providers" in data:
                providers = [str(item).lower() for item in data["providers"] if str(item).strip()]
                unknown = [item for item in providers if item not in set(known_providers()) | {"manual"}]
                if unknown:
                    raise HTTPException(status_code=422, detail=f"Unknown provider(s): {', '.join(unknown)}")
                if not providers:
                    raise HTTPException(status_code=422, detail="Choose at least one search provider.")
                data["providers"] = providers
            if "default_depth" in data and data["default_depth"] not in DEPTHS:
                raise HTTPException(status_code=422, detail=f"Unknown depth: {data['default_depth']}")
            for key, value in data.items():
                set_config_value(path, f"search.{key}", value)
                changed.append(f"search.{key}")
        if payload.api_keys:
            known_keys = {"google_api_key", "google_cx", "brave_api_key", "serpapi_key"}
            for key, value in payload.api_keys.items():
                if key not in known_keys:
                    continue
                if not value or set(value) <= {"*", "•"} or "…" in value:
                    continue
                set_config_value(path, f"api_keys.{key}", value.strip())
                changed.append(f"api_keys.{key}")
        for key in payload.clear_api_keys or []:
            if key in {"google_api_key", "google_cx", "brave_api_key", "serpapi_key"}:
                set_config_value(path, f"api_keys.{key}", "")
                changed.append(f"api_keys.{key}")
        if payload.ai:
            data = payload.ai.model_dump(exclude_none=True)
            if "base_url" in data:
                try:
                    data["base_url"] = validate_base_url(str(data["base_url"]))
                except AIError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
            if "keep_alive" in data and not str(data["keep_alive"]).strip():
                raise HTTPException(status_code=422, detail="keep_alive cannot be empty.")
            for key, value in data.items():
                set_config_value(path, f"ai.{key}", value)
                changed.append(f"ai.{key}")
        token_changed = False
        if payload.web and payload.web.token is not None and payload.web.token.strip():
            token = payload.web.token.strip()
            set_config_value(path, "web.token", token)
            request.app.state.web_token = token
            request.app.state.web_settings.token = token
            changed.append("web.token")
            token_changed = True
    except ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        refreshed = load_config(
            path,
            root=config.root,
            overrides=getattr(request.app.state, "config_overrides", {}),
        )
    except ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    request.app.state.config = refreshed
    manager.config = refreshed
    return {
        "settings": _settings_payload(refreshed, request.app.state.web_settings),
        "changed": changed,
        "restart_required": bool(token_changed),
    }


# --------------------------------------------------------------------- boot
@router.get("/bootstrap")
def bootstrap(request: Request, db: DB, config: CFG, manager: MGR) -> dict[str, Any]:
    rows = db.list_scans(limit=12)
    scans = []
    for row in rows:
        try:
            scans.append(_brief(int(row["id"]), db.scan_summary(int(row["id"])).to_dict(), row, manager))
        except Exception:  # pragma: no cover
            continue
    token = str(getattr(request.app.state, "web_token", "") or "")
    return {
        "app": {
            "name": APP_NAME,
            "version": __version__,
            "developer": DEVELOPER,
            "github": GITHUB_URL,
            "instagram": INSTAGRAM_URL,
            "support": SUPPORT_URL,
            "dashboard": request.app.state.web_settings.url,
            "disclaimer": DISCLAIMER,
        },
        "auth": {"required": bool(token), "authenticated": is_authenticated(request, token)},
        "web": request.app.state.web_settings.public_dict(),
        "providers": providers(config)["providers"],
        "modules": modules(config)["modules"],
        "defaults": {
            "providers": list(config.providers),
            "depth": config.default_depth,
            "modules": ["profile", "posts", "reels", "mentions", "comments"],
            "formats": ["html", "csv", "json"],
        },
        "ai": config.to_public_dict().get("ai", {}),
        "updates": request.app.state.update_manager.summary(),
        "scans": scans,
        "jobs": manager.active_jobs(),
        "system": system_metrics(config.root),
    }


# --------------------------------------------------------------- update API
def _update_error(exc: Exception) -> HTTPException:
    if isinstance(exc, UpdateError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail=f"Update operation failed: {exc}")


@router.get("/updates/center")
async def update_center(upd: UPD, force: bool = False) -> dict[str, Any]:
    if force:
        await run_in_threadpool(upd.check, force=True)
    return upd.status()


@router.post("/updates/check")
async def update_check_action(payload: UpdateActionRequest, upd: UPD) -> dict[str, Any]:
    try:
        result = await run_in_threadpool(
            upd.check,
            force=True,
            channel=payload.channel,
            persist_channel=bool(payload.channel),
        )
    except Exception as exc:
        raise _update_error(exc) from exc
    return result | {"center": upd.status()}


@router.get("/updates/progress")
def update_progress(upd: UPD) -> dict[str, Any]:
    return {"progress": upd.progress_dict(), "status": upd.summary()}


@router.get("/updates/history")
def update_history(upd: UPD) -> dict[str, Any]:
    return {"history": upd.history.recent(limit=50), "backups": upd.rollback_manager.list()}


@router.get("/updates/settings")
def updates_settings_get(upd: UPD) -> dict[str, Any]:
    return {"settings": upd.settings.public_dict(), "status": upd.summary()}


@router.put("/updates/settings")
def updates_settings_save(payload: UpdateSettingsUpdate, upd: UPD) -> dict[str, Any]:
    try:
        settings = upd.update_settings(payload.changes())
    except Exception as exc:
        raise _update_error(exc) from exc
    return {"settings": settings.public_dict(), "status": upd.summary()}


@router.post("/updates/download")
async def update_download(payload: UpdateActionRequest, upd: UPD) -> dict[str, Any]:
    try:
        progress = upd.start_download(actor="web")
    except Exception as exc:
        raise _update_error(exc) from exc
    return {"started": True, "progress": progress, "center": upd.status()}


@router.post("/updates/install")
async def update_install(payload: UpdateActionRequest, request: Request, upd: UPD) -> dict[str, Any]:
    if not payload.confirm:
        raise HTTPException(status_code=409, detail="Installation requires explicit confirmation.")
    manager: ScanManager = request.app.state.manager
    if manager.stats().get("active"):
        raise HTTPException(status_code=409, detail="Pause, cancel or finish all scans before installing an update.")
    try:
        progress = upd.start_install(actor="web")
    except Exception as exc:
        raise _update_error(exc) from exc
    return {"started": True, "progress": progress, "center": upd.status()}


@router.post("/updates/rollback")
async def update_rollback(payload: UpdateActionRequest, upd: UPD) -> dict[str, Any]:
    if not payload.confirm:
        raise HTTPException(status_code=409, detail="Rollback requires explicit confirmation.")
    try:
        result = await run_in_threadpool(
            upd.rollback,
            payload.backup_id,
            actor="web",
            restore_data=payload.restore_data,
        )
    except Exception as exc:
        raise _update_error(exc) from exc
    return {"result": result, "center": upd.status()}


@router.post("/updates/restart")
def update_restart(payload: UpdateActionRequest, request: Request, upd: UPD) -> dict[str, Any]:
    if not payload.confirm:
        raise HTTPException(status_code=409, detail="Restart requires explicit confirmation.")
    if not upd.installer.restart_required():
        raise HTTPException(status_code=409, detail="No installed update is waiting for a restart.")
    callback = getattr(request.app.state, "restart_callback", None)
    if callback is None:
        raise HTTPException(status_code=503, detail="Restart is available from the CLI process that launched the dashboard.")
    timer = threading.Timer(0.7, callback)
    timer.daemon = True
    timer.start()
    return {"restarting": True, "version": upd.current_version}


# ------------------------------------------------------------------- AI API
def _ai_error(exc: AIError) -> HTTPException:
    return HTTPException(status_code=getattr(exc, "status_code", 502), detail=str(exc))


def _reload_config(request: Request) -> AppConfig:
    config: AppConfig = request.app.state.config
    refreshed = load_config(
        config.config_path,
        root=config.root,
        overrides=getattr(request.app.state, "config_overrides", {}),
    )
    request.app.state.config = refreshed
    request.app.state.manager.config = refreshed
    return refreshed


def _analysis_payload(analysis: dict[str, Any] | None, db: Database, scan_id: int) -> dict[str, Any]:
    row = db.get_scan(scan_id)
    username = str(row["username"]) if row else ""
    return {
        "scan_id": scan_id,
        "username": username,
        "analysis": analysis,
        "queries": db.ai_queries_for(scan_id),
        "dorks": db.latest_ai_dork_suggestions(username) if username else [],
    }


def _refresh_ai_reports(config: AppConfig, db: Database, scan_id: int, analysis: dict[str, Any]) -> dict[str, Any]:
    """Refresh HTML/JSON/Markdown artifacts after an AI analysis.

    Report failures must not discard a successful AI result.
    """
    try:
        files = regenerate(config, db, scan_id, formats=["html"])
    except Exception as exc:  # pragma: no cover - I/O defensive path
        analysis["report_error"] = str(exc)
        return analysis
    analysis["artifacts"] = {
        name: str(path) for name, path in files.items() if name in {"report.html", "ai_report.md", "ai_findings.json"}
    }
    return analysis


@router.get("/ai/status")
def ai_status(config: CFG) -> dict[str, Any]:
    """Detect Ollama, installed models and currently loaded models."""
    return AIAnalyzer(config).status()


@router.get("/ai/models")
def ai_models(config: CFG) -> dict[str, Any]:
    return AIAnalyzer(config).status()


@router.post("/ai/model")
def ai_select_model(payload: AIModelRequest, request: Request, config: CFG) -> dict[str, Any]:
    analyzer = AIAnalyzer(config)
    try:
        model, models = analyzer.select_model(payload.model)
    except AIError as exc:
        raise _ai_error(exc) from exc
    init_config(config.config_path, overwrite=False)
    try:
        set_config_value(config.config_path, "ai.model", model)
    except ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    refreshed = _reload_config(request)
    return {
        "model": model,
        "models": [item.to_dict() for item in models],
        "settings": refreshed.to_public_dict().get("ai", {}),
    }


@router.post("/ai/unload")
def ai_unload(payload: AIModelRequest, config: CFG) -> dict[str, Any]:
    try:
        return AIAnalyzer(config).unload(payload.model)
    except AIError as exc:
        raise _ai_error(exc) from exc


@router.post("/ai/analyze")
def ai_analyze(payload: AIAnalyzeRequest, config: CFG, db: DB) -> dict[str, Any]:
    if payload.scan_id is None:
        raise HTTPException(status_code=422, detail="scan_id is required.")
    analyzer = AIAnalyzer(config, db)
    try:
        analysis = analyzer.analyze(
            payload.scan_id,
            model=payload.model,
            force=payload.force,
            tasks=payload.tasks,
        )
    except AIError as exc:
        raise _ai_error(exc) from exc
    analysis = _refresh_ai_reports(config, db, payload.scan_id, analysis)
    return _analysis_payload(analysis, db, payload.scan_id)


@router.get("/scans/{scan_id}/ai")
def scan_ai(scan_id: int, db: DB) -> dict[str, Any]:
    _scan_row(db, scan_id)
    return _analysis_payload(db.latest_ai_analysis(scan_id), db, scan_id)


@router.post("/scans/{scan_id}/ai/analyze")
def scan_ai_analyze(
    scan_id: int,
    payload: AIAnalyzeRequest,
    config: CFG,
    db: DB,
) -> dict[str, Any]:
    _scan_row(db, scan_id)
    analyzer = AIAnalyzer(config, db)
    try:
        analysis = analyzer.analyze(
            scan_id,
            model=payload.model,
            force=payload.force,
            tasks=payload.tasks,
        )
    except AIError as exc:
        raise _ai_error(exc) from exc
    analysis = _refresh_ai_reports(config, db, scan_id, analysis)
    return _analysis_payload(analysis, db, scan_id)


@router.post("/scans/{scan_id}/ai/ask")
def scan_ai_ask(
    scan_id: int,
    payload: AIAskRequest,
    config: CFG,
    db: DB,
) -> dict[str, Any]:
    _scan_row(db, scan_id)
    analyzer = AIAnalyzer(config, db)
    try:
        answer = analyzer.ask(scan_id, payload.question, model=payload.model)
    except AIError as exc:
        raise _ai_error(exc) from exc
    return _analysis_payload(db.latest_ai_analysis(scan_id), db, scan_id) | {"query": answer}


@router.post("/scans/{scan_id}/ai/dorks")
def scan_ai_dorks(
    scan_id: int,
    payload: AIDorkRequest,
    config: CFG,
    db: DB,
) -> dict[str, Any]:
    row = _scan_row(db, scan_id)
    username = payload.username or str(row["username"])
    analyzer = AIAnalyzer(config, db)
    try:
        result = analyzer.suggest_dorks(username, scan_id=scan_id, model=payload.model)
    except AIError as exc:
        raise _ai_error(exc) from exc
    result["scan_id"] = scan_id
    result["dorks"] = db.latest_ai_dork_suggestions(username)
    return result


@router.get("/scans/{scan_id}/ai/report")
def scan_ai_report(scan_id: int, db: DB) -> Response:
    row = _scan_row(db, scan_id)
    text = render_ai_markdown(db, scan_id, db.latest_ai_analysis(scan_id))
    filename = f"instatrace-{safe_path_component(str(row['username']))}-scan-{scan_id}-ai-report.md"
    return Response(
        text,
        media_type="text/markdown; charset=utf-8",
        headers=_download_headers(filename),
    )


# ----------------------------------------------------------------- websocket
@router.websocket("/ws/jobs/{job_id}")
async def job_websocket(websocket: WebSocket, job_id: str) -> None:
    token = str(getattr(websocket.scope["app"].state, "web_token", "") or "")
    if not websocket_authenticated(websocket, token):
        await websocket.close(code=4401)
        return
    manager: ScanManager = websocket.scope["app"].state.manager
    try:
        job, queue = manager.subscribe(job_id)
    except ManagerError:
        await websocket.close(code=4404)
        return
    await websocket.accept()
    try:
        await websocket.send_json(
            {
                "type": "snapshot",
                "job": job.public_dict(),
                "events": manager.recent_events(job_id, 40),
                "timestamp": isoformat(utcnow()),
            }
        )
        while True:
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=20)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping", "timestamp": isoformat(utcnow())})
                continue
            await websocket.send_json(payload)
            if payload.get("type") in {"finished", "failed", "cancelled"} and job.terminal:
                await websocket.send_json(
                    {"type": "closed", "job": job.public_dict(), "timestamp": isoformat(utcnow())}
                )
                break
    except WebSocketDisconnect:
        pass
    except Exception:  # pragma: no cover - disconnected clients are normal
        pass
    finally:
        manager.unsubscribe(job_id, queue)
        try:
            await websocket.close()
        except Exception:
            pass


__all__ = ["router"]
