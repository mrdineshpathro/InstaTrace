"""Manual URL intake: paste, import a saved results page, or re-validate.

This backs the "Extract and validate URLs" workflow and the ``instatrace extract``
command. Everything stays local; the user supplies the URLs.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from bs4 import BeautifulSoup

from .config import AppConfig
from .database import Database
from .extract import (
    DiscoveredURL,
    build_url_record,
    dedupe_discovered,
    extract_instagram_urls,
    normalize_url,
)
from .models import utcnow

SUPPORTED_SOURCES = (".txt", ".htm", ".html", ".json", ".md", ".csv", ".log")


class IntakeError(RuntimeError):
    """Raised when a manual URL source cannot be read."""


def read_source(path: Path | str) -> str:
    """Read a text/HTML/JSON file containing URLs."""
    source = Path(path).expanduser()
    if not source.exists() or not source.is_file():
        raise IntakeError(f"Source file not found: {source}")
    if source.suffix.lower() not in SUPPORTED_SOURCES:
        raise IntakeError(
            f"Unsupported source type '{source.suffix}'. Use one of {', '.join(SUPPORTED_SOURCES)}."
        )
    try:
        return source.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise IntakeError(f"Cannot read {source}: {exc}") from exc


def _html_urls(html: str) -> tuple[str, list[str]]:
    """Extract Instagram URLs from anchors plus visible text in an HTML page."""
    soup = BeautifulSoup(html or "", "html.parser")
    urls: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        normalized = normalize_url(href)
        if normalized and "instagram.com" in normalized:
            urls.append(normalized)
    text_urls = extract_instagram_urls(soup.get_text(" ", strip=True))
    return " ".join(urls + text_urls), []


def parse_manual_source(
    content: str,
    target: str,
    *,
    source_label: str = "manual input",
    is_html: bool = False,
) -> list[DiscoveredURL]:
    """Turn pasted text / HTML / JSON into categorised, de-duplicated URLs."""
    haystack = content
    if is_html:
        haystack, _ = _html_urls(content)

    raw_urls: list[str] = list(extract_instagram_urls(haystack))
    if content.strip().startswith(("[", "{")):
        raw_urls.extend(_json_urls(content))

    records: list[DiscoveredURL] = []
    for url in raw_urls:
        item = build_url_record(
            url=url,
            target=target,
            origin="manual",
            source_type="manual-intake",
            source_url=source_label,
            module="manual",
            status="unknown",
        )
        if item is not None:
            records.append(item)
    return dedupe_discovered(records)


def _json_urls(content: str) -> list[str]:
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, ValueError):
        return []
    found: list[str] = []

    def walk(node: object, depth: int = 0) -> None:
        if depth > 8:
            return
        if isinstance(node, str):
            if "instagram.com/" in node:
                found.extend(extract_instagram_urls(node))
        elif isinstance(node, dict):
            for value in node.values():
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                walk(value, depth + 1)

    walk(data)
    return found


def load_manual_source(
    path: Path | str, target: str
) -> list[DiscoveredURL]:
    """Read and parse a saved search-results page or URL list."""
    source = Path(path).expanduser()
    content = read_source(source)
    return parse_manual_source(
        content,
        target,
        source_label=str(source),
        is_html=source.suffix.lower() in {".html", ".htm"},
    )


def latest_scan_id(db: Database, username: str) -> int | None:
    row = db.latest_scan(username)
    return int(row["id"]) if row else None


def store_urls(
    db: Database,
    config: AppConfig,
    username: str,
    items: Iterable[DiscoveredURL],
) -> tuple[int, int]:
    """Attach manually supplied URLs to the latest scan (creating one if needed).

    Returns ``(scan_id, newly_added)``.
    """
    scan_id = latest_scan_id(db, username)
    created_scan = False
    if scan_id is None:
        scan_id = db.start_scan(
            username,
            engine="manual",
            depth="n/a",
            modules=["manual"],
            results_dir=str(config.user_results_dir(username)),
        )
        created_scan = True

    added = 0
    for item in items:
        item.origin = item.origin or "manual"
        item.module = item.module or "manual"
        if item.discovered_at is None:  # pragma: no cover - dataclass default
            item.discovered_at = utcnow()
        _url_id, is_new = db.add_url(scan_id, username, item)
        if is_new:
            added += 1
    if created_scan:
        db.finish_scan(scan_id, "completed")
    return scan_id, added


__all__ = [
    "IntakeError",
    "latest_scan_id",
    "load_manual_source",
    "parse_manual_source",
    "read_source",
    "store_urls",
]
