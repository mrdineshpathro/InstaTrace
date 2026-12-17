"""Ed25519 publisher signatures, SHA-256 checksums and safe archive extraction."""

from __future__ import annotations

import base64
import binascii
import json
import os
import platform
import re
import sys
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .checker import Release, Version
from .downloader import DownloadedRelease
from .errors import ArchiveError, ReleaseError, SignatureError
from .fsutil import remove_tree, sha256_file

#: Pinned publisher key for the official InstaTrace release channel. The private
#: half lives only in the protected GitHub Actions signing secret and is never
#: present in this repository.
PUBLIC_KEY_B64 = "r5mWknqLVgyPd9i48I2UvRCNpeeGDdwiVf8YLiu6+aQ="
PUBLIC_KEY_ID = "51115764ea66a81f"
PUBLIC_KEY_ENV = "INSTATRACE_UPDATE_PUBLIC_KEY"
PUBLIC_KEY_ID_ENV = "INSTATRACE_UPDATE_PUBLIC_KEY_ID"

MANIFEST_SCHEMA = "instatrace-release-manifest-v1"
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_FILES = 8000
MAX_FILE_BYTES = 128 * 1024 * 1024
_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_REQUIRED_FILES = (
    "VERSION",
    "pyproject.toml",
    "instatrace/__init__.py",
    "updater/__init__.py",
)


@dataclass
class VerifiedRelease:
    downloaded: DownloadedRelease
    manifest: dict[str, Any]
    package_sha256: str
    package_size: int
    key_id: str


def trusted_public_key() -> tuple[str, str]:
    """Return ``(key_id, base64 public key)``; env supports self-hosted forks."""
    key = os.environ.get(PUBLIC_KEY_ENV, "").strip() or PUBLIC_KEY_B64
    key_id = os.environ.get(PUBLIC_KEY_ID_ENV, "").strip() or PUBLIC_KEY_ID
    return key_id, key


