"""Fixed, non-negotiable activation allow-list.

Remote release metadata can never add paths to this list. User data directories
(``results``, ``database``, ``config``), VCS data and local environments are
never overwritten by an update.
"""

from __future__ import annotations

CODE_DIRECTORIES = (
    "instatrace",
    "updater",
    "modules",
    "scripts",
    "docs",
    ".github",
    "examples",
)

CODE_FILES = (
    "VERSION",
    "main.py",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "MANIFEST.in",
    "README.md",
    "CHANGELOG.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "install.sh",
    "install-termux.sh",
    "config/config.example.toml",
)

#: Directories that are merged rather than replaced so user plugins survive.
MERGE_DIRECTORIES = ("modules",)

#: Never traversed when backing up the code tree.
EXCLUDED_NAMES = {
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "dist",
    "build",
    "*.egg-info",
    "backups",
    "updates",
    "logs",
    "database",
    "results",
}

#: Absolute user-data paths are intentionally absent from every update operation.
PRESERVED_DIRECTORIES = ("results", "database", "backups", "updates", "logs", "config")


def activation_paths() -> tuple[str, ...]:
    return CODE_DIRECTORIES + CODE_FILES


__all__ = [
    "CODE_DIRECTORIES",
    "CODE_FILES",
    "EXCLUDED_NAMES",
    "MERGE_DIRECTORIES",
    "PRESERVED_DIRECTORIES",
    "activation_paths",
]
