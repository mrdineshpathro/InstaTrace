"""Offline tests for the v7 secure self-update system.

All HTTP is served by ``httpx.MockTransport``; packages are generated locally
and signed with an ephemeral Ed25519 key.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sqlite3
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from instatrace.config import load_config
from instatrace.web.app import create_app
from updater import (
    InstallError,
    ReleaseError,
    UpdateError,
    UpdateLockedError,
    UpdateManager,
    UpdateSettings,
)
from updater.checker import Release, ReleaseAsset, Version
from updater.downloader import DownloadedRelease
from updater.errors import ArchiveError, NetworkError, SignatureError
from updater.installer import InstallOptions
from updater.verifier import extract_archive

REPO = "mrdineshpathro/InstaTrace"
REPOSITORY = f"https://github.com/{REPO}"
KEY_ID = "test-publisher-key"
PACKAGE = "instatrace-v7.0.1.tar.gz"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeGitHub:
    """Serve a release list and release assets without network access."""

    def __init__(self, releases: list[dict], assets: dict[str, bytes], *, block: set[str] | None = None) -> None:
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
            body = self.assets[name]
            return httpx.Response(200, content=body, headers={"content-length": str(len(body))})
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
    version: str = "7.0.1",
    package_mode: str = "good",
    key_id: str = KEY_ID,
    body: str = "Release notes\n\n```bash\nrm -rf /\n```\n",
) -> Bundle:
    root = tmp_path / f"stage-{version}-{package_mode}"
    package_root = root / f"instatrace-v{version}"
    package_root.mkdir(parents=True)
    (package_root / "VERSION").write_text(version + "\n", encoding="utf-8")
    (package_root / "pyproject.toml").write_text("[project]\nname='instatrace'\n", encoding="utf-8")
    (package_root / "instatrace").mkdir()
    (package_root / "instatrace" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (package_root / "updater").mkdir()
    (package_root / "updater" / "__init__.py").write_text("", encoding="utf-8")
    (package_root / "modules").mkdir()
    (package_root / "modules" / "example.py").write_text("PLUGIN = True\n", encoding="utf-8")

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
        "schema_version": 2,
        "version": version,
        "tag": f"v{version}",
        "prerelease": Version.parse(version).is_prerelease,
        "min_python": "3.10",
        "platforms": ["any"],
        "signing_key_id": key_id,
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
        "body": body,
        "assets": release_assets,
    }
    release = Release(
        version=Version.parse(version),
        tag_name=f"v{version}",
        name=payload["name"],
        notes=body,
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


def make_root(tmp_path: Path, version: str = "7.0.0") -> Path:
    root = tmp_path / "install"
    (root / "instatrace").mkdir(parents=True)
    (root / "updater").mkdir()
    (root / "modules").mkdir()
    (root / "results").mkdir()
    (root / "database").mkdir()
    (root / "config").mkdir()
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\nname='instatrace'\n", encoding="utf-8")
    (root / "instatrace" / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (root / "updater" / "__init__.py").write_text("", encoding="utf-8")
    (root / "modules" / "local-plugin.py").write_text("LOCAL = True\n", encoding="utf-8")
    (root / "results" / "keep.txt").write_text("evidence must survive\n", encoding="utf-8")
    (root / "config" / "config.toml").write_text('[api_keys]\nserpapi = "sentinel-key"\n', encoding="utf-8")
    with sqlite3.connect(root / "database" / "instatrace.db") as database:
        database.execute("CREATE TABLE marker (value TEXT)")
        database.execute("INSERT INTO marker VALUES ('scan-data-preserved')")
    return root


def make_manager(root: Path, bundle: Bundle, **kwargs) -> UpdateManager:
    settings = kwargs.pop("settings", UpdateSettings(repository=REPOSITORY, auto_check=True))
    return UpdateManager(
        root,
        transport=httpx.MockTransport(bundle.github.handler),
        settings=settings,
        database_path=root / "database" / "instatrace.db",
        config_path=root / "config" / "config.toml",
        dependency_installer=kwargs.pop("dependency_installer", lambda _staged: None),
        migration_runner=kwargs.pop("migration_runner", lambda _staged, _db: {"ok": True}),
        health_checker=kwargs.pop("health_checker", lambda _staged: None),
        restore_validator=kwargs.pop("restore_validator", lambda: None),
        **kwargs,
    )


# ------------------------------------------------------------------ settings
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


def test_channel_selection_and_rate_limit(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    stable = make_bundle(tmp_path, publisher, version="7.0.1")
    beta = make_bundle(tmp_path, publisher, version="7.1.0-beta.1")
    github = FakeGitHub([beta.github.releases[0], stable.github.releases[0]], {})
    manager = UpdateManager(
        root,
        transport=httpx.MockTransport(github.handler),
        settings=UpdateSettings(repository=REPOSITORY, channel="stable"),
    )
    stable_result = manager.check(force=True, channel="stable")
    assert stable_result["latest"] == "7.0.1"
    assert stable_result["update_available"] is True
    beta_result = manager.check(force=True, channel="beta")
    assert beta_result["latest"] == "7.1.0-beta.1"

    def limited(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "4102444800"})

    limited_root = make_root(tmp_path / "limited")
    limited_manager = UpdateManager(
        limited_root,
        transport=httpx.MockTransport(limited),
        settings=UpdateSettings(repository=REPOSITORY),
    )
    payload = limited_manager.check(force=True)
    assert "rate limit" in payload["error"].lower()
    assert payload["connectivity"] is True


# ---------------------------------------------------------------- happy path
def test_successful_update_preserves_data_and_rolls_back(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)

    checked = manager.check(force=True)
    assert checked["update_available"] is True
    assert checked["compatible"] is True
    assert checked["download_size"] == len(bundle.assets[PACKAGE])
    assert "rm -rf /" in checked["notes"]  # displayed as inert text

    downloaded = manager.download()
    assert downloaded.package_path.name == PACKAGE
    installed = manager.install(actor="pytest", confirm=True)
    assert installed.version == "7.0.1"
    assert installed.previous_version == "7.0.0"
    assert installed.backup is not None
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.1"
    assert manager.installer.restart_required() is True
    assert (root / "results" / "keep.txt").read_text(encoding="utf-8") == "evidence must survive\n"
    assert (root / "modules" / "local-plugin.py").is_file()
    with sqlite3.connect(root / "database" / "instatrace.db") as database:
        assert database.execute("SELECT value FROM marker").fetchone() == ("scan-data-preserved",)
    assert "sentinel-key" in (root / "config" / "config.toml").read_text(encoding="utf-8")

    rolled = manager.rollback(actor="pytest")
    assert rolled["from_version"] == "7.0.1"
    assert rolled["to_version"] == "7.0.0"
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"
    assert (root / "results" / "keep.txt").is_file()
    assert (root / "modules" / "local-plugin.py").is_file()


def test_auto_policy_does_not_install_by_default(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle, settings=UpdateSettings(repository=REPOSITORY, auto_check=True))
    result = manager.auto(actor="pytest")
    assert result["update_available"] is True
    assert result["installed"] is False
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"


# ------------------------------------------------------------------- security
def test_failed_download_leaves_installation_untouched(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    bundle.github.block = {PACKAGE}
    manager = make_manager(root, bundle)
    manager.check(force=True)
    with pytest.raises(NetworkError):
        manager.download()
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"
    assert manager._busy.locked() is False
    assert not manager.installer.restart_required()
    assert list((root / "updates" / "downloads").glob("*")) == []


def test_invalid_signature_is_rejected_before_activation(tmp_path: Path, publisher) -> None:
    wrong = Ed25519PrivateKey.generate()
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    manager.check(force=True)
    downloaded = manager.download()
    downloaded.signature_path.write_text(base64.b64encode(wrong.sign(b"wrong")).decode() + "\n", encoding="utf-8")
    with pytest.raises(SignatureError):
        manager.install(confirm=True)
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"
    assert not manager.installer.restart_required()
    assert manager.history.recent()[0]["event"] == "install_failed"
    assert manager.history.recent()[0]["status"] == "failed"


def test_corrupted_package_checksum_is_rejected(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    manager.check(force=True)
    downloaded = manager.download()
    downloaded.package_path.write_bytes(downloaded.package_path.read_bytes() + b"corruption")
    with pytest.raises(SignatureError, match="checksum mismatch"):
        manager.install(confirm=True)
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"


def test_archive_with_traversal_or_missing_files_is_rejected(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    make_bundle(tmp_path, publisher, package_mode="traversal")
    with pytest.raises(ArchiveError):
        extract_archive(
            tmp_path / "stage-7.0.1-traversal" / "instatrace-v7.0.1.tar.gz",
            tmp_path / "extract-a",
            expected_version="7.0.1",
        )
    make_bundle(tmp_path, publisher, version="7.0.2", package_mode="missing")
    with pytest.raises(ArchiveError):
        extract_archive(
            tmp_path / "stage-7.0.2-missing" / "instatrace-v7.0.2.tar.gz",
            tmp_path / "extract-b",
            expected_version="7.0.2",
        )
    assert not (tmp_path / "escaped.txt").exists()


def test_downgrade_and_reinstall_are_refused(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher, version="7.0.0")
    manager = make_manager(root, bundle)
    downloaded: DownloadedRelease = manager.downloader.download_release(bundle.release)
    manager._downloaded = downloaded
    with pytest.raises(UpdateError, match="Refusing a downgrade or reinstall"):
        manager.install(confirm=True)
    with pytest.raises(InstallError):
        manager.installer.install(downloaded, options=InstallOptions(auto_backup=False, auto_rollback=False))
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"


def test_concurrent_update_is_refused(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    manager._downloaded = manager.downloader.download_release(bundle.release)
    with manager.lock.held(action="pytest"):
        with pytest.raises(UpdateLockedError):
            manager.install(confirm=True)
    assert manager.lock.is_locked() is False


# ------------------------------------------------------- failure and recovery
def test_migration_failure_rolls_back_automatically(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)

    def fail(_staged: Path, _db: Path) -> dict:
        raise InstallError("simulated migration failure")

    manager = make_manager(root, bundle, migration_runner=fail)
    manager.check(force=True)
    manager.download()
    with pytest.raises(InstallError, match="migration failure"):
        manager.install(confirm=True)
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"
    assert manager.history.recent()[0]["event"] == "install_failed"
    assert manager.history.recent()[0]["status"] == "rolled_back"
    assert not manager.paths.journal.exists()
    assert not manager.installer.restart_required()
    with sqlite3.connect(root / "database" / "instatrace.db") as database:
        assert database.execute("SELECT value FROM marker").fetchone() == ("scan-data-preserved",)


def test_migration_failure_without_auto_rollback_is_reported(tmp_path: Path, publisher) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    settings = UpdateSettings(repository=REPOSITORY, auto_rollback=False)

    def fail(_staged: Path, _db: Path) -> dict:
        raise InstallError("simulated migration failure")

    manager = make_manager(root, bundle, settings=settings, migration_runner=fail)
    manager.check(force=True)
    manager.download()
    with pytest.raises(InstallError):
        manager.install(confirm=True)
    assert manager.history.recent()[0]["status"] == "failed"
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"


def test_interrupted_install_is_recovered(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    calls: list[Path] = []

    class Interrupt(BaseException):
        pass

    def health(path: Path) -> None:
        calls.append(path)
        if len(calls) == 2:
            raise Interrupt()

    manager = make_manager(root, bundle, health_checker=health)
    manager.check(force=True)
    manager.download()
    with pytest.raises(Interrupt):
        manager.install(confirm=True)
    assert manager.paths.journal.exists()
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.1"

    recovered = manager.recover_pending()
    assert recovered["recovered"] is True, recovered
    assert (root / "VERSION").read_text(encoding="utf-8").strip() == "7.0.0"
    assert not manager.paths.journal.exists()
    assert manager.history.recent()[0]["event"] == "recovered"
    with sqlite3.connect(root / "database" / "instatrace.db") as database:
        assert database.execute("SELECT value FROM marker").fetchone() == ("scan-data-preserved",)


# ---------------------------------------------------------------------- web
def test_web_update_center_and_confirmation_guards(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    config = load_config(root=tmp_path, overrides={"output_dir": tmp_path / "results", "database_path": tmp_path / "db.sqlite"})
    app = create_app(config, update_manager=manager, start_update_scheduler=False, recover_stale=False)
    with TestClient(app) as client:
        center = client.get("/api/updates/center")
        assert center.status_code == 200
        body = center.json()
        assert body["current"] == "7.0.0"
        assert body["settings"]["auto_install"] is False
        assert body["summary"]["current"] == "7.0.0"
        assert body["backups"] == []

        checked = client.post("/api/updates/check", json={})
        assert checked.status_code == 200, checked.text
        assert checked.json()["latest"] == "7.0.1"

        assert client.post("/api/updates/install", json={}).status_code == 409
        assert client.post("/api/updates/rollback", json={"confirm": False}).status_code == 409

        saved = client.put("/api/updates/settings", json={"notify": False, "channel": "beta", "auto_install": False})
        assert saved.status_code == 200, saved.text
        assert saved.json()["settings"]["channel"] == "beta"
        assert saved.json()["settings"]["notify"] is False
        assert saved.json()["settings"]["auto_install"] is False

        history = client.get("/api/updates/history")
        assert history.status_code == 200
        assert history.json()["history"] == []

        bootstrap = client.get("/api/bootstrap")
        assert bootstrap.status_code == 200
        assert bootstrap.json()["updates"]["current"] == "7.0.0"


def test_web_restart_requires_pending_marker(tmp_path: Path, publisher: Ed25519PrivateKey) -> None:
    root = make_root(tmp_path)
    bundle = make_bundle(tmp_path, publisher)
    manager = make_manager(root, bundle)
    config = load_config(root=tmp_path, overrides={"output_dir": tmp_path / "results", "database_path": tmp_path / "db.sqlite"})
    app = create_app(config, update_manager=manager, start_update_scheduler=False, recover_stale=False)
    with TestClient(app) as client:
        assert client.post("/api/updates/restart", json={"confirm": True}).status_code == 409
