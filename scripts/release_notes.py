#!/usr/bin/env python3
"""Write the GitHub release body from CHANGELOG.md."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract a version section from CHANGELOG.md.")
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, default=Path("dist/release/release-notes.md"))
    parser.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    args = parser.parse_args(argv)
    text = args.changelog.read_text(encoding="utf-8")
    match = re.search(rf"^## \[{re.escape(args.version)}\].*?$(.*?)(?=^## \[|\Z)", text, re.M | re.S)
    if not match:
        raise SystemExit(f"No CHANGELOG section for {args.version}")
    body = match.group(0).strip() + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(body, encoding="utf-8")
    print(f"Wrote {args.output} ({len(body)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