def decode_public_key(value: str | None = None) -> Ed25519PublicKey:
    raw_text = (value or trusted_public_key()[1]).strip()
    if raw_text.startswith("ed25519:"):
        raw_text = raw_text.split(":", 1)[1]
    try:
        raw = base64.b64decode(raw_text, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise SignatureError("The update public key is not valid base64.") from exc
    if len(raw) != 32:
        raise SignatureError("The update public key must contain exactly 32 bytes.")
    try:
        return Ed25519PublicKey.from_public_bytes(raw)
    except ValueError as exc:  # pragma: no cover - exact length already checked
        raise SignatureError("The update public key is not a valid Ed25519 key.") from exc


def decode_signature(value: bytes | str) -> bytes:
    if isinstance(value, bytes):
        raw_text = value.decode("ascii", errors="ignore")
    else:
        raw_text = value
    raw_text = raw_text.strip()
    if not raw_text:
        raise SignatureError("The release signature file is empty.")
    if raw_text.startswith("{"):
        try:
            payload = json.loads(raw_text)
            raw_text = str(payload.get("signature") or "")
        except ValueError as exc:
            raise SignatureError("The release signature JSON is invalid.") from exc
    if raw_text.startswith("ed25519:"):
        raw_text = raw_text.split(":", 1)[1]
    try:
        signature = base64.b64decode("".join(raw_text.split()), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise SignatureError("The release signature is not valid base64.") from exc
    if len(signature) != 64:
        raise SignatureError("An Ed25519 signature must contain exactly 64 bytes.")
    return signature


def verify_signature(data: bytes, signature: bytes | str, public_key: str | None = None) -> None:
    key = decode_public_key(public_key)
    try:
        key.verify(decode_signature(signature), data)
    except InvalidSignature as exc:
        raise SignatureError("Publisher signature verification failed. The update was rejected.") from exc


def parse_checksums(text: str) -> dict[str, str]:
    checksums: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?([^\s]+)$", line)
        if not match:
            raise SignatureError("SHA256SUMS contains a malformed line.")
        digest, name = match.groups()
        if not _SAFE_NAME.match(name) or "/" in name or "\\" in name or name in {".", ".."}:
            raise SignatureError(f"SHA256SUMS contains an unsafe filename: {name[:80]}")
        if name in checksums:
            raise SignatureError(f"SHA256SUMS contains a duplicate entry for {name}.")
        checksums[name] = digest.lower()
    if not checksums:
        raise SignatureError("SHA256SUMS is empty.")
    return checksums


def verify_file_checksum(path: Path, expected: str) -> str:
    if not path.is_file():
        raise SignatureError(f"Required release file is missing: {path.name}")
    actual = sha256_file(path)
    if not _SHA_RE.match(expected or "") or actual.lower() != expected.lower():
        raise SignatureError(f"SHA-256 checksum mismatch for {path.name}. The package is corrupt.")
    return actual


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _validate_manifest(
    manifest: dict[str, Any],
    release: Release,
    checksums: dict[str, str],
    package_path: Path,
) -> None:
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise ReleaseError("The release manifest has an unsupported schema.")
    try:
        version = Version.parse(str(manifest.get("version") or ""))
    except ReleaseError as exc:
        raise ReleaseError("The release manifest has an invalid version.") from exc
    if version != release.version:
        raise ReleaseError("The release manifest version does not match the GitHub release.")
    tag = str(manifest.get("tag") or "")
    if tag and tag.lower() not in {release.tag_name.lower(), f"v{version}", str(version)}:
        raise ReleaseError("The release manifest tag does not match the GitHub release.")
    if bool(manifest.get("prerelease")) != bool(version.is_prerelease):
        raise ReleaseError("The release manifest channel metadata is inconsistent.")
    min_python = str(manifest.get("min_python") or "3.10")
    try:
        required = tuple(int(part) for part in min_python.split(".")[:2])
    except ValueError as exc:
        raise ReleaseError("The release manifest has an invalid minimum Python version.") from exc
    if sys.version_info[:2] < required:
        raise ReleaseError(
            f"This update requires Python {min_python} or newer; running {platform.python_version()}."
        )
    platforms = manifest.get("platforms") or ["any"]
    if not isinstance(platforms, list):
        raise ReleaseError("The release manifest platform list is invalid.")
    current = "windows" if os.name == "nt" else ("darwin" if sys.platform == "darwin" else "linux")
    allowed = {str(item).lower() for item in platforms}
    if "any" not in allowed and current not in allowed:
        raise ReleaseError(f"This release does not support the current platform ({current}).")
    assets = manifest.get("assets")
    if not isinstance(assets, list) or not assets:
        raise ReleaseError("The release manifest has no asset list.")
    manifest_assets: dict[str, dict[str, Any]] = {}
    for item in assets:
        if not isinstance(item, dict):
            raise ReleaseError("The release manifest contains an invalid asset entry.")
        name = str(item.get("name") or "")
        if not _SAFE_NAME.match(name):
            raise ReleaseError("The release manifest contains an unsafe asset name.")
        if name in manifest_assets:
            raise ReleaseError("The release manifest contains duplicate assets.")
        if name not in checksums:
            raise ReleaseError(f"The signed checksum list does not cover {name}.")
        if str(item.get("sha256") or "").lower() != checksums[name]:
            raise ReleaseError(f"The manifest checksum for {name} disagrees with SHA256SUMS.")
        if _as_int(item.get("size")) and package_path.name == name:
            if _as_int(item.get("size")) != package_path.stat().st_size:
                raise ReleaseError("The installed package size does not match the signed manifest.")
        manifest_assets[name] = item
    if package_path.name not in manifest_assets:
        raise ReleaseError("The downloaded package is not listed in the signed manifest.")
    selected = manifest_assets[package_path.name]
    if str(selected.get("sha256") or "").lower() != checksums[package_path.name]:
        raise ReleaseError("The package checksum is inconsistent.")
    if _as_int(manifest.get("schema_version")) < 1:
        raise ReleaseError("The release manifest is missing its database schema version.")


def verify_download(
    downloaded: DownloadedRelease,
    release: Release | None = None,
    *,
    public_key: str | None = None,
) -> VerifiedRelease:
    """Verify the detached signature, checksums and signed manifest.

    Every check is repeated here from disk; having verified a manifest earlier
    does not make a later installation safe.
    """
    release = release or downloaded.release
    checksums_bytes = downloaded.checksums_path.read_bytes()
    verify_signature(checksums_bytes, downloaded.signature_path.read_bytes(), public_key)
    checksums = parse_checksums(checksums_bytes.decode("utf-8", errors="strict"))
    if downloaded.manifest_path.name not in checksums:
        raise SignatureError("SHA256SUMS does not cover release-manifest.json.")
    if downloaded.package_path.name not in checksums:
        raise SignatureError("SHA256SUMS does not cover the selected package.")
    verify_file_checksum(downloaded.manifest_path, checksums[downloaded.manifest_path.name])
    package_sha = verify_file_checksum(downloaded.package_path, checksums[downloaded.package_path.name])
    try:
        manifest = json.loads(downloaded.manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReleaseError("The release manifest is not valid JSON.") from exc
    if not isinstance(manifest, dict):
        raise ReleaseError("The release manifest must be a JSON object.")
    _validate_manifest(manifest, release, checksums, downloaded.package_path)
    key_id, _key = trusted_public_key()
    manifest_key_id = str(manifest.get("signing_key_id") or "")
    if manifest_key_id and manifest_key_id != key_id:
        raise SignatureError("The release was signed with an untrusted publisher key.")
    return VerifiedRelease(
        downloaded=downloaded,
        manifest=manifest,
        package_sha256=package_sha,
        package_size=downloaded.package_path.stat().st_size,
        key_id=key_id,
    )


def _safe_member(name: str) -> PurePosixPath:
    if not name or name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name):
        raise ArchiveError("The release archive contains an absolute path.")
    normalised = name.replace("\\", "/")
    path = PurePosixPath(normalised)
    if any(part in {"", ".", ".."} for part in path.parts):
        raise ArchiveError(f"The release archive contains an unsafe path: {name[:120]}")
    if len(normalised) > 512:
        raise ArchiveError("The release archive contains an overlong path.")
    return path


def _destination(root: Path, relative: PurePosixPath) -> Path:
    target = root.joinpath(*relative.parts)
    resolved_root = root.resolve()
    parent = target.parent.resolve()
    if parent != resolved_root and resolved_root not in parent.parents:
        raise ArchiveError(f"The release archive path escapes the staging directory: {relative}")
    return target


def _extract_tar(archive: Path, destination: Path) -> None:
    try:
        handle = tarfile.open(archive, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise ArchiveError("The release tar.gz archive is corrupt.") from exc
    with handle:
        members = handle.getmembers()
        if len(members) > MAX_ARCHIVE_FILES:
            raise ArchiveError("The release archive contains too many files.")
        total = 0
        for member in members:
            relative = _safe_member(member.name)
            target = _destination(destination, relative)
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise ArchiveError("The release archive contains a link or special file.")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise ArchiveError("The release archive contains an unsupported entry.")
            if member.size > MAX_FILE_BYTES:
                raise ArchiveError("The release archive contains an oversized file.")
            total += member.size
            if total > MAX_ARCHIVE_BYTES:
                raise ArchiveError("The release archive exceeds the uncompressed size limit.")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = handle.extractfile(member)
            if source is None:
                raise ArchiveError("The release archive contains an unreadable file.")
            with open(target, "xb") as output:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)


def _extract_zip(archive: Path, destination: Path) -> None:
    try:
        handle = zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError("The release zip archive is corrupt.") from exc
    with handle:
        infos = handle.infolist()
        if len(infos) > MAX_ARCHIVE_FILES:
            raise ArchiveError("The release archive contains too many files.")
        total = 0
        for info in infos:
            relative = _safe_member(info.filename)
            target = _destination(destination, relative)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ArchiveError("The release archive contains a symbolic link.")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if info.flag_bits & 0x1:
                raise ArchiveError("The release archive contains an encrypted file.")
            if info.file_size > MAX_FILE_BYTES:
                raise ArchiveError("The release archive contains an oversized file.")
            total += info.file_size
            if total > MAX_ARCHIVE_BYTES:
                raise ArchiveError("The release archive exceeds the uncompressed size limit.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with handle.open(info) as source, open(target, "xb") as output:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    output.write(chunk)


def extract_archive(archive: Path, destination: Path, *, expected_version: str) -> Path:
    """Extract an archive after validating every path and the VERSION file."""
    if destination.exists():
        remove_tree(destination)
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    suffix = archive.name.lower()
    if suffix.endswith(".tar.gz") or suffix.endswith(".tgz"):
        _extract_tar(archive, destination)
    elif suffix.endswith(".zip"):
        _extract_zip(archive, destination)
    else:
        raise ArchiveError("Unsupported release archive format.")
    children = [child for child in destination.iterdir() if child.name != "__MACOSX"]
    root = destination
    if len(children) == 1 and children[0].is_dir():
        root = children[0]
    missing = [name for name in _REQUIRED_FILES if not (root / name).is_file()]
    if missing:
        raise ArchiveError("The release archive is incomplete: " + ", ".join(missing))
    try:
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ArchiveError("The release archive has no readable VERSION file.") from exc
    if version != expected_version:
        raise ArchiveError(
            f"The package VERSION ({version}) does not match the signed release ({expected_version})."
        )
    return root


__all__ = [
    "MANIFEST_SCHEMA",
    "PUBLIC_KEY_B64",
    "PUBLIC_KEY_ID",
    "VerifiedRelease",
    "decode_public_key",
    "decode_signature",
    "extract_archive",
    "parse_checksums",
    "trusted_public_key",
    "verify_download",
    "verify_file_checksum",
    "verify_signature",
]
