#!/usr/bin/env python3
"""InstaTrace OSINT entry point.

Usage:
    python3 main.py                 # interactive menu
    python3 main.py scan -u example # CLI mode
    python3 main.py --help
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running from a source checkout without installing the package.
_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from instatrace.cli import app  # noqa: E402  (import after sys.path setup)

if __name__ == "__main__":
    app()
