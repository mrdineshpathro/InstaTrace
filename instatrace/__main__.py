"""Allow ``python -m instatrace``."""

from __future__ import annotations

from .cli import app

if __name__ == "__main__":  # pragma: no cover - module entry point
    app()
