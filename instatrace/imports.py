"""Read Instagram account exports (likes/comments) without extracting media.

Instagram does not expose complete liked-post or comment histories through
public pages. The only supported path is a data export the account owner has
downloaded and is authorized to use. This module reads URLs from that export
and discards everything else in memory.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .links import LinkStore, canonicalize, extract_instagram_urls, parse_instagram_url

TEXT_SUFFIXES = {".json", ".html", ".htm", ".txt", ".js"}
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
MAX_ZIP_ENTRIES = 10_000
MAX_JSON_DEPTH = 40


@dataclass
class ImportSummary:
    source: str
    kind: str
    files: int = 0
    found: int = 0
    added: int = 0
    skipped: int = 0
    invalid: int = 0
    warnings: list[str] = field(default_factory=list)

    def line(self) -> str:
        return (
            f"{self.found} link(s) found · {self.added} newly saved · "
            f"{self.skipped} already saved"
        )


def _is_safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        return False
    return not (path.parts and path.parts[0].startswith("__MACOSX"))


def _decode(data: bytes) -> str:
    return data.decode("utf-8-sig", errors="replace")


def _zip_texts(path: Path) -> Iterator[tuple[str, str]]:
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ValueError("Archive contains too many files.")
            total = 0
            for info in infos:
                if info.is_dir() or not _is_safe_member(info.filename):
                    continue
                suffix = PurePosixPath(info.filename).suffix.lower()
                if suffix not in TEXT_SUFFIXES:
                    continue
                if info.file_size > MAX_FILE_BYTES:
                    continue
                total += info.file_size
                if total > MAX_TOTAL_BYTES:
                    raise ValueError("Archive is too large to inspect safely.")
                try:
                    data = archive.read(info)
                except (RuntimeError, zipfile.BadZipFile, OSError):
                    continue
                yield info.filename, _decode(data)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Not a valid ZIP export: {path.name}") from exc


def _directory_texts(path: Path) -> Iterator[tuple[str, str]]:
    total = 0
    for item in sorted(path.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        if item.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            size = item.stat().st_size
        except OSError:
            continue
        if size > MAX_FILE_BYTES:
            continue
        total += size
        if total > MAX_TOTAL_BYTES:
            raise ValueError("Export directory is too large to inspect safely.")
        try:
            yield str(item.relative_to(path)), _decode(item.read_bytes())
        except OSError:
            continue


def _json_strings(value, depth: int = 0) -> Iterator[str]:
    if depth > MAX_JSON_DEPTH:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _json_strings(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _json_strings(item, depth + 1)


def urls_from_text(text: str, suffix: str = "") -> list[str]:
    """Extract Instagram post/Reel URLs from JSON, HTML or plain text."""
    values: list[str] = []
    if suffix.lower() == ".json" or text.lstrip().startswith(("{", "[")):
        try:
            values.extend(_json_strings(json.loads(text)))
        except (ValueError, TypeError, RecursionError):
            values.append(text)
    else:
        values.append(text)
    urls: list[str] = []
    seen: set[str] = set()
    for value in values:
        for candidate in extract_instagram_urls(value):
            parsed = parse_instagram_url(candidate)
            if parsed is None or parsed.kind not in {"post", "reel"}:
                continue
            if parsed.url not in seen:
                seen.add(parsed.url)
                urls.append(parsed.url)
    return urls


def collect_export_urls(path: Path | str) -> tuple[list[str], int, list[str]]:
    """Return ``(urls, files_scanned, warnings)`` for an export file or folder."""
    source = Path(path).expanduser()
    if not source.exists():
        raise FileNotFoundError(f"Export path does not exist: {source}")
    warnings: list[str] = []
    files = 0
    urls: list[str] = []
    seen: set[str] = set()

    if source.is_dir():
        texts = _directory_texts(source)
    elif source.suffix.lower() == ".zip":
        texts = _zip_texts(source)
    elif source.suffix.lower() in TEXT_SUFFIXES:
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise ValueError(f"Could not read export file: {exc}") from exc
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("Export file is too large to inspect safely.")
        texts = iter([(source.name, _decode(data))])
    else:
        raise ValueError(
            "Unsupported export format. Use an Instagram JSON/HTML export file, "
            "a folder of export files, or the downloaded ZIP."
        )

    for name, text in texts:
        files += 1
        for url in urls_from_text(text, PurePosixPath(name).suffix):
            if url not in seen:
                seen.add(url)
                urls.append(url)
    if files == 0:
        warnings.append("No readable JSON/HTML/TXT files were found in the export.")
    return urls, files, warnings


def import_export(path: Path | str, kind: str, store: LinkStore) -> ImportSummary:
    """Save authorized liked/commented post URLs. ``kind`` is liked|commented."""
    if kind not in {"liked", "commented"}:
        raise ValueError("Import kind must be 'liked' or 'commented'.")
    category = "liked" if kind == "liked" else "commented"
    summary = ImportSummary(source=str(path), kind=kind)
    urls, files, warnings = collect_export_urls(path)
    summary.files = files
    summary.warnings.extend(warnings)
    summary.found = len(urls)
    for url in urls:
        canonical = canonicalize(url)
        if canonical is None:
            summary.invalid += 1
            continue
        outcome = store.add(canonical, category, confirmed=True)
        if outcome == "added":
            summary.added += 1
        elif outcome == "invalid":
            summary.invalid += 1
        else:
            summary.skipped += 1
    return summary


__all__ = [
    "ImportSummary",
    "MAX_FILE_BYTES",
    "MAX_TOTAL_BYTES",
    "TEXT_SUFFIXES",
    "collect_export_urls",
    "import_export",
    "urls_from_text",
]
