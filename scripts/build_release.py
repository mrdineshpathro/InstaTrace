#!/usr/bin/env python3
"""Build deterministic, signed-release-ready InstaTrace archives.

The script never publishes anything and never reads credentials. It creates
``.tar.gz`` and ``.zip`` packages plus release-manifest.json, SHA256SUMS and
release-notes.md in ``dist/release``. Signing is a separate, auditable step.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tarfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_OUTPUT = ROOT / "dist" / "release"
INCLUDE = (
    "VERSION",
    "README.md",
    "CHANGELOG.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "MANIFEST.in",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "main.py",
    "install.sh",
    "install-termux.sh",
    "config/config.example.toml",
    "config/update.json",
    "instatrace",
    "updater",
    "modules",
    "scripts",
    "docs",
    "examples",
    ".github",
)
EXCLUDE_PARTS = {
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "dist",
    "build",
    "backups",
    "updates",
    "logs",
    "results",
    "database",
    "tests",
    "config/config.toml",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".wal", ".shm", ".pem", ".key"}
EXECUTABLES = {"install.sh", "install-termux.sh"}


def read_version(root: Path) -> str:
    text = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not re.match(r"^\d+\.\d+\.\d+([.-][0-9A-Za-z.-]+)?$", text):
        raise SystemExit(f"Invalid VERSION: {text!r}")
    return text


def validate_metadata(version: str) -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if 'dynamic = ["version"]' not in pyproject:
        raise SystemExit("pyproject.toml must derive its version dynamically from VERSION.")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if f"## [{version}]" not in changelog:
        raise SystemExit(f"CHANGELOG.md has no '## [{version}]' section.")
    if not (ROOT / "docs" / "releases" / f"v{version}.md").is_file():
        raise SystemExit(f"Missing docs/releases/v{version}.md release notes.")
    from instatrace import __version__ as app_version

    if app_version != version:
        raise SystemExit(f"instatrace.__version__ ({app_version}) does not match VERSION ({version}).")


def iter_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for name in INCLUDE:
        source = root / name
        if not source.exists():
            continue
        if source.is_file():
            files.append(source)
            continue
        for current, dirs, names in os.walk(source):
            dirs[:] = sorted(
                directory
                for directory in dirs
                if directory not in EXCLUDE_PARTS and ".egg-info" not in directory
            )
            for filename in sorted(names):
                path = Path(current) / filename
                relative = path.relative_to(root).as_posix()
                if relative in EXCLUDE_PARTS or any(part in EXCLUDE_PARTS for part in path.parts):
                    continue
                if path.suffix.lower() in EXCLUDE_SUFFIXES:
                    continue
                files.append(path)
    return sorted(set(files), key=lambda item: item.relative_to(root).as_posix())


def archive_name(version: str, suffix: str) -> str:
    return f"instatrace-v{version}.{suffix}"


def _tarinfo(relative: str, source: Path, mtime: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(relative)
    info.size = source.stat().st_size
    info.mtime = mtime
    info.mode = 0o755 if relative in EXECUTABLES or os.access(source, os.X_OK) else 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    return info


def write_tar(path: Path, base: Path, files: list[Path], version: str, mtime: int) -> None:
    with tarfile.open(path, "w:gz", compresslevel=9) as handle:
        for source in files:
            relative = source.relative_to(base).as_posix()
            info = _tarinfo(f"{base.name}/{relative}", source, mtime)
            with open(source, "rb") as stream:
                handle.addfile(info, stream)


def write_zip(path: Path, base: Path, files: list[Path], mtime: int) -> None:
    stamp = time.localtime(max(315532800, mtime))[:6]
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
        for source in files:
            relative = source.relative_to(base).as_posix()
            info = zipfile.ZipInfo(f"{base.name}/{relative}", date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if relative in EXECUTABLES or os.access(source, os.X_OK) else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.create_system = 3
            with open(source, "rb") as stream:
                handle.writestr(info, stream.read())


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def changelog_section(version: str) -> str:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(rf"^## \[{re.escape(version)}\].*?$(.*?)(?=^## \[|\Z)", text, re.M | re.S)
    if not match:
        raise SystemExit(f"Could not extract CHANGELOG section for {version}.")
    section = match.group(0).strip() + "\n"
    return section.replace("](docs/", "](https://github.com/mrdineshpathro/InstaTrace/blob/main/docs/")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build InstaTrace release packages.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--source-date-epoch", type=int, default=0)
    parser.add_argument("--version", default="")
    args = parser.parse_args(argv)
    version = args.version or read_version(ROOT)
    validate_metadata(version)
    output = args.output.resolve()
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True, exist_ok=True)
    base_name = f"instatrace-v{version}"
    staging = output / ".tree" / base_name
    staging.mkdir(parents=True, exist_ok=True)
    files = iter_files(ROOT)
    for source in files:
        relative = source.relative_to(ROOT)
        destination = staging / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    mtime = args.source_date_epoch or int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    if not mtime:
        try:
            import subprocess

            mtime = int(
                subprocess.check_output(["git", "log", "-1", "--format=%ct"], cwd=ROOT, text=True).strip()
            )
        except Exception:
            mtime = int(time.time())
    tar_path = output / archive_name(version, "tar.gz")
    zip_path = output / archive_name(version, "zip")
    write_tar(tar_path, staging, [staging / item.relative_to(ROOT) for item in files], version, mtime)
    write_zip(zip_path, staging, [staging / item.relative_to(ROOT) for item in files], mtime)
    shutil.rmtree(output / ".tree", ignore_errors=True)
    assets = []
    for path in (tar_path, zip_path):
        assets.append({"name": path.name, "sha256": sha256(path), "size": path.stat().st_size})
    manifest = {
        "schema": "instatrace-release-manifest-v1",
        "version": version,
        "tag": f"v{version}",
        "prerelease": bool(re.search(r"[.-](a|b|rc|beta|alpha|dev)", version.lower())),
        "channel": "stable" if not re.search(r"[.-](a|b|rc|beta|alpha|dev)", version.lower()) else "beta",
        "min_python": "3.10",
        "platforms": ["any"],
        "schema_version": 2,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mtime)),
        "source_date_epoch": mtime,
        "signature_algorithm": "ed25519",
        "signing_key_id": os.environ.get("INSTATRACE_UPDATE_PUBLIC_KEY_ID", "51115764ea66a81f"),
        "install_paths": [
            "instatrace",
            "updater",
            "modules",
            "scripts",
            "docs",
            ".github",
            "examples",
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
    "config/update.json",
        ],
        "assets": assets,
    }
    (output / "release-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    sum_files = [output / "release-manifest.json", tar_path, zip_path]
    (output / "SHA256SUMS").write_text(
        "".join(f"{sha256(path)}  {path.name}\n" for path in sum_files), encoding="utf-8"
    )
    (output / "release-notes.md").write_text(changelog_section(version), encoding="utf-8")
    print(f"Built InstaTrace v{version} in {output}")
    for path in sorted(output.iterdir()):
        if path.is_file():
            print(f"  {path.name}  {path.stat().st_size:,} bytes")
    print("Next: sign SHA256SUMS with scripts/sign_release.py and upload all assets.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
