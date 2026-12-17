"""Versioned, staged database migration runner.

The new code performs the migration before activation. The previous process is
not used, so new schema steps are sourced from the signed package itself. A
database backup is always taken by the installer first, and any failure triggers
the configured rollback path.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from .errors import MigrationError

MIGRATION_TIMEOUT = 300
_SCRIPT = r"""
import json
import sys
from pathlib import Path

from instatrace.database import Database, SCHEMA_VERSION

path = Path(sys.argv[1])
db = Database(path).connect()
try:
    version = db.schema_version()
    tables = sorted(
        row[0]
        for row in db.query("SELECT name FROM sqlite_master WHERE type='table'")
    )
finally:
    db.close()
print(json.dumps({"schema_version": version, "expected": SCHEMA_VERSION, "tables": tables}))
"""


def schema_version(database_path: Path | str) -> int:
    path = Path(database_path)
    if not path.exists():
        return 0
    try:
        with sqlite3.connect(str(path), timeout=30.0) as connection:
            row = connection.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
    except sqlite3.Error:
        return 0
    try:
        return int(row[0]) if row else 0
    except (TypeError, ValueError):
        return 0


def run_in_staged_code(
    staged_root: Path | str,
    database_path: Path | str,
    *,
    python: str | None = None,
    timeout: int = MIGRATION_TIMEOUT,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run idempotent schema initialization with the staged release code."""
    root = Path(staged_root).resolve()
    database = Path(database_path).resolve()
    if not (root / "instatrace" / "database.py").is_file():
        raise MigrationError("The staged release has no database module.")
    if not (root / "updater" / "migration.py").is_file():
        raise MigrationError("The staged release has no migration module.")
    environment = dict(os.environ)
    environment.update(env or {})
    environment["PYTHONPATH"] = str(root) + (os.pathsep + environment["PYTHONPATH"] if environment.get("PYTHONPATH") else "")
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        result = subprocess.run(
            [python or sys.executable, "-c", _SCRIPT, str(database)],
            cwd=str(root),
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MigrationError(f"Database migration could not run: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-1500:]
        raise MigrationError(f"Database migration failed (exit {result.returncode}): {detail}")
    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise MigrationError("Database migration returned no valid status.") from exc
    if int(payload.get("schema_version") or 0) != int(payload.get("expected") or -1):
        raise MigrationError(
            f"Database schema is {payload.get('schema_version')} but the release expects {payload.get('expected')}."
        )
    return payload


def validate_database(database_path: Path | str, expected_version: int) -> dict[str, Any]:
    actual = schema_version(database_path)
    if actual != expected_version:
        raise MigrationError(f"Database schema is {actual}, expected {expected_version}.")
    return {"schema_version": actual, "expected": expected_version, "tables": []}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Run staged InstaTrace database migrations.")
    parser.add_argument("--root", required=True)
    parser.add_argument("--db", required=True)
    args = parser.parse_args(argv)
    try:
        payload = run_in_staged_code(args.root, args.db)
    except MigrationError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps({"ok": True, **payload}))
    return 0


if __name__ == "__main__":  # pragma: no cover - module CLI
    raise SystemExit(main())


__all__ = ["MIGRATION_TIMEOUT", "run_in_staged_code", "schema_version", "validate_database"]
