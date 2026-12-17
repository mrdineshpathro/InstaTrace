"""InstaTrace — Instagram URL discovery tool.

InstaTrace accepts a username, runs permitted public search-engine dorks and
saves only canonical Instagram profile, post and Reel URLs. It never logs in,
never bypasses access controls and never downloads media.
"""

from __future__ import annotations

import os
from pathlib import Path


def _detect_version() -> str:
    """Read the centralized VERSION file, then installed package metadata."""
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

APP_NAME = "INSTATRACE"
TAGLINE = "Instagram URL Discovery Tool"
DEVELOPER = "Dinesh Pathro"
GITHUB_URL = "https://github.com/mrdineshpathro"
INSTAGRAM_URL = "https://www.instagram.com/mr_dineshpatro"
SUPPORT_URL = "https://buymeacoffee.com/mrdineshpathro"

DISCLAIMER = (
    "Public or explicitly authorized data only. No login, no CAPTCHA bypassing, "
    "no private content, no media downloads."
)

__all__ = [
    "APP_NAME",
    "DEVELOPER",
    "DISCLAIMER",
    "GITHUB_URL",
    "INSTAGRAM_URL",
    "SUPPORT_URL",
    "TAGLINE",
    "__author__",
    "__version__",
]
