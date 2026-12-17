#!/usr/bin/env python3
"""InstaTrace — Instagram URL discovery tool.

Usage:
    python3 main.py                              # interactive menu
    python3 main.py --username NAME --module all # non-interactive run
    python3 main.py --help
"""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from instatrace.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
