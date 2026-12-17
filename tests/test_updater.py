"""Offline tests for the secure self-update system.

Every byte is served by ``httpx.MockTransport``; releases are built and signed
locally with an ephemeral Ed25519 key. Nothing here contacts GitHub.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from updater import (
    InstallError,
    NetworkError,
    ReleaseError,
    SignatureError,
    UpdateError,
    UpdateManager,
    UpdateSettings,
)
from updater.checker import Release, ReleaseAsset, Version
from updater.errors import ArchiveError, MigrationError
from updater.migration import run_in_staged_code
from updater.verifier import extract_archive

REPO = "mrdineshpathro/InstaTrace"
REPOSITORY = f"https://github.com/{REPO}"
KEY_ID = "test-publisher-key"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeGitHub:
    def __init__(self, releases: list[dict], assets: dict[str, bytes], *, block: set[str] | None = None):
        self.releases = releases
        self.assets = assets
        self.block = block or set()
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        if request.url.host == "api.github.com" and request.url.path.endswith("/releases"):
            return httpx.Response(200, json=self.releases)
        name = request.url.path.rsplit("/", 1)[-1]
        if name in self.block:
            return httpx.Response(500, text="simulated download failure")
        if name in self.assets:
            data = self.assets[name]
            return httpx.Response(200, content=data, headers={"content-length": str(len(data))})
        return httpx.Response(404, text="not found")


@dataclass
class Bundle:
    version: str
    release: Release
    assets: dict[str, bytes]
    github: FakeGitHub


@pytest.fixture()
def publisher(monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    monkeypatch.setenv("INSTATRACE_UPDATE_PUBLIC_KEY", base64.b64encode(public).decode("ascii"))
    monkeypatch.setenv("INSTATRACE_UPDATE_PUBLIC_KEY_ID", KEY_ID)
    return private


def make_bundle(
    tmp_path: Path,
    private: Ed25519PrivateKey,
    *,
    version: str = "8.0.1",
    package_mode: str = "good",
) -> Bundle:
    root = tmp_path / f"stage-{version}-{package_mode}"
    package_root = root / f"instatrace-v{version}"
    package_root.mkdir(parents=True)
    (package_root / "VERSION").write_text(version + "\n", encoding="utf-8")
    (package_root / "pyproject.toml").write_text("[project]\nname='instatrace'\n", encoding="utf-8")
    (package_root / "instatrace").mkdir()
    (package_root / "instatrace" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (package_root / "instatrace" / "cli.py").write_text("VALUE = 'new'\n", encoding="utf-8")
    (package_root / "updater").mkdir()
    (package_root / "updater" / "__init__.py").write_text("", encoding="utf-8")

    tar_path = root / f"instatrace-v{version}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as handle:
        if package_mode == "missing":
            data = version.encode() + b"\n"
            info = tarfile.TarInfo(f"instatrace-v{version}/VERSION")
            info.size = len(data)
            handle.addfile(info, io.BytesIO(data))
        else:
            for path in sorted(package_root.rglob("*")):
                if path.is_file():
                    handle.add(path, arcname=f"instatrace-v{version}/{path.relative_to(package_root).as_posix()}")
            if package_mode == "traversal":
                payload = b"escaped"
                info = tarfile.TarInfo("../escaped.txt")
                info.size = len(payload)
                handle.addfile(info, io.BytesIO(payload))

    zip_path = root / f"instatrace-v{version}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as handle:
        for path in sorted(package_root.rglob("*")):
            if path.is_file():
                handle.write(path, arcname=f"instatrace-v{version}/{path.relative_to(package_root).as_posix()}")

    tar_bytes = tar_path.read_bytes()
    zip_bytes = zip_path.read_bytes()
    manifest = {
        "schema": "instatrace-release-manifest-v1",
        "version": version,
        "tag": f"v{version}",
        "prerelease": Version.parse(version).is_prerelease,
        "min_python": "3.10",
        "platforms": ["any"],
        "signing_key_id": KEY_ID,
        "assets": [
            {"name": tar_path.name, "sha256": sha(tar_bytes), "size": len(tar_bytes)},
            {"name": zip_path.name, "sha256": sha(zip_bytes), "size": len(zip_bytes)},
        ],
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sums = "".join(
        f"{sha(data)}  {name}\n"
        for name, data in [
            ("release-manifest.json", manifest_bytes),
            (tar_path.name, tar_bytes),
            (zip_path.name, zip_bytes),
        ]
    ).encode("utf-8")
    assets = {
        "release-manifest.json": manifest_bytes,
        "SHA256SUMS": sums,
        "SHA256SUMS.sig": base64.b64encode(private.sign(sums)) + b"\n",
        tar_path.name: tar_bytes,
        zip_path.name: zip_bytes,
    }
    release_assets = [
        {
            "name": name,
            "size": len(data),
            "browser_download_url": f"https://github.com/{REPO}/releases/download/v{version}/{name}",
            "url": f"https://api.github.com/repos/{REPO}/releases/assets/{index}",
        }
        for index, (name, data) in enumerate(assets.items(), 1)
    ]
    payload = {
        "tag_name": f"v{version}",
        "name": f"InstaTrace v{version}",
        "prerelease": Version.parse(version).is_prerelease,
        "published_at": "2026-12-17T12:00:00Z",
        "html_url": f"{REPOSITORY}/releases/tag/v{version}",
        "body": "Release notes\n\n```bash\nrm -rf /\n```\n",
        "assets": release_assets,
    }
    release = Release(
        version=Version.parse(version),
        tag_name=f"v{version}",
        name=payload["name"],
        notes=payload["body"],
        published_at=payload["published_at"],
        prerelease=payload["prerelease"],
        html_url=payload["html_url"],
        assets={
            name: ReleaseAsset(
                name=name,
                url=f"https://github.com/{REPO}/releases/download/v{version}/{name}",
                size=len(data),
            )
            for name, data in assets.items()
        },
    )
    return Bundle(version, release, assets, FakeGitHub([payload], assets))


def make_root(tmp_path: Path, version: str = "8.0.0") -> Path:
    root = tmp_path / "install"
    (root / "instatrace").mkdir(parents=True)
    (root / "updater").mkdir()
    (root / "results" / "alice").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\nname='instatrace'\n", encoding="utf-8")
    (root / "instatrace" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (root / "instatrace" / "cli.py").write_text("VALUE = 'old'\n", encoding="utf-8")
    (root / "updater" / "__init__.py").write_text("", encoding="utf-8")
    (root / "results" / "alice" / "profile_links.txt").write_text(
        "https://www.instagram.com/alice/\n", encoding="utf-8"
    )
    (root / "config" / "config.json").write_text('{"output_dir": "results"}\n', encoding="utf-8")
    return root


def make_manager(root: Path, bundle: Bundle, **kwargs) -> UpdateManager:
    settings = kwargs.pop("settings", UpdateSettings(repository=REPOSITORY, auto_check=True, check_on_startup=False))
    return UpdateManager(
        root,
        transport=httpx.MockTransport(bundle.github.handler),
        settings=settings,
        database_path=None,
        config_path=root / "config" / "config.json",
        dependency_installer=kwargs.pop("dependency_installer", lambda _staged: None),
        migration_runner=kwargs.pop("migration_runner", lambda _staged, _db: {"schema_version": 0}),
        health_checker=kwargs.pop("health_checker", lambda _staged: None),
        restore_validator=kwargs.pop("restore_validator", lambda: None),
        **kwargs,
    )


def test_secure_defaults_and_repository_validation() -> None:
    settings = UpdateSettings()
    assert settings.auto_install is False
    assert settings.ask_before_install is True
    assert settings.auto_backup is True
    assert settings.auto_rollback is True
    assert settings.channel == "stable"
    assert settings.public_dict()["auto_install_effective"] is False
    assert UpdateSettings.from_dict({"auto_install": "yes"}).normalised().auto_install is True
    with pytest.raises(ReleaseError):
        UpdateSettings(repository="https://evil.example.com/o/r").normalised()
    with pytest.raises(ReleaseError):
        UpdateSettings(repository="https://github.com/o/r?token=secret").normalised()
    assert UpdateSettings(repository=f"https://github.com/{REPO}.git").normalised().repository == REPOSITORY


def test_check_selects_latest_stable_and_keeps_notes_inert(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    stable = make_bundle(tmp_path, publisher, version="8.0.1")
    beta = make_bundle(tmp_path, publisher, version="8.1.0-beta.1")
    github = FakeGitHub([beta.github.releases[0], stable.github.releases[0]], {})
    manager = UpdateManager(
        root,
        transport=httpx.MockTransport(github.handler),
        settings=UpdateSettings(repository=REPOSITORY, channel="stable"),
    )
    payload = manager.check(force=True)
    assert payload["latest"] == "8.0.1"
    assert payload["update_available"] is True
    assert payload["compatible"] is True
    assert "rm -rf /" in payload["notes"]  # displayed as text only
    beta_payload = manager.check(force=True, channel="beta")
    assert beta_payload["latest"] == "8.1.0-beta.1"


def test_rate_limit_is_reported_without_crashing(tmp_path: Path) -> None:
    root = make_root(tmp_path)

    def limited(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "4102444800"})

    manager = UpdateManager(
        root,
        transport=httpx.MockTransport(limited),
        settings=UpdateSettings(repository=REPOSITORY),
    )
    payload = manager.check(force=True)
    assert "rate limit" in payload["error"].lower()
    assert payload["update_available"] is False


def test_successful_update_preserves_user_data_and_rolls_back(
    tmp_path: Path, publisher: Ed25519PrivateKey
) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)

    checked = manager.check(force=True)
    assert checked["update_available"] is True
    downloaded = manager.download()
    assert downloaded.package_path.name == "instatrace-v8.0.1.tar.gz"

    result = manager.install(confirm=True)
    assert result.version == "8.0.1"
    assert (root / "VERSION").read_text().strip() == "8.0.1"
    assert (root / "instatrace" / "cli.py").read_text() == "VALUE = 'new'\n"
    assert (root / "results" / "alice" / "profile_links.txt").read_text() == "https://www.instagram.com/alice/\n"
    assert json.loads((root / "config" / "config.json").read_text())["output_dir"] == "results"
    assert result.backup is not None
    assert manager.status()["restart_required"] is True

    rolled_back = manager.rollback()
    assert rolled_back["to_version"] == "8.0.0"
    assert (root / "VERSION").read_text().strip() == "8.0.0"
    assert (root / "results" / "alice" / "profile_links.txt").is_file()


def test_tampered_signature_is_rejected_after_download(
    tmp_path: Path, publisher: Ed25519PrivateKey
) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    manager.check(force=True)
    downloaded = manager.download()
    downloaded.signature_path.write_bytes(base64.b64encode(publisher.sign(b"not the checksums")) + b"\n")
    with pytest.raises(SignatureError):
        manager.install(confirm=True)


def test_tampered_package_is_rejected(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    manager.check(force=True)
    downloaded = manager.download()
    downloaded.package_path.write_bytes(downloaded.package_path.read_bytes() + b"tamper")
    with pytest.raises(SignatureError):
        manager.install(confirm=True)


def test_download_failure_does_not_install(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    bundle.github.block.add("instatrace-v8.0.1.tar.gz")
    manager = make_manager(root, bundle)
    manager.check(force=True)
    with pytest.raises(NetworkError):
        manager.download()
    assert (root / "VERSION").read_text().strip() == "8.0.0"


def test_health_failure_triggers_automatic_rollback(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)

    def broken_health(_staged: Path) -> None:
        raise RuntimeError("staged application is broken")

    manager = make_manager(root, bundle, health_checker=broken_health)
    manager.check(force=True)
    manager.download()
    with pytest.raises(InstallError):
        manager.install(confirm=True)
    assert (root / "VERSION").read_text().strip() == "8.0.0"
    assert (root / "instatrace" / "cli.py").read_text() == "VALUE = 'old'\n"
    assert (root / "results" / "alice" / "profile_links.txt").is_file()


def test_archive_traversal_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "evil.tar.gz"
    with tarfile.open(archive, "w:gz") as handle:
        data = b"bad"
        info = tarfile.TarInfo("../escaped.txt")
        info.size = len(data)
        handle.addfile(info, io.BytesIO(data))
    with pytest.raises(ArchiveError):
        extract_archive(archive, tmp_path / "extract", expected_version="8.0.1")
    assert not (tmp_path / "escaped.txt").exists()


def test_staged_layout_validation_has_no_database_dependency(tmp_path: Path) -> None:
    root = tmp_path / "stage"
    (root / "instatrace").mkdir(parents=True)
    (root / "updater").mkdir()
    (root / "VERSION").write_text("8.0.1\n", encoding="utf-8")
    (root / "instatrace" / "__init__.py").write_text("", encoding="utf-8")
    (root / "instatrace" / "cli.py").write_text("", encoding="utf-8")
    (root / "updater" / "__init__.py").write_text("", encoding="utf-8")
    assert run_in_staged_code(root, None)["database"] == "not used"
    (root / "instatrace" / "cli.py").unlink()
    with pytest.raises(MigrationError, match="incomplete"):
        run_in_staged_code(root, None)


def test_install_requires_explicit_confirmation(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    manager.check(force=True)
    manager.download()
    with pytest.raises(UpdateError, match="confirmation"):
        manager.install(confirm=False)
    assert (root / "VERSION").read_text().strip() == "8.0.0"
