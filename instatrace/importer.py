"""Parser for the account owner's Instagram data export (JSON, HTML or ZIP).

Only the owner of an account can download this export from Instagram. InstaTrace
parses it locally, never uploads it, and never asks for Instagram credentials or
cookies. The export is the *only* trustworthy source for a complete likes and
comments history - search-engine dorks can never provide that.
"""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from .models import ImportedComment, ImportedLike, ImportResult, parse_timestamp, utcnow
from .utils import safe_path_component, validate_username

INSTAGRAM_POST_URL_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/(?:p|reel|reels|tv)/[A-Za-z0-9_-]+/?",
    re.IGNORECASE,
)
HANDLE_FROM_ZIP_RE = re.compile(r"instagram-([A-Za-z0-9._]{1,30})-\d{4}", re.IGNORECASE)
HTML_TIMESTAMP_RE = re.compile(
    r"[A-Z][a-z]{2} \d{1,2}, \d{4} \d{1,2}:\d{2}\s*(?:am|pm)?", re.IGNORECASE
)
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024  # 512 MiB safety cap
MAX_FILES = 600

LIKES_KEYS = {"likes_media_likes", "liked_posts", "likes"}
COMMENT_KEYS = {"comments_media_comments", "post_comments", "comments"}
SAVED_KEYS = {"saved_saved_media", "saved_posts", "saved"}


class ImportError_(RuntimeError):
    """Raised when an export cannot be read at all."""


def _iter_files(root: Path) -> Iterator[Path]:
    """Yield relevant export files from a directory tree."""
    count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = path.name.lower()
        if path.suffix.lower() not in {".json", ".html", ".htm"}:
            continue
        if any(token in name for token in ("like", "comment", "saved")) or path.suffix.lower() == ".json":
            count += 1
            if count > MAX_FILES:
                return
            yield path


def _safe_extract_zip(archive: Path, destination: Path) -> list[Path]:
    """Extract a ZIP export without allowing path traversal or zip bombs."""
    extracted: list[Path] = []
    destination = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        bad = bundle.testzip()
        if bad:
            raise ImportError_(f"Archive member failed CRC check: {bad}")
        total = 0
        for info in bundle.infolist():
            if info.is_dir():
                continue
            total += info.file_size
            if total > MAX_ARCHIVE_BYTES:
                raise ImportError_("Archive is larger than the 512 MiB safety limit.")
            target = (destination / info.filename).resolve()
            if not str(target).startswith(str(destination)):
                raise ImportError_(f"Refusing unsafe archive path: {info.filename}")
            name = Path(info.filename).name.lower()
            suffix = Path(info.filename).suffix.lower()
            if suffix not in {".json", ".html", ".htm"}:
                continue
            if not any(token in name for token in ("like", "comment", "saved")):
                # Other JSON files may still be useful (e.g. personal information).
                if suffix != ".json":
                    continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, open(target, "wb") as handle:
                handle.write(source.read())
            extracted.append(target)
    return extracted


def infer_username_from_filename(name: str) -> str:
    match = HANDLE_FROM_ZIP_RE.search(name)
    if match:
        return match.group(1)
    return ""


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\\u0026", "&").replace("\\/", "/")
    return " ".join(text.split())


def _parse_html_timestamp(text: str):
    if not text:
        return None
    cleaned = " ".join(text.split())
    for fmt in ("%b %d, %Y %I:%M %p", "%b %d, %Y %I:%M%p", "%b %d, %Y", "%d %b %Y"):
        try:
            from datetime import datetime, timezone

            parsed = datetime.strptime(cleaned, fmt)
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return parse_timestamp(cleaned)


def _normalise_export_url(url: str) -> str:
    match = INSTAGRAM_POST_URL_RE.search(url or "")
    if not match:
        return ""
    raw = match.group(0)
    if "/reels/" in raw:
        raw = raw.replace("/reels/", "/reel/")
    if not raw.endswith("/"):
        raw += "/"
    return raw


def _add_like(result: ImportResult, url: str, title: str, timestamp: Any, seen: set[str]) -> None:
    normalized = _normalise_export_url(url)
    if not normalized:
        result.skipped += 1
        return
    if normalized in seen:
        return
    seen.add(normalized)
    result.likes.append(
        ImportedLike(url=normalized, title=_clean_text(title), timestamp=parse_timestamp(timestamp))
    )


