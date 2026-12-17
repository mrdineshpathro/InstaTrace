"""Streaming, bounded downloads of signed GitHub release assets."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .checker import Release, ReleaseAsset
from .errors import NetworkError, ReleaseError
from .fsutil import atomic_write_bytes, remove_tree, sha256_file
from .paths import UpdatePaths

ALLOWED_ASSET_HOSTS = {
    "github.com",
    "www.github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
MAX_ASSET_BYTES = 256 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
ProgressCallback = Callable[[str, str, int, int, int], None]


def _allowed_url(value: str) -> str:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in ALLOWED_ASSET_HOSTS or parsed.username or parsed.password:
        raise NetworkError(f"Refusing to download a release asset from an untrusted URL: {value[:120]}")
    return value


@dataclass
class DownloadedRelease:
    release: Release
    directory: Path
    manifest_path: Path
    checksums_path: Path
    signature_path: Path
    package_path: Path
    total_bytes: int = 0

    def public_dict(self) -> dict[str, object]:
        return {
            "version": str(self.release.version),
            "directory": str(self.directory),
            "package": self.package_path.name,
            "package_size": self.package_path.stat().st_size if self.package_path.exists() else 0,
            "package_sha256": sha256_file(self.package_path) if self.package_path.exists() else "",
            "downloaded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

    def cleanup(self) -> None:
        remove_tree(self.directory)


class Downloader:
    """Download only the assets needed to verify and install a release."""

    def __init__(
        self,
        paths: UpdatePaths,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 60.0,
        token: str | None = None,
    ) -> None:
        self.paths = paths
        self.transport = transport
        self.timeout = max(10.0, float(timeout))
        self.token = (token if token is not None else os.environ.get("INSTATRACE_GITHUB_TOKEN", "")).strip()

    def _headers(self, asset: ReleaseAsset) -> dict[str, str]:
        headers = {
            "User-Agent": "InstaTrace-Updater",
            "Accept": "application/octet-stream",
        }
        if asset.url == asset.api_url and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _download(self, asset: ReleaseAsset, destination: Path, progress: ProgressCallback | None) -> int:
        url = _allowed_url(asset.safe_url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".part")
        temporary.unlink(missing_ok=True)
        received = 0
        last_report = 0.0
        headers = self._headers(asset)
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=False, transport=self.transport) as client:
                request = client.build_request("GET", url, headers=headers)
                response = client.send(request, stream=True)
                for _hop in range(6):
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location", "")
                        response.close()
                        if not location:
                            raise NetworkError(f"Release asset redirect for {asset.name} had no location.")
                        url = _allowed_url(str(httpx.URL(url).join(location)))
                        request = client.build_request("GET", url, headers=headers)
                        response = client.send(request, stream=True)
                        continue
                    break
                else:
                    response.close()
                    raise NetworkError(f"Too many redirects while downloading {asset.name}.")
                if response.status_code >= 400:
                    response.close()
                    raise NetworkError(
                        f"Downloading {asset.name} failed with HTTP {response.status_code}."
                    )
                declared = int(response.headers.get("content-length") or 0)
                limit = min(MAX_ASSET_BYTES, max(1, declared) if declared else MAX_ASSET_BYTES)
                with open(temporary, "wb") as handle:
                    for chunk in response.iter_bytes(256 * 1024):
                        received += len(chunk)
                        if received > limit:
                            raise NetworkError(
                                f"Release asset {asset.name} exceeds the {limit}-byte safety limit."
                            )
                        handle.write(chunk)
                        now = time.monotonic()
                        if progress and now - last_report > 0.15:
                            percent = int(received * 100 / declared) if declared else 0
                            progress("download", f"Downloading {asset.name}", received, declared, percent)
                            last_report = now
                    handle.flush()
                    os.fsync(handle.fileno())
                response.close()
            if declared and received != declared:
                raise NetworkError(
                    f"Download of {asset.name} was incomplete ({received} of {declared} bytes)."
                )
            os.replace(temporary, destination)
            if progress:
                progress("download", f"Downloaded {asset.name}", received, declared or received, 100)
            return received
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

    def download_release(
        self,
        release: Release,
        *,
        progress: ProgressCallback | None = None,
        attempts: int = 3,
    ) -> DownloadedRelease:
        required = release.required_assets()
        package = release.package_asset
        total = package.size + sum(asset.size for name, asset in required.items() if name != package.name)
        if total > MAX_TOTAL_BYTES:
            raise NetworkError("The selected release assets exceed the update size limit.")
        directory = self.paths.downloads / f"v{release.version}-{uuid.uuid4().hex[:10]}"
        if directory.exists():
            remove_tree(directory)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        names = ["release-manifest.json", "SHA256SUMS", "SHA256SUMS.sig", package.name]
        paths: dict[str, Path] = {}
        downloaded_total = 0
        try:
            for name in names:
                asset = required[name]
                destination = directory / name
                last_error: Exception | None = None
                for attempt in range(max(1, attempts)):
                    try:
                        downloaded_total += self._download(asset, destination, progress)
                        last_error = None
                        break
                    except NetworkError as exc:
                        last_error = exc
                        if attempt + 1 < attempts:
                            time.sleep(0.5 * (attempt + 1))
                if last_error is not None:
                    raise last_error
                paths[name] = destination
            metadata = {"version": str(release.version), "assets": len(paths), "bytes": downloaded_total}
            atomic_write_bytes(
                directory / "download.json",
                (json.dumps(metadata, sort_keys=True) + "\n").encode("utf-8"),
                mode=0o600,
            )
            return DownloadedRelease(
                release=release,
                directory=directory,
                manifest_path=paths["release-manifest.json"],
                checksums_path=paths["SHA256SUMS"],
                signature_path=paths["SHA256SUMS.sig"],
                package_path=paths[package.name],
                total_bytes=downloaded_total,
            )
        except Exception:
            remove_tree(directory)
            raise

    def latest_download(self, version: str | None = None) -> DownloadedRelease | None:
        candidates = sorted(
            [path for path in self.paths.downloads.iterdir() if path.is_dir()] if self.paths.downloads.exists() else [],
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for directory in candidates:
            if version and not directory.name.startswith(f"v{version}-"):
                continue
            try:
                metadata = json.loads((directory / "download.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            name = str(metadata.get("version") or "")
            try:
                from .checker import Version

                parsed = Version.parse(name)
            except ReleaseError:
                continue
            package_name = f"instatrace-v{parsed}.tar.gz" if os.name != "nt" else f"instatrace-v{parsed}.zip"
            delivery = DownloadedRelease(
                release=Release(
                    version=parsed,
                    tag_name=f"v{parsed}",
                    name=f"v{parsed}",
                    notes="",
                    published_at="",
                    prerelease=parsed.is_prerelease,
                    html_url="",
                ),
                directory=directory,
                manifest_path=directory / "release-manifest.json",
                checksums_path=directory / "SHA256SUMS",
                signature_path=directory / "SHA256SUMS.sig",
                package_path=directory / package_name,
                total_bytes=int(metadata.get("bytes") or 0),
            )
            if delivery.package_path.exists() and delivery.manifest_path.exists():
                return delivery
        return None

    def cleanup(self, parts: int = 2) -> None:
        """Retain only the newest downloaded releases."""
        if not self.paths.downloads.exists():
            return
        directories = sorted(
            [path for path in self.paths.downloads.iterdir() if path.is_dir()],
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for directory in directories[max(1, parts) :]:
            shutil.rmtree(directory, ignore_errors=True)


__all__ = ["DownloadedRelease", "Downloader", "MAX_ASSET_BYTES", "MAX_TOTAL_BYTES"]
