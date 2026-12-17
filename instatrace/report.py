"""Report generation: JSON, TXT, CSV and the offline HTML dashboard."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import (
    DEVELOPER,
    DISCLAIMER,
    GITHUB_URL,
    INSTAGRAM_URL,
    SUPPORT_URL,
    __version__,
)
from .ai.reporting import findings_json, render_ai_markdown
from .config import AppConfig
from .database import Database
from .models import isoformat, utcnow
from .utils import dedupe_preserving_order
from .workspace import ScanWorkspace

CSV_COLUMNS: tuple[str, ...] = (
    "category",
    "url",
    "verification",
    "confidence",
    "owner_username",
    "shortcode",
    "origin",
    "module",
    "source_type",
    "source_url",
    "query",
    "engine",
    "title",
    "snippet",
    "first_seen",
    "last_seen",
    "status",
    "http_status",
    "notes",
)

REPORT_FORMATS = ("html", "csv", "json")


class ReportError(RuntimeError):
    """Raised when a report cannot be generated."""


def _tool_meta() -> dict[str, str]:
    return {
        "name": "InstaTrace OSINT",
        "version": __version__,
        "developer": DEVELOPER,
        "github": GITHUB_URL,
        "instagram": INSTAGRAM_URL,
        "support": SUPPORT_URL,
        "disclaimer": DISCLAIMER,
    }


class ReportGenerator:
    """Build every artifact for a scan from the SQLite database."""

    def __init__(self, config: AppConfig, db: Database) -> None:
        self.config = config
        self.db = db
        self._env = Environment(
            loader=FileSystemLoader(str(config.template_dir)),
            autoescape=select_autoescape(["html", "htm", "j2"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    # ------------------------------------------------------------- gathering
    def collect(self, scan_id: int) -> dict[str, Any]:
        scan_row = self.db.get_scan(scan_id)
        if scan_row is None:
            raise ReportError(f"Scan {scan_id} does not exist in the database.")
        scan = dict(scan_row)
        username = str(scan["username"])
        summary = self.db.scan_summary(scan_id).to_dict()
        profile = self.db.get_profile(scan_id=scan_id) or self.db.get_profile(username=username)
        urls = self.db.urls_for_scan(scan_id, username)
        source_map = self.db.sources_for_urls([int(row["id"]) for row in urls])
        for row in urls:
            row["sources"] = source_map.get(int(row["id"]), [])
        queries = self.db.queries_for_scan(scan_id)
        imports = self.db.imports_for_user(username)
        module_counts = self.db.module_counts(scan_id, username)

        liked = [row for row in urls if row.get("origin") == "import:liked"]
        commented = [row for row in urls if row.get("origin") == "import:comments"]
        mentions = [
            row
            for row in urls
            if row.get("module") == "mentions" and not str(row.get("origin", "")).startswith("import:")
        ]
        external = [row for row in urls if row.get("category") == "external"]
        hashtags = [row for row in urls if row.get("category") == "hashtag"]
        import_comments = self.db.imported_comments_for(username)
        public_comments = self._public_comments(urls, import_comments)

        notes = str(scan.get("notes") or "")
        ai_analysis = self.db.latest_ai_analysis(scan_id)
        data: dict[str, Any] = {
            "tool": _tool_meta(),
            "generated_at": isoformat(utcnow()),
            "scan": {
                "id": scan_id,
                "username": username,
                "status": scan.get("status"),
                "engine": scan.get("engine") or "",
                "depth": scan.get("depth") or "",
                "modules": [m for m in str(scan.get("modules") or "").split(",") if m],
                "started_at": scan.get("started_at"),
                "finished_at": scan.get("finished_at"),
                "results_dir": scan.get("results_dir") or "",
                "report_path": scan.get("report_path") or "",
                "notes": [part for part in notes.split("; ") if part],
                "tool_version": scan.get("tool_version") or __version__,
            },
            "profile": profile,
            "summary": summary,
            "counts": {
                "profiles": summary.get("profiles", 0),
                "posts": summary.get("posts", 0),
                "reels": summary.get("reels", 0),
                "igtv": summary.get("igtv", 0),
                "mentions": len(mentions),
                "comments": len(public_comments),
                "liked": len(liked),
                "commented": len(dedupe_preserving_order([str(r["normalized_url"]) for r in commented])),
                "external": len(external),
                "hashtags": len(hashtags),
                "total": len({str(row.get("normalized_url") or row.get("url")) for row in urls}),
                "records": len(urls),
                "modules": module_counts,
            },
            "urls": urls,
            "queries": queries,
            "imports": imports,
            "liked": liked,
            "commented": commented,
            "mentions": mentions,
            "external": external,
            "hashtags": hashtags,
            "import_comments": import_comments,
            "public_comments": public_comments,
            "ai": ai_analysis,
            "is_demo": "synthetic" in notes.lower(),
            "disclaimer": DISCLAIMER,
        }
        return data

    @staticmethod
    def _public_comments(
        urls: Sequence[dict[str, Any]], import_comments: Sequence[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Merge authorized comment history with publicly indexed snippets."""
        records: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for row in import_comments:
            text = row.get("comment_text") or ""
            key = (str(row.get("normalized_url")), text)
            if key in seen:
                continue
            seen.add(key)
            records.append(
                {
                    "url": row.get("normalized_url"),
                    "comment_text": text,
                    "timestamp": row.get("timestamp") or row.get("imported_at"),
                    "source": row.get("source_file") or "authorized Instagram data export",
                    "origin": "import:comments",
                    "verification": "confirmed",
                    "confidence": 1.0,
                    "note": "Imported by the account owner from their own Instagram export.",
                }
            )
        for row in urls:
            if row.get("module") != "comments":
                continue
            if str(row.get("origin", "")).startswith("import:"):
                continue
            text = row.get("snippet") or ""
            key = (str(row.get("normalized_url")), text)
            if key in seen:
                continue
            seen.add(key)
            records.append(
                {
                    "url": row.get("normalized_url"),
                    "comment_text": text,
                    "timestamp": row.get("first_seen"),
                    "source": row.get("source_url") or "",
                    "origin": row.get("origin"),
                    "verification": row.get("verification"),
                    "confidence": row.get("confidence"),
                    "note": (
                        "Publicly indexed search snippet associated with this username. "
                        "The snippet is not verified comment text."
                    ),
                }
            )
        records.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)
        return records

    # ------------------------------------------------------------- rendering
    def render_html(self, data: dict[str, Any]) -> str:
        template = self._env.get_template("report.html.j2")
        return template.render(data=data)

    def render_csv(self, data: dict[str, Any]) -> str:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(CSV_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        for row in sorted(
            data["urls"], key=lambda item: (str(item.get("category")), str(item.get("normalized_url")))
        ):
            writer.writerow({column: row.get(column, "") for column in CSV_COLUMNS})
        return buffer.getvalue()

    def render_json(self, data: dict[str, Any]) -> str:
        return json.dumps(data, indent=2, ensure_ascii=False, default=str)

    # ---------------------------------------------------------------- files
    def _links(self, rows: Iterable[dict[str, Any]]) -> list[str]:
        return dedupe_preserving_order(
            [str(row["normalized_url"]) for row in rows if row.get("normalized_url")]
        )

    def write(
        self,
        scan_id: int,
        workspace: ScanWorkspace,
        formats: Sequence[str] = ("html",),
        *,
        dorks_text: str | None = None,
        profile: dict[str, Any] | None = None,
    ) -> dict[str, Path]:
        """Write every artifact for ``scan_id`` into ``workspace``."""
        data = self.collect(scan_id)
        if profile is not None and data.get("profile") is None:
            data["profile"] = profile
        selected = {str(item).lower() for item in formats} or {"html"}
        if "all" in selected:
            selected = set(REPORT_FORMATS)
        if "html" in selected:
            # Make the path visible to the JSON/HTML payloads written below.
            data["scan"]["report_path"] = str(workspace.directory / "report.html")
        written: dict[str, Path] = {}

        # Authorized-import and category link lists.
        link_sets = {
            "profile_links.txt": self._links(
                [row for row in data["urls"] if row.get("category") == "profile"]
            ),
            "post_links.txt": self._links(
                [
                    row
                    for row in data["urls"]
                    if row.get("category") == "post" and not str(row.get("origin", "")).startswith("import:")
                ]
            ),
            "reel_links.txt": self._links(
                [
                    row
                    for row in data["urls"]
                    if row.get("category") == "reel" and not str(row.get("origin", "")).startswith("import:")
                ]
            ),
            "liked_post_links.txt": self._links(data["liked"]),
            "commented_post_links.txt": self._links(data["commented"]),
            "public_mentions.txt": self._links(data["mentions"]),
            "all_links.txt": self._links(data["urls"]),
            "external_links.txt": self._links(data["external"]),
            "hashtags.txt": self._links(data["hashtags"]),
        }
        for name, links in link_sets.items():
            written[name] = workspace.write_lines(name, links)

        profile_payload = {
            key: data.get(key)
            for key in (
                "tool",
                "generated_at",
                "scan",
                "profile",
                "summary",
                "counts",
                "disclaimer",
                "is_demo",
            )
        }
        profile_payload["bio_links"] = list((data.get("profile") or {}).get("external_links") or [])
        written["profile.json"] = workspace.write_text(
            "profile.json",
            json.dumps(profile_payload, indent=2, ensure_ascii=False, default=str) + "\n",
        )
        written["public_comments.json"] = workspace.write_text(
            "public_comments.json",
            json.dumps(data["public_comments"], indent=2, ensure_ascii=False, default=str) + "\n",
        )

        csv_text = self.render_csv(data)
        written["scan_results.csv"] = workspace.write_text("scan_results.csv", csv_text)

        if dorks_text is not None:
            written["dorks.txt"] = workspace.write_text("dorks.txt", dorks_text)

        if "json" in selected:
            written["scan_results.json"] = workspace.write_text(
                "scan_results.json", self.render_json(data) + "\n"
            )
        ai_data = data.get("ai")
        if ai_data:
            written["ai_report.md"] = workspace.write_text(
                "ai_report.md", render_ai_markdown(self.db, scan_id, ai_data) + "\n"
            )
            written["ai_findings.json"] = workspace.write_text(
                "ai_findings.json", findings_json(ai_data) + "\n"
            )
            if ai_data.get("notes"):
                note_lines = [
                    f"# Research notes — @{data['scan']['username']}",
                    "",
                    f"Generated with `{ai_data.get('model', 'local model')}`. "
                    "Every note cites a saved source URL.",
                    "",
                ]
                for note in ai_data["notes"]:
                    note_lines.extend(
                        [
                            f"## {note.get('title') or 'Research note'}",
                            "",
                            str(note.get("body") or ""),
                            "",
                        ]
                    )
                    for source in note.get("source_urls") or []:
                        note_lines.append(f"- Source: {source}")
                    note_lines.append("")
                written["research_notes.md"] = workspace.write_text(
                    "research_notes.md", "\n".join(note_lines) + "\n"
                )
        if "html" in selected:
            html = self.render_html(data)
            report_path = workspace.write_text("report.html", html)
            written["report.html"] = report_path
            self.db.update_scan(scan_id, report_path=str(report_path))
            data["scan"]["report_path"] = str(report_path)
        return written

    # --------------------------------------------------------------- exports
    def export(self, scan_id: int, fmt: str) -> str:
        data = self.collect(scan_id)
        fmt = (fmt or "").lower()
        if fmt == "csv":
            return self.render_csv(data)
        if fmt == "json":
            return self.render_json(data)
        if fmt == "html":
            return self.render_html(data)
        if fmt in {"md", "markdown", "ai"}:
            return render_ai_markdown(self.db, scan_id)
        if fmt == "txt":
            lines: list[str] = []
            for name, rows in (
                ("profiles", [r for r in data["urls"] if r.get("category") == "profile"]),
                ("posts", [r for r in data["urls"] if r.get("category") == "post"]),
                ("reels", [r for r in data["urls"] if r.get("category") == "reel"]),
                ("liked", data["liked"]),
                ("commented", data["commented"]),
                ("mentions", data["mentions"]),
                ("external", data["external"]),
                ("all", data["urls"]),
            ):
                links = self._links(rows)
                if not links:
                    continue
                lines.append(f"# {name}")
                lines.extend(links)
                lines.append("")
            return "\n".join(lines)
        raise ReportError(f"Unsupported export format '{fmt}'. Use csv, json, html, txt or md.")


__all__ = [
    "CSV_COLUMNS",
    "REPORT_FORMATS",
    "ReportError",
    "ReportGenerator",
    "regenerate",
]


def regenerate(
    config: AppConfig,
    db: Database,
    scan_id: int,
    formats: Sequence[str] = ("html",),
    workspace: ScanWorkspace | None = None,
) -> dict[str, Path]:
    """Re-render report artifacts for an existing scan (never archives)."""
    scan = db.get_scan(scan_id)
    if scan is None:
        raise ReportError(f"Scan {scan_id} does not exist in the database.")
    if workspace is None:
        results_dir = Path(str(scan["results_dir"] or config.output_dir / str(scan["username"])))
        workspace = ScanWorkspace(results_dir.parent, str(scan["username"]))
    workspace.prepare(archive=False)
    dorks_path = workspace.path("dorks.txt")
    dorks_text = dorks_path.read_text(encoding="utf-8") if dorks_path.exists() else None
    generator = ReportGenerator(config, db)
    return generator.write(scan_id, workspace, formats=formats, dorks_text=dorks_text)
