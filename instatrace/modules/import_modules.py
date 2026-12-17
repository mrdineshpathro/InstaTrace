"""Authorized Instagram data-export import modules (likes and comments)."""

from __future__ import annotations

from pathlib import Path

from ..context import ModuleOutcome, ScanContext
from ..extract import build_url_record
from ..importer import ImportError_, import_export
from ..models import ImportResult, utcnow
from .base import BaseModule


class _ImportModule(BaseModule):
    offline = True
    file_key: str = ""

    # ------------------------------------------------------------- helpers
    def _export_path(self, ctx: ScanContext) -> Path | None:
        for key in (self.file_key, self.name):
            path = ctx.options.import_files.get(key)
            if path:
                return Path(path).expanduser()
        return None

    def _load(self, ctx: ScanContext) -> tuple[Path | None, ImportResult | None, str]:
        path = self._export_path(ctx)
        if path is None:
            return None, None, (
                "No export file supplied. Download your data from Instagram "
                "(Settings → Your activity → Download your information) and pass it with "
                "`--import-file` or use the interactive import menu."
            )
        if not path.exists():
            return path, None, f"Export not found: {path}"
        try:
            result = import_export(path, ctx.username)
        except ImportError_ as exc:
            return path, None, str(exc)
        return path, result, ""

    def _record(self, ctx: ScanContext, path: Path, result: ImportResult) -> None:
        ctx.record_import(result)
        for note in result.warnings:
            ctx.log(f"Import note: {note}")

    # --------------------------------------------------------------- common
    def _skipped(self, ctx: ScanContext, message: str) -> ModuleOutcome:
        outcome = ModuleOutcome(name=self.name, status="skipped")
        outcome.note(message)
        ctx.warn(f"{self.name}: {message}")
        return ctx.finish_outcome(outcome)


class LikedImportModule(_ImportModule):
    name = "liked"
    label = "Authorized liked-post history import"
    description = (
        "Parse the account owner's own Instagram export and store liked post/Reel URLs. "
        "Search engines cannot provide another account's likes."
    )
    file_key = "liked"

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        path, result, problem = self._load(ctx)
        if result is None:
            return self._skipped(ctx, problem)

        outcome = ModuleOutcome(name=self.name)
        records = []
        seen: set[str] = set()
        for like in result.likes:
            if like.url in seen:
                continue
            seen.add(like.url)
            item = build_url_record(
                url=like.url,
                target=ctx.username,
                origin="import:liked",
                source_type="authorized-export",
                source_url=str(path),
                title=like.title or None,
                module=self.name,
                discovered_at=like.timestamp or utcnow(),
                status="authorized",
            )
            if item is not None:
                item.notes = "Liked post imported from the account owner's Instagram export."
                records.append(item)

        outcome.discovered = await ctx.add_urls(records, self.name)
        partial = ImportResult(
            source=str(path),
            export_type=result.export_type,
            likes=list(result.likes),
            skipped=result.skipped,
            warnings=list(result.warnings),
            files_scanned=list(result.files_scanned),
        )
        self._record(ctx, path, partial)
        outcome.note(f"{len(records)} liked posts/Reels imported from {path.name}.")
        for warning in result.warnings:
            outcome.note(warning)
        ctx.announce(f"Imported {len(records)} liked posts from {path.name}")
        return ctx.finish_outcome(outcome)


class CommentImportModule(_ImportModule):
    name = "comment_import"
    label = "Authorized comment history import"
    description = (
        "Parse the account owner's own Instagram export and store commented post URLs, "
        "comment text and timestamps."
    )
    file_key = "comment_import"

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        path, result, problem = self._load(ctx)
        if result is None:
            return self._skipped(ctx, problem)

        outcome = ModuleOutcome(name=self.name)
        records = []
        for comment in result.comments:
            item = build_url_record(
                url=comment.url,
                target=ctx.username,
                origin="import:comments",
                source_type="authorized-export",
                source_url=str(path),
                title=comment.title or None,
                snippet=comment.text,
                module=self.name,
                discovered_at=comment.timestamp or utcnow(),
                status="authorized",
            )
            if item is not None:
                item.notes = "Comment imported from the account owner's Instagram export."
                records.append(item)

        outcome.discovered = await ctx.add_urls(records, self.name)
        stored = ctx.db.add_imported_comments(
            ctx.username,
            [
                (comment.url, comment.text, comment.timestamp, str(path))
                for comment in result.comments
            ],
        )
        partial = ImportResult(
            source=str(path),
            export_type=result.export_type,
            comments=list(result.comments),
            skipped=result.skipped,
            warnings=list(result.warnings),
            files_scanned=list(result.files_scanned),
        )
        self._record(ctx, path, partial)
        outcome.note(
            f"{stored} comment records imported across "
            f"{len({comment.url for comment in result.comments})} posts."
        )
        for warning in result.warnings:
            outcome.note(warning)
        ctx.announce(f"Imported {stored} comments from {path.name}")
        return ctx.finish_outcome(outcome)


__all__ = ["CommentImportModule", "LikedImportModule"]