def _add_comment(
    result: ImportResult,
    url: str,
    text: str,
    title: str,
    timestamp: Any,
    seen: set[tuple[str, str]],
) -> None:
    normalized = _normalise_export_url(url)
    if not normalized:
        result.skipped += 1
        return
    comment_text = _clean_text(text)
    key = (normalized, comment_text)
    if key in seen:
        return
    seen.add(key)
    result.comments.append(
        ImportedComment(
            url=normalized,
            text=comment_text,
            title=_clean_text(title),
            timestamp=parse_timestamp(timestamp),
        )
    )


def _collect_blocks(node: Any, depth: int = 0) -> Iterator[tuple[str, list[Any]]]:
    """Yield ``(kind, items)`` blocks from an Instagram export JSON tree."""
    if depth > 8 or not isinstance(node, (dict, list)):
        return
    if isinstance(node, list):
        for item in node:
            yield from _collect_blocks(item, depth + 1)
        return
    for key, value in node.items():
        lower = str(key).lower()
        if not isinstance(value, (list, dict)):
            continue
        if lower in LIKES_KEYS and isinstance(value, list):
            yield "liked", value
            continue
        if lower in COMMENT_KEYS and isinstance(value, list):
            yield "comments", value
            continue
        if lower in SAVED_KEYS and isinstance(value, list):
            yield "saved", value
            continue
        yield from _collect_blocks(value, depth + 1)


def _string_entries(block: dict[str, Any]) -> list[dict[str, Any]]:
    entries = block.get("string_list_data")
    if isinstance(entries, list):
        return [entry for entry in entries if isinstance(entry, dict)]
    # Some exports store a single object instead of a list.
    candidate = block.get("string_list_data") or block.get("string_map_data")
    if isinstance(candidate, dict):
        return [candidate]
    if any(key in block for key in ("href", "link", "url")):
        return [block]
    return []


def parse_json_export(data: Any, source: str) -> ImportResult:
    """Parse parsed-JSON export data (any depth) into an :class:`ImportResult`."""
    result = ImportResult(source=source, export_type="json")
    like_seen: set[str] = set()
    comment_seen: set[tuple[str, str]] = set()
    recognised = False

    for kind, items in _collect_blocks(data):
        recognised = True
        for block in items:
            if not isinstance(block, dict):
                result.skipped += 1
                continue
            title = block.get("title") or block.get("media_owner") or ""
            entries = _string_entries(block)
            if not entries:
                result.skipped += 1
                continue
            for entry in entries:
                url = (
                    entry.get("href")
                    or entry.get("link")
                    or entry.get("url")
                    or ""
                )
                timestamp = entry.get("timestamp") or entry.get("creation_timestamp")
                value = entry.get("value") or entry.get("text") or ""
                if kind == "liked":
                    _add_like(result, str(url), str(title or value), timestamp, like_seen)
                elif kind == "comments":
                    _add_comment(result, str(url), str(value), str(title), timestamp, comment_seen)
                else:  # saved
                    _add_like(result, str(url), str(title or value), timestamp, like_seen)

    if not recognised:
        result.warnings.append(
            "No likes/comments data blocks were found. Is this an Instagram data export?"
        )
    if not result.likes and not result.comments and not result.warnings:
        result.warnings.append("Export parsed successfully but contained no liked or commented posts.")
    result.likes.sort(key=lambda item: (item.timestamp or utcnow()))
    result.comments.sort(key=lambda item: (item.timestamp or utcnow()))
    return result


def parse_html_export(html: str, source: str, kind_hint: str = "") -> ImportResult:
    """Parse an HTML export page (e.g. ``liked_posts.html``)."""
    result = ImportResult(source=source, export_type="html")
    soup = BeautifulSoup(html or "", "html.parser")
    like_seen: set[str] = set()
    comment_seen: set[tuple[str, str]] = set()
    name_lower = source.lower()
    kind = kind_hint or ("comments" if "comment" in name_lower else "liked")

    anchors = [
        anchor
        for anchor in soup.find_all("a", href=True)
        if INSTAGRAM_POST_URL_RE.search(str(anchor.get("href", "")))
    ]
    for anchor in anchors:
        href = str(anchor.get("href", ""))
        container = anchor.find_parent("div") or anchor.parent
        text = " ".join(container.get_text(" ", strip=True).split()) if container else ""
        timestamp_match = HTML_TIMESTAMP_RE.search(text)
        timestamp = _parse_html_timestamp(timestamp_match.group(0)) if timestamp_match else None
        body = text
        if timestamp_match:
            body = body.replace(timestamp_match.group(0), " ")
        body = body.replace(anchor.get_text(" ", strip=True), " ").replace(href, " ")
        body = " ".join(body.split()).strip(" -|")

        if kind == "comments":
            _add_comment(result, href, body, "", timestamp, comment_seen)
        else:
            _add_like(result, href, "", timestamp, like_seen)

    if not result.likes and not result.comments:
        result.warnings.append(f"No Instagram post links found in {Path(source).name}.")
    result.likes.sort(key=lambda item: (item.timestamp or utcnow()))
    result.comments.sort(key=lambda item: (item.timestamp or utcnow()))
    return result


