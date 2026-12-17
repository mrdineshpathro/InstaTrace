"""Staged-release validation.

InstaTrace v8 has no database. The updater still performs a staged validation
step before activation so a broken release is rejected while the old version is
untouched. The function names are kept for compatibility with the v7 transaction
journal and with third-party integrations.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import MigrationError

MIGRATION_TIMEOUT = 120


def schema_version(database_path: Path | str | None = None) -> int:
    """Retained compatibility shim; InstaTrace v8 has no SQLite schema."""
    return 0


def run_in_staged_code(
    staged_root: Path | str,
    database_path: Path | str | None = None,
    *,
    python: str | None = None,
    timeout: int = MIGRATION_TIMEOUT,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate the staged tree before activation. No database is read or written."""
    del python, timeout, env, database_path  # accepted for v7 API compatibility
    root = Path(staged_root).resolve()
    required = (
        root / "VERSION",
        root / "instatrace" / "__init__.py",
        root / "instatrace" / "cli.py",
        root / "updater" / "__init__.py",
    )
    missing = [str(path.relative_to(root)) for path in required if not path.is_file()]
    if missing:
        raise MigrationError("Staged release is incomplete: " + ", ".join(missing))
    return {"schema_version": 0, "expected": 0, "tables": [], "database": "not used"}


def validate_database(database_path: Path | str | None = None, expected_version: int = 0) -> dict[str, Any]:
    del database_path, expected_version
    return {"schema_version": 0, "expected": 0, "tables": []}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Validate a staged InstaTrace release.")
    parser.add_argument("--root", required=True)
    args = parser.parse_args(argv)
    try:
        payload = run_in_staged_code(args.root)
    except MigrationError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps({"ok": True, **payload}))
    return 0


if __name__ == "__main__":  # pragma: no cover - module CLI
    raise SystemExit(main())


__all__ = ["MIGRATION_TIMEOUT", "run_in_staged_code", "schema_version", "validate_database"]
