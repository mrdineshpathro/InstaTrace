"""Application services shared by the CLI and the FastAPI dashboard.

Keeping the authorized-export persistence in one place means a web import and a
terminal import produce exactly the same database rows, link files and reports.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .config import AppConfig
from .database import Database
from .extract import build_url_record
from .importer import ImportError_, import_export
from .models import ImportResult, ScanSummary, utcnow
from .report import regenerate
from .workspace import ScanWorkspace

KINDS = ("both", "likes", "comments")


class ServiceError(RuntimeError):
    """Raised when a service-level operation is invalid."""


@dataclass
class StoredImport:
    """Outcome of persisting an authorized Instagram export."""

    scan_id: int
    added_urls: int
    stored_comments: int
    result: ImportResult
    summary: ScanSummary
    files: dict[str, Path] = field(default_factory=dict)
    created_scan: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "scan_id": self.scan_id,
            "added_urls": self.added_urls,
            "stored_comments": self.stored_comments,
            "created_scan": self.created_scan,
            "likes": len(self.result.likes),
            "comments": len(self.result.comments),
            "skipped": self.result.skipped,
            "warnings": list(self.result.warnings),
            "files": {name: str(path) for name, path in self.files.items()},
            "summary": self.summary.to_dict(),
        }


def store_parsed_import(
    config: AppConfig,
    db: Database,
    *,
    target: str,
    export_path: Path | str,
    parsed: ImportResult,
    kind: str = "both",
    formats: Sequence[str] = ("html",),
) -> StoredImport:
    """Persist an already parsed export and regenerate the affected report."""
    kind = (kind or "both").strip().lower()
    if kind not in KINDS:
        raise ServiceError(f"kind must be one of: {', '.join(KINDS)}")

    export_path = Path(export_path).expanduser()
    scan_row = db.latest_scan(target)
    created = False
    if scan_row is None:
        workspace = ScanWorkspace(config.output_dir, target)
        workspace.prepare(archive=False)
        scan_id = db.start_scan(
            target,
            engine="import",
            depth="n/a",
            modules=["liked", "comment_import"],
            results_dir=str(workspace.directory),
        )
        created = True
    else:
        scan_id = int(scan_row["id"])

    added = 0
    if kind in {"both", "likes"}:
        for like in parsed.likes:
            item = build_url_record(
                url=like.url,
                target=target,
                origin="import:liked",
                source_type="authorized-export",
                source_url=str(export_path),
                title=like.title or None,
                module="liked",
                discovered_at=like.timestamp or utcnow(),
                status="authorized",
            )
            if item is None:
                continue
            item.notes = "Liked post imported from the account owner's Instagram export."
            _url_id, is_new = db.add_url(scan_id, target, item)
            added += int(is_new)

    stored_comments = 0
    if kind in {"both", "comments"}:
        stored_comments = db.add_imported_comments(
            target,
            [
                (comment.url, comment.text, comment.timestamp, str(export_path))
                for comment in parsed.comments
            ],
        )
        for comment in parsed.comments:
            item = build_url_record(
                url=comment.url,
                target=target,
                origin="import:comments",
                source_type="authorized-export",
                source_url=str(export_path),
                title=comment.title or None,
                snippet=comment.text,
                module="comment_import",
                discovered_at=comment.timestamp or utcnow(),
                status="authorized",
            )
            if item is None:
                continue
            item.notes = "Comment imported from the account owner's Instagram export."
            _url_id, is_new = db.add_url(scan_id, target, item)
            added += int(is_new)

    filtered = ImportResult(
        source=str(export_path),
        export_type=parsed.export_type,
        likes=parsed.likes if kind in {"both", "likes"} else [],
        comments=parsed.comments if kind in {"both", "comments"} else [],
        skipped=parsed.skipped,
        warnings=list(parsed.warnings),
        files_scanned=list(parsed.files_scanned),
    )
    db.record_import(target, filtered)
    if created:
        db.finish_scan(scan_id, "completed")
    files = regenerate(config, db, scan_id, formats=list(formats or ("html",)))
    summary = db.scan_summary(scan_id)
    return StoredImport(
        scan_id=scan_id,
        added_urls=added,
        stored_comments=stored_comments,
        result=filtered,
        summary=summary,
        files=files,
        created_scan=created,
    )


def import_path(
    config: AppConfig,
    db: Database,
    *,
    export_path: Path | str,
    target: str,
    kind: str = "both",
    formats: Sequence[str] = ("html",),
) -> StoredImport:
    """Parse and persist an export in one call (used by the web API)."""
    try:
        parsed = import_export(export_path, target)
    except ImportError_ as exc:
        raise ServiceError(str(exc)) from exc
    return store_parsed_import(
        config,
        db,
        target=target,
        export_path=export_path,
        parsed=parsed,
        kind=kind,
        formats=formats,
    )


__all__ = ["KINDS", "ServiceError", "StoredImport", "import_path", "store_parsed_import"]
