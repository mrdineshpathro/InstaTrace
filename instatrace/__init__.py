"""InstaTrace OSINT - public Instagram information discovery toolkit.

InstaTrace collects *publicly available* or *explicitly authorized* Instagram
information. It never authenticates, never bypasses access controls, and never
touches private content.
"""

from __future__ import annotations

import os
from pathlib import Path


def _detect_version() -> str:
    """Read the centralized VERSION file, then installed package metadata.

    ``VERSION`` at the installation root is the single source of truth. A wheel
    install falls back to the version recorded in its distribution metadata.
    """
    override = os.environ.get("INSTATRACE_VERSION_OVERRIDE", "").strip()
    if override:
        return override
    candidates = [
        Path(__file__).resolve().parent.parent / "VERSION",
        Path(__file__).resolve().parent / "VERSION",
    ]
    for candidate in candidates:
        try:
            text = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text
    try:
        from importlib.metadata import version

        return version("instatrace")
    except Exception:  # pragma: no cover - source tree always has VERSION
        return "0.0.0"


__version__ = _detect_version()
__author__ = "Dinesh Pathro"

APP_NAME = "INSTATRACE OSINT"
APP_SLUG = "instatrace"
VERSION = __version__

DEVELOPER = "Dinesh Pathro"
GITHUB_URL = "https://github.com/mrdineshpathro"
INSTAGRAM_URL = "https://www.instagram.com/mr_dineshpatro"
SUPPORT_URL = "https://buymeacoffee.com/mrdineshpathro"

DEFAULT_WEB_HOST = "127.0.0.1"
DEFAULT_WEB_PORT = 8080
WEB_DASHBOARD_URL = f"http://{DEFAULT_WEB_HOST}:{DEFAULT_WEB_PORT}"

#: One-line ethics reminder shown in the banner and reports.
DISCLAIMER = (
    "For authorized research and self-auditing only. "
    "Public and explicitly authorized data only."
)

__all__ = [
    "APP_NAME",
    "APP_SLUG",
    "DISCLAIMER",
    "DEFAULT_WEB_HOST",
    "DEFAULT_WEB_PORT",
    "DEVELOPER",
    "GITHUB_URL",
    "INSTAGRAM_URL",
    "SUPPORT_URL",
    "VERSION",
    "WEB_DASHBOARD_URL",
    "__author__",
    "__version__",
]
