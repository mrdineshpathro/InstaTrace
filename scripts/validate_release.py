#!/usr/bin/env python3
"""Validate release assets before publishing: signature, checksums, archives."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from updater.checker import Release, ReleaseAsset, Version  # noqa: E402
from updater.downloader import DownloadedRelease  # noqa: E402
from updater.verifier import extract_archive, verify_download  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate InstaTrace release assets.")
    parser.add_argument("--dir", type=Path, default=Path("dist/release"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--target", choices=["tar.gz", "zip"], default="tar.gz")
    args = parser.parse_args(argv)
    root = args.dir.resolve()
    version = Version.parse(args.version)
    package = root / f"instatrace-v{version}.{args.target}"
    required = [root / "release-manifest.json", root / "SHA256SUMS", root / "SHA256SUMS.sig", package]
    for path in required:
        if not path.is_file():
            raise SystemExit(f"Missing release asset: {path.name}")
    manifest = json.loads((root / "release-manifest.json").read_text(encoding="utf-8"))
    assets = {
        str(item["name"]): ReleaseAsset(
            name=str(item["name"]),
            url="https://github.com/mrdineshpathro/InstaTrace/releases/download/",
            size=int(item.get("size") or 0),
        )
        for item in manifest.get("assets", [])
    }
    release = Release(
        version=version,
        tag_name=f"v{version}",
        name=f"v{version}",
        notes="",
        published_at="",
        prerelease=version.is_prerelease,
        html_url="",
        assets=assets,
    )
    delivery = DownloadedRelease(
        release=release,
        directory=root,
        manifest_path=root / "release-manifest.json",
        checksums_path=root / "SHA256SUMS",
        signature_path=root / "SHA256SUMS.sig",
        package_path=package,
    )
    verified = verify_download(delivery, release)
    with tempfile.TemporaryDirectory(prefix="instatrace-release-check-") as directory:
        staged = extract_archive(package, Path(directory) / "extract", expected_version=str(version))
        assert (staged / "instatrace" / "cli.py").is_file()
        assert (staged / "instatrace" / "links.py").is_file()
        assert (staged / "updater" / "installer.py").is_file()
        assert (staged / "VERSION").read_text(encoding="utf-8").strip() == str(version)
    print(f"Validated v{version}: signature {verified.key_id}, sha256 {verified.package_sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
