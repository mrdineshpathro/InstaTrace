#!/usr/bin/env python3
"""Fail CI when the centralized version metadata drifts."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate centralized version metadata.")
    parser.add_argument("--tag", default="", help="Require this tag to be v<semver> matching VERSION.")
    args = parser.parse_args(argv)
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not re.match(r"^\d+\.\d+\.\d+(?:[-.][0-9A-Za-z.-]+)?$", version):
        print(f"Invalid VERSION: {version!r}")
        return 1
    if args.tag:
        if not re.match(r"^v\d+\.\d+\.\d+(?:[-.][0-9A-Za-z.-]+)?$", args.tag):
            print(f"Refusing non-release tag: {args.tag!r}")
            return 1
        if args.tag != f"v{version}":
            print(f"Tag {args.tag} does not match VERSION {version}")
            return 1
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if 'dynamic = ["version"]' not in pyproject:
        print("pyproject.toml must use dynamic version = attr instatrace.__version__")
        return 1
    if 'version = {attr = "instatrace.__version__"}' not in pyproject:
        print("pyproject.toml dynamic version is not wired to instatrace.__version__")
        return 1
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if f"## [{version}]" not in changelog:
        print(f"CHANGELOG.md lacks a [{version}] section")
        return 1
    release_notes = ROOT / "docs" / "releases" / f"v{version}.md"
    if not release_notes.is_file():
        print(f"Missing {release_notes.relative_to(ROOT)}")
        return 1
    from instatrace import __version__

    if __version__ != version:
        print(f"instatrace.__version__={__version__} does not match VERSION={version}")
        return 1
    if not (ROOT / "updater" / "installer.py").is_file():
        print("updater package is missing")
        return 1
    print(f"Version metadata consistent: {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
