"""Per-username result folders, timestamped archiving and scan logging."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path

from .utils import atomic_write_text, ensure_dir, safe_path_component, scan_stamp, unique_path

#: Files InstaTrace owns inside a result folder.
KNOWN_FILES: tuple[str, ...] = (
    "profile.json",
    "profile_links.txt",
    "post_links.txt",
    "reel_links.txt",
    "liked_post_links.txt",
    "commented_post_links.txt",
    "public_mentions.txt",
    "public_comments.json",
    "external_links.txt",
    "hashtags.txt",
    "dorks.txt",
    "all_links.txt",
    "scan_results.csv",
    "scan_results.json",
    "report.html",
    "scan.log",
)

ARCHIVE_DIRNAME = "archive"


class ScanWorkspace:
    """Manage ``results/<username>/`` without ever destroying previous output."""

    def __init__(self, results_root: Path | str, username: str) -> None:
        self.results_root = ensure_dir(results_root)
        self.username = username
        self.directory = ensure_dir(self.results_root / safe_path_component(username))
        self._logger: logging.Logger | None = None
        self._handlers: list[logging.Handler] = []
        self.archive_dir: Path | None = None

    # ----------------------------------------------------------------- paths
    def path(self, name: str) -> Path:
        return self.directory / safe_path_component(name, fallback="file")

    def log_path(self) -> Path:
        return self.path("scan.log")

    def relative_files(self) -> list[Path]:
        return sorted(
            item for item in self.directory.iterdir() if item.is_file() and item.name != ".gitkeep"
        )

    # -------------------------------------------------------------- archive
    def archive_previous(self) -> Path | None:
        """Move a previous scan's files into ``archive/<UTC timestamp>/``."""
        files = self.relative_files()
        if not files:
            return None
        target = unique_path(self.directory / ARCHIVE_DIRNAME / scan_stamp())
        ensure_dir(target)
        for item in files:
            destination = target / item.name
            try:
                item.replace(destination)
            except OSError:  # pragma: no cover - cross-device safety net
                import shutil

                shutil.copy2(item, destination)
                item.unlink(missing_ok=True)
        self.archive_dir = target
        return target

    def prepare(self, archive: bool = True) -> Path | None:
        """Ensure the folder exists and (optionally) archive existing reports."""
        ensure_dir(self.directory)
        return self.archive_previous() if archive else None

    # ---------------------------------------------------------------- writes
    def write_text(self, name: str, content: str) -> Path:
        return atomic_write_text(self.path(name), content)

    def write_json(self, name: str, content: str) -> Path:
        return atomic_write_text(self.path(name), content)

    def write_lines(self, name: str, lines: Iterable[str], header: str = "") -> Path:
        body = [header] if header else []
        body.extend(str(line) for line in lines)
        text = "\n".join(body)
        if text and not text.endswith("\n"):
            text += "\n"
        return atomic_write_text(self.path(name), text)

    # --------------------------------------------------------------- logging
    def logger(self, level: int = logging.INFO) -> logging.Logger:
        """Create (or reuse) a scan.log-backed logger."""
        if self._logger is not None:
            return self._logger
        logger = logging.getLogger(f"instatrace.scan.{id(self)}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        handler = logging.FileHandler(self.log_path(), mode="a", encoding="utf-8")
        handler.setLevel(level)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
        )
        logger.addHandler(handler)
        self._handlers.append(handler)
        self._logger = logger
        return logger

    def close_logger(self) -> None:
        for handler in self._handlers:
            try:
                handler.flush()
                handler.close()
            except OSError:  # pragma: no cover
                pass
        if self._logger is not None:
            for handler in list(self._logger.handlers):
                self._logger.removeHandler(handler)
        self._handlers.clear()
        self._logger = None


__all__ = ["ARCHIVE_DIRNAME", "KNOWN_FILES", "ScanWorkspace"]