def parse_export_file(path: Path, kind_hint: str = "") -> ImportResult:
    """Parse one export file by extension."""
    if not path.exists():
        raise ImportError_(f"File not found: {path}")
    if path.stat().st_size == 0:
        return ImportResult(source=str(path), export_type=path.suffix.lstrip("."), warnings=["File is empty."])
    suffix = path.suffix.lower()
    if suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError) as exc:
            raise ImportError_(f"Cannot read {path}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ImportError_(f"{path.name} is not valid JSON: {exc}") from exc
        return parse_json_export(data, str(path))
    if suffix in {".html", ".htm"}:
        try:
            html = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ImportError_(f"Cannot read {path}: {exc}") from exc
        return parse_html_export(html, str(path), kind_hint)
    raise ImportError_(f"Unsupported export file type: {path.suffix}")


def merge_results(results: Iterable[ImportResult], source: str, export_type: str) -> ImportResult:
    merged = ImportResult(source=source, export_type=export_type)
    like_seen: set[str] = set()
    comment_seen: set[tuple[str, str]] = set()
    for result in results:
        merged.files_scanned.extend(result.files_scanned or [result.source])
        merged.warnings.extend(result.warnings)
        merged.skipped += result.skipped
        for like in result.likes:
            if like.url in like_seen:
                continue
            like_seen.add(like.url)
            merged.likes.append(like)
        for comment in result.comments:
            key = (comment.url, comment.text)
            if key in comment_seen:
                continue
            comment_seen.add(key)
            merged.comments.append(comment)
    merged.likes.sort(key=lambda item: (item.timestamp or utcnow()))
    merged.comments.sort(key=lambda item: (item.timestamp or utcnow()))
    return merged


def import_export(path: Path | str, username: str | None = None) -> ImportResult:
    """Import a JSON/HTML export file, a directory, or a ZIP archive.

    Args:
        path: Export file, extracted directory or ``.zip`` archive.
        username: Account the export belongs to. Inferred from the archive name
            when omitted; never guessed from content.
    """
    source_path = Path(path).expanduser()
    if not source_path.exists():
        raise ImportError_(f"Export not found: {source_path}")

    inferred = username or infer_username_from_filename(source_path.name)
    if inferred:
        inferred = validate_username(inferred)

    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    try:
        if source_path.is_dir():
            results = [parse_export_file(file) for file in _iter_files(source_path)]
            merged = merge_results(results, str(source_path), "directory")
        elif source_path.suffix.lower() == ".zip":
            temp_dir = tempfile.TemporaryDirectory(prefix="instatrace-export-")
            extracted = _safe_extract_zip(source_path, Path(temp_dir.name))
            if not extracted:
                raise ImportError_(
                    "No likes/comments/JSON files were found inside the archive. "
                    "Download the full export (JSON or HTML) from Instagram."
                )
            results = [parse_export_file(file) for file in extracted]
            merged = merge_results(results, str(source_path), "zip")
        elif source_path.suffix.lower() in {".json", ".html", ".htm"}:
            merged = parse_export_file(source_path)
        else:
            raise ImportError_(
                f"Unsupported export type '{source_path.suffix}'. "
                "Use the Instagram JSON export, HTML export, ZIP archive or extracted folder."
            )
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    merged.source = str(source_path)
    if inferred:
        merged.warnings.append(f"Import linked to account @{inferred}.")
    if not merged.likes and not merged.comments:
        merged.warnings.append(
            "Nothing was imported. Check that you selected 'Likes' and 'Comments' "
            "when requesting your Instagram download."
        )
    return merged


def imported_filenames(username: str) -> dict[str, str]:
    """Canonical on-disk filenames for imported data."""
    safe = safe_path_component(username, "account")
    return {
        "liked": "liked_post_links.txt",
        "commented": "commented_post_links.txt",
        "comments_json": "public_comments.json",
        "summary": f"import_summary_{safe}.json",
    }


__all__ = [
    "ImportError_",
    "import_export",
    "imported_filenames",
    "infer_username_from_filename",
    "merge_results",
    "parse_export_file",
    "parse_html_export",
    "parse_json_export",
]
