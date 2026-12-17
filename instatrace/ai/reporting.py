"""Source-based Markdown reports for local AI findings and research notes."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any
from urllib.parse import urlparse

from ..database import Database


def _safe_link(url: str) -> str:
    """Escape Markdown and only render http(s) links."""
    text = str(url or "").replace("(", "%28").replace(")", "%29").replace(" ", "%20")
    parsed = urlparse(text)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"[{text}]({text})"
    return text.replace("[", "\\[").replace("]", "\\]")


def _clean(value: Any) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())


def render_ai_markdown(
    db: Database,
    scan_id: int,
    analysis: dict[str, Any] | None = None,
) -> str:
    """Render the latest AI analysis as a source-cited Markdown report."""
    data = analysis if analysis is not None else db.latest_ai_analysis(scan_id)
    scan = db.get_scan(scan_id)
    if scan is None:
        raise KeyError(f"Scan {scan_id} does not exist.")
    username = str(scan["username"])
    lines: list[str] = [
        f"# AI intelligence report — @{username}",
        "",
        f"- Scan: **#{scan_id}**",
        f"- Model: **{_clean((data or {}).get('model') or 'not available')}**",
        f"- Status: **{_clean((data or {}).get('status') or 'not analysed')}**",
        f"- Generated: {_clean((data or {}).get('completed_at') or (data or {}).get('created_at') or '')}",
        "",
        "> AI output is an assistive lead, not proof. Every finding below references",
        "> its original collected source URL. No private, unavailable or invented",
        "> information is represented as fact.",
        "",
    ]
    if not data:
        lines.extend(
            [
                "## Not analysed",
                "",
                "No local AI analysis exists for this scan yet. Open **AI engine** in the",
                "dashboard, choose an installed Ollama model and run an analysis.",
                "",
            ]
        )
        return "\n".join(lines)
    if data.get("error"):
        lines.extend(["## Warning", "", _clean(data["error"]), ""])
    summary = _clean(data.get("summary"))
    lines.extend(["## Summary", "", summary or "_No summary was generated._", ""])

    findings = list(data.get("findings") or [])
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for finding in findings:
        groups[str(finding.get("category") or "other")].append(finding)
    lines.extend(["## Findings by category", ""])
    if not findings:
        lines.extend(["_No classified findings._", ""])
    for category in sorted(groups):
        lines.extend([f"### {category.title()}", ""])
        for finding in groups[category]:
            source = str(finding.get("source_url") or finding.get("url") or "")
            flags: list[str] = []
            if finding.get("false_positive"):
                flags.append("possible false positive")
            if finding.get("duplicate_of"):
                flags.append(f"duplicate of {finding['duplicate_of']}")
            flags_text = f" ({'; '.join(flags)})" if flags else ""
            confidence = float(finding.get("confidence") or 0.0)
            lines.append(
                f"- {_safe_link(source)} — **{_clean(finding.get('verification') or 'unverified')}** "
                f"· {confidence * 100:.0f}%{flags_text}"
            )
            if finding.get("reason"):
                lines.append(f"  - {_clean(finding['reason'])}")
            original = str(finding.get("original_category") or "")
            ai_category = str(finding.get("category") or "")
            if original and ai_category and original != ai_category:
                lines.append(f"  - Base category: `{original}` → AI category: `{ai_category}`")
        lines.append("")

    notes = list(data.get("notes") or [])
    if notes:
        lines.extend(["## Research notes", ""])
        for note in notes:
            lines.extend([f"### {_clean(note.get('title') or 'Research note')}", "", _clean(note.get("body")), ""])
            for source in note.get("source_urls") or []:
                lines.append(f"- Source: {_safe_link(source)}")
            lines.append("")

    queries = list(data.get("queries") or [])
    if queries:
        lines.extend(["## Natural-language questions", ""])
        for query in queries[:10]:
            lines.extend([f"**Q:** {_clean(query.get('question'))}", "", f"**A:** {_clean(query.get('answer'))}", ""])
            for source in query.get("source_urls") or []:
                lines.append(f"- Source: {_safe_link(source)}")
            if query.get("error"):
                lines.append(f"- Warning: {_clean(query['error'])}")
            lines.append("")

    duplicate_groups = list(data.get("duplicate_groups") or [])
    if duplicate_groups:
        lines.extend(["## Deterministic duplicate signals", ""])
        for group in duplicate_groups[:50]:
            lines.append(
                f"- {_clean(group.get('reason'))}: {_safe_link(str(group.get('url') or ''))} "
                f"↔ {_safe_link(str(group.get('duplicate') or ''))}"
            )
        lines.append("")

    lines.extend(
        [
            "## Provenance",
            "",
            f"All findings are derived from {len(findings)} saved evidence records",
            f"and {len({f.get('source_url') for f in findings})} unique source URLs.",
            "The model received only local search metadata. It did not fetch pages,",
            "authenticate, or receive private account data.",
            "",
        ]
    )
    return "\n".join(lines)


def findings_json(data: dict[str, Any] | None) -> str:
    """Stable JSON artifact for AI findings (never includes model-supplied URLs)."""
    payload = data or {}
    return json.dumps(
        {
            "model": payload.get("model", ""),
            "status": payload.get("status", ""),
            "summary": payload.get("summary", ""),
            "findings": payload.get("findings", []),
            "notes": payload.get("notes", []),
            "sources": payload.get("sources", []),
            "disclaimer": payload.get("disclaimer", ""),
        },
        indent=2,
        ensure_ascii=False,
        default=str,
    )


__all__ = ["findings_json", "render_ai_markdown"]
