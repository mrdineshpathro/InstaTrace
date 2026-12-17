"""Allow ``python -m instatrace``."""

from __future__ import annotations

from .cli import cli_entry

if __name__ == "__main__":  # pragma: no cover
    cli_entry()
