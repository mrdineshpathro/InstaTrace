"""Tests for the v2 FastAPI dashboard, API and WebSocket layer.

Everything here runs offline: search providers are faked, the profile fetch is
replaced and update checks are monkeypatched.  No request leaves the process.
"""

from __future__ import annotations

import asyncio
import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from instatrace import __version__
from instatrace.control import ScanCancelled
from instatrace.models import SearchHit
from instatrace.web.app import create_app, dashboard_url
from instatrace.web.manager import ScanManager
from instatrace.web.settings import WebSettings

from .conftest import fixture_path

QUICK = {"depth": "quick", "formats": ["html", "csv", "json"]}


def hits_for(query: str) -> list[SearchHit]:
    """Deterministic public hits, including intentional duplicates."""
    return [
        SearchHit(
            title="Post by @cyber_owl_demo",
            url="https://www.instagram.com/p/POST0001/",
            snippet="Public post about OSINT.",
            engine="fake",
            query=query,
        ),
        SearchHit(
            title="Reel by @cyber_owl_demo",
            url="https://www.instagram.com/reel/REEL0001/",
            snippet="Public Reel about OSINT.",
            engine="fake",
            query=query,
        ),
        SearchHit(
            title="External write-up mentioning @cyber_owl_demo",
            url="https://example.org/mentions",
            snippet="Interview with cyber_owl_demo.",
            engine="fake",
            query=query,
        ),
        # Duplicate URL from a second query/source.
        SearchHit(
            title="Same public post, different source",
            url="https://www.instagram.com/p/POST0001/?utm_source=duplicate",
            snippet="Duplicate reference.",
            engine="fake",
            query=query,
        ),
    ]


def wait_job(client: TestClient, job_id: str, *, terminal: bool = True, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()["job"]
        if (not terminal and last["state"] in {"running", "paused"}) or (
            terminal and last["state"] in {"completed", "partial", "failed", "cancelled", "interrupted"}
        ):
            return last
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not settle: {last}")


@pytest.fixture()
def web(config):
    manager = ScanManager(config)
    settings = WebSettings(host="127.0.0.1", port=8080)
    app = create_app(config, manager=manager, web_settings=settings, recover_stale=False)
    with TestClient(app) as client:
        yield client, app, manager


@pytest.fixture()
def secure_web(config):
    manager = ScanManager(config)
    settings = WebSettings(host="0.0.0.0", port=8080, token="correct-horse-battery-staple")
    app = create_app(config, manager=manager, web_settings=settings, recover_stale=False)
    with TestClient(app) as client:
        yield client, app, manager


# ----------------------------------------------------------------- dashboard
def test_dashboard_shell_and_assets(web) -> None:
    client, app, _manager = web
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert "INSTATRACE" in html
    assert __version__ in html
    assert "/static/app.js" in html
    assert "/static/app.css" in html
    assert "/static/favicon.svg" in html
    # The CSP forbids inline script; every script must be an external file.
    assert "<script>" not in html.lower()
    assert "onclick=" not in html.lower()
    csp = response.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-frame-options"] == "DENY"

    for path, content_type in (
        ("/static/app.js", "javascript"),
        ("/static/app.css", "text/css"),
        ("/static/favicon.svg", "image/svg+xml"),
    ):
        asset = client.get(path)
        assert asset.status_code == 200, path
        assert content_type in asset.headers["content-type"]
    assert client.get("/favicon.ico", follow_redirects=False).status_code == 307
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/api/docs").status_code == 200


def test_bootstrap_version_system_and_catalogues(web) -> None:
    client, _app, _manager = web
    boot = client.get("/api/bootstrap").json()
    assert boot["app"]["version"] == __version__
    assert boot["auth"]["required"] is False
    assert {item["name"] for item in boot["providers"]} >= {"manual", "duckduckgo", "google"}
    names = {item["name"] for item in boot["modules"]}
    assert {"profile", "posts", "reels", "mentions", "comments"}.issubset(names)
    assert "defaults" in boot and "scans" in boot and "jobs" in boot
    assert "cpu" in boot["system"] and "memory" in boot["system"]

    version = client.get("/api/version").json()
    assert version["version"] == __version__
    assert version["app"]
    assert version["developer"]
    assert version["features"]
    assert version["database"]["schema_version"] >= 1

    system = client.get("/api/system").json()
    assert {"cpu", "memory", "process", "disk", "host", "timestamp"}.issubset(system)

    providers = client.get("/api/providers").json()
    assert "manual" in providers["known"]
    modules = client.get("/api/modules").json()
    assert modules["defaults"] == ["profile", "posts", "reels", "mentions", "comments"]

    dorks = client.get(
        "/api/dorks",
        params={"username": "cyber_owl_demo", "modules": ["posts"], "engines": ["duckduckgo"]},
    ).json()
    assert dorks["username"] == "cyber_owl_demo"
    assert dorks["count"] > 0
    assert "grouped" in dorks and "text" in dorks


def test_auth_status_and_update_check(web, monkeypatch) -> None:
    client, _app, _manager = web

    async def fake_check(force: bool = False, **_kwargs) -> dict:
        return {
            "current": __version__,
            "latest": "9.9.9",
            "update_available": True,
            "release_url": "https://example.org/release",
            "force": force,
            "notes": "test release",
            "error": "",
        }

    monkeypatch.setattr("instatrace.web.api.check_for_updates", fake_check)
    response = client.get("/api/updates/check", params={"force": "true"}).json()
    assert response["latest"] == "9.9.9"
    assert response["update_available"] is True
    assert response["force"] is True
    auth = client.get("/api/auth/status").json()
    assert auth == {"auth_required": False, "authenticated": True}


# --------------------------------------------------------------------- scans
def test_full_scan_results_exports_and_history(web, fake_provider, fake_profile, fake_client) -> None:
    client, _app, _manager = web
    _provider, configure = fake_provider
    configure(hits_for)
    fake_client()

    started = client.post(
        "/api/scans",
        json={
            "username": "@cyber_owl_demo",
            "modules": ["profile", "posts", "reels", "mentions"],
            "engines": ["fake"],
            **QUICK,
        },
    )
    assert started.status_code == 200, started.text
    job = started.json()["job"]
    assert job["job_id"]
    assert job["state"] in {"queued", "running"}

    final = wait_job(client, job["job_id"])
    assert final["state"] == "completed", final
    scan_id = final["scan_id"]
    assert isinstance(scan_id, int) and scan_id > 0

    detail = client.get(f"/api/scans/{scan_id}").json()
    assert detail["scan"]["username"] == "cyber_owl_demo"
    assert detail["summary"]["urls_total"] > 0
    assert detail["profile"]["username"] == "cyber_owl_demo"
    assert detail["queries"]
    assert detail["files"] and all(item["url"].startswith("/api/scans/") for item in detail["files"])

    results = client.get(f"/api/scans/{scan_id}/results").json()
    assert results["total"] > 0
    assert results["records"] >= results["unique_urls"]
    assert results["duplicates_merged"] > 0
    assert results["facets"]["categories"]
    item = results["items"][0]
    assert item["url"].startswith("https://")
    assert "verification" in item and "sources" in item

    search = client.get(f"/api/scans/{scan_id}/results", params={"q": "POST0001"}).json()
    assert search["total"] >= 1
    assert all("POST0001" in row["url"] or any("POST0001" in source.get("source_url", "") for source in row["sources"]) for row in search["items"])
    confirmed = client.get(f"/api/scans/{scan_id}/results", params={"verification": "confirmed"}).json()
    assert confirmed["total"] >= 1
    assert all(row["verification"] == "confirmed" for row in confirmed["items"])
    by_confidence = client.get(
        f"/api/scans/{scan_id}/results", params={"sort": "confidence", "direction": "asc"}
    ).json()
    scores = [row["confidence"] for row in by_confidence["items"]]
    assert scores == sorted(scores)
    paged = client.get(f"/api/scans/{scan_id}/results", params={"page": 1, "page_size": 1}).json()
    assert len(paged["items"]) == 1
    assert paged["pages"] >= 1

    history = client.get("/api/scans").json()
    assert any(row["id"] == scan_id for row in history["scans"])
    brief = next(row for row in history["scans"] if row["id"] == scan_id)
    assert brief["status"] == "completed"
    assert brief["urls_total"] == detail["summary"]["urls_total"]

    queries = client.get(f"/api/scans/{scan_id}/queries").json()
    assert queries["queries"]
    comments = client.get(f"/api/scans/{scan_id}/comments").json()
    assert "public_comments" in comments and "imports" in comments

    for fmt in ("html", "json", "csv", "txt"):
        exported = client.get(f"/api/scans/{scan_id}/export/{fmt}")
        assert exported.status_code == 200, (fmt, exported.text)
        assert "attachment" in exported.headers["content-disposition"]
        assert exported.content
    assert client.get(f"/api/scans/{scan_id}/export/yaml").status_code == 422

    files = client.get(f"/api/scans/{scan_id}/files").json()["files"]
    assert files
    html_file = next((item for item in files if item["name"].endswith(".html")), None)
    assert html_file is not None
    downloaded = client.get(html_file["url"])
    assert downloaded.status_code == 200
    assert "text/html" in downloaded.headers["content-type"]
    assert "attachment" in downloaded.headers["content-disposition"]

    bundle = client.get(f"/api/scans/{scan_id}/bundle")
    assert bundle.status_code == 200
    assert bundle.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        names = archive.namelist()
        assert any(name.endswith("report.html") for name in names)
        assert any(name.endswith("export.json") for name in names)

    assert client.get("/api/scans/999999").status_code == 404
    assert client.get("/api/scans/999999/export/json").status_code == 404


class ControlledScanner:
    """Scanner double that blocks until paused/resumed/cancelled."""

    instances: list[ControlledScanner] = []

    def __init__(self, config, db=None, emit=None, control=None) -> None:
        self.control = control
        self.emit = emit or (lambda *args, **kwargs: None)
        ControlledScanner.instances.append(self)

    async def run(self, options):
        self.emit("started", "Test scan started", {"modules": list(options.modules), "total_queries": 5})
        for index in range(200):
            await self.control.checkpoint()
            await asyncio.sleep(0.02)
            self.emit("progress", f"Step {index}", {"progress": {"percent": index / 4, "queries_done": index}})
        raise ScanCancelled("finished")


def test_scan_control_and_websocket(web, monkeypatch) -> None:
    client, _app, _manager = web
    ControlledScanner.instances.clear()
    monkeypatch.setattr("instatrace.web.manager.Scanner", ControlledScanner)

    started = client.post(
        "/api/scans",
        json={"username": "control_demo", "modules": ["profile"], "engines": ["manual"], **QUICK},
    )
    assert started.status_code == 200, started.text
    job_id = started.json()["job"]["job_id"]

    duplicate = client.post(
        "/api/scans",
        json={"username": "control_demo", "modules": ["profile"], "engines": ["manual"], **QUICK},
    )
    assert duplicate.status_code == 409

    running = wait_job(client, job_id, terminal=False)
    assert running["state"] in {"running", "queued"}

    with client.websocket_connect(f"/api/ws/jobs/{job_id}") as socket:
        snapshot = socket.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["job"]["job_id"] == job_id
        assert "events" in snapshot

    paused = client.post(f"/api/jobs/{job_id}/pause")
    assert paused.status_code == 200, paused.text
    assert paused.json()["job"]["state"] == "paused"
    assert paused.json()["paused"] is True

    resumed = client.post(f"/api/jobs/{job_id}/resume")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["job"]["state"] == "running"

    cancelled = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    final = wait_job(client, job_id)
    assert final["state"] == "cancelled"

    events = client.get(f"/api/jobs/{job_id}/events").json()
    assert events["events"]
    assert any(event["type"] in {"started", "state", "progress"} for event in events["events"])
    assert client.get("/api/jobs/does-not-exist").status_code == 404


def test_scan_validation_errors(web) -> None:
    client, _app, _manager = web
    assert client.post("/api/scans", json={"username": "bad name!", "modules": ["profile"]}).status_code == 422
    assert client.post("/api/scans", json={"username": "ok_user", "engines": ["nope"]}).status_code == 422
    assert client.post("/api/scans", json={"username": "ok_user", "depth": "impossible"}).status_code == 422
    assert client.post("/api/scans", json={"username": "ok_user", "formats": ["pdf"]}).status_code == 422


# -------------------------------------------------------------------- imports
def test_authorized_import_creates_scan_and_comment_records(web) -> None:
    client, _app, _manager = web
    payload = fixture_path("liked_posts.json").read_bytes()
    response = client.post(
        "/api/imports",
        files={"file": ("liked_posts.json", payload, "application/json")},
        data={"username": "cyber_owl_demo", "kind": "likes"},
    )
    assert response.status_code == 200, response.text
    result = response.json()["import"]
    assert result["scan_id"] > 0
    assert result["added_urls"] >= 1
    assert result["created_scan"] is True

    history = client.get("/api/scans", params={"username": "cyber_owl_demo"}).json()
    assert any(row["id"] == result["scan_id"] for row in history["scans"])
    detail = client.get(f"/api/scans/{result['scan_id']}").json()
    assert detail["scan"]["username"] == "cyber_owl_demo"

    bad = client.post(
        "/api/imports",
        files={"file": ("payload.exe", b"not an export", "application/octet-stream")},
        data={"username": "cyber_owl_demo"},
    )
    assert bad.status_code == 422


# ------------------------------------------------------------------- settings
def test_settings_read_write_and_validation(web) -> None:
    client, _app, _manager = web
    settings = client.get("/api/settings").json()
    assert settings["general"]["rate_limit"] > 0
    assert settings["paths"]["config"]
    assert "web" in settings and "configured_keys" in settings

    updated = client.put(
        "/api/settings",
        json={
            "general": {"rate_limit": 2.5, "concurrency": 3, "verify_tls": True},
            "search": {"providers": ["duckduckgo", "manual"], "default_depth": "deep"},
            "api_keys": {"brave_api_key": "test-key-not-real"},
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["restart_required"] is False
    assert "general.rate_limit" in body["changed"]
    assert body["settings"]["general"]["rate_limit"] == 2.5
    assert body["settings"]["search"]["default_depth"] == "deep"
    assert body["settings"]["configured_keys"]["brave_api_key"] is True

    reread = client.get("/api/settings").json()
    assert reread["general"]["concurrency"] == 3
    assert reread["search"]["providers"] == ["duckduckgo", "manual"]
    assert reread["api_keys"]["brave_api_key"] != "test-key-not-real"
    assert reread["configured_keys"]["brave_api_key"] is True

    assert client.put("/api/settings", json={"search": {"providers": ["unknown"]}}).status_code == 422
    assert client.put("/api/settings", json={"search": {"providers": []}}).status_code == 422
    assert client.put("/api/settings", json={"general": {"rate_limit": 99}}).status_code == 422


def test_settings_token_change_enables_auth(config) -> None:
    manager = ScanManager(config)
    settings = WebSettings(host="127.0.0.1", port=8080)
    app = create_app(config, manager=manager, web_settings=settings, recover_stale=False)
    with TestClient(app) as client:
        assert client.get("/api/bootstrap").status_code == 200
        changed = client.put("/api/settings", json={"web": {"token": "new-token"}})
        assert changed.status_code == 200
        assert changed.json()["restart_required"] is True
        denied = client.get("/api/bootstrap")
        assert denied.status_code == 401
        allowed = client.get("/api/bootstrap", headers={"Authorization": "Bearer new-token"})
        assert allowed.status_code == 200


# ---------------------------------------------------------------------- auth
def test_token_authentication_login_and_headers(secure_web) -> None:
    client, _app, _manager = secure_web
    anonymous_api = client.get("/api/bootstrap")
    assert anonymous_api.status_code == 401
    assert anonymous_api.json()["auth_required"] is True

    page = client.get("/", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"].startswith("/login")

    login = client.get("/login")
    assert login.status_code == 200
    assert "Access token" in login.text

    wrong = client.post("/login", data={"token": "wrong", "next": "/"})
    assert wrong.status_code == 401
    assert "Invalid access token" in wrong.text

    good = client.post(
        "/login",
        data={"token": "correct-horse-battery-staple", "next": "/"},
        follow_redirects=False,
    )
    assert good.status_code == 303
    assert good.headers["location"] == "/"
    assert client.get("/api/bootstrap").status_code == 200

    client.cookies.clear()
    assert client.get("/api/bootstrap").status_code == 401
    bearer = client.get(
        "/api/bootstrap",
        headers={"Authorization": "Bearer correct-horse-battery-staple"},
    )
    assert bearer.status_code == 200
    header = client.get(
        "/api/bootstrap",
        headers={"X-InstaTrace-Token": "correct-horse-battery-staple"},
    )
    assert header.status_code == 200
    query = client.get("/api/bootstrap", params={"token": "correct-horse-battery-staple"})
    assert query.status_code == 200


def test_websocket_authentication(secure_web) -> None:
    client, app, _manager = secure_web
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with client.websocket_connect("/api/ws/jobs/unknown"):
            pass
    assert excinfo.value.code == 4401

    with pytest.raises(WebSocketDisconnect) as unknown:
        with client.websocket_connect(
            "/api/ws/jobs/unknown?token=correct-horse-battery-staple"
        ):
            pass
    assert unknown.value.code == 4404


# ---------------------------------------------------------------------- misc
def test_update_check_without_network(web, monkeypatch) -> None:
    client, _app, _manager = web

    async def offline(*, force: bool = False, **_kwargs) -> dict:
        return {
            "current": __version__,
            "latest": __version__,
            "update_available": False,
            "release_url": "https://github.com/mrdineshpathro/InstaTrace/releases",
            "notes": "",
            "error": "Update check failed: ConnectError",
        }

    monkeypatch.setattr("instatrace.web.api.check_for_updates", offline)
    payload = client.get("/api/updates/check").json()
    assert payload["update_available"] is False
    assert "ConnectError" in payload["error"]


def test_web_settings_loopback_and_remote_token(config) -> None:
    local = WebSettings.load(config, host="127.0.0.1", port=8080)
    assert local.loopback is True
    assert local.auth_required is False
    assert local.local_url == "http://127.0.0.1:8080"
    assert dashboard_url("127.0.0.1", 8080) == "http://127.0.0.1:8080"
    assert dashboard_url("::1", 8080) == "http://[::1]:8080"

    remote = WebSettings.load(config, host="0.0.0.0", port=9000, token="")
    assert remote.loopback is False
    assert remote.auth_required is False
    token, generated = remote.ensure_remote_token()
    assert generated is True
    assert len(token) >= 24
    assert remote.auth_required is True
    again, generated_again = remote.ensure_remote_token()
    assert again == token
    assert generated_again is False


def test_export_helpers_do_not_leak_artifacts(web) -> None:
    client, _app, _manager = web
    # No scan exists yet in this fixture's database.
    assert client.get("/api/scans/1/download/report.html").status_code == 404
    assert client.get("/api/scans/1/bundle").status_code == 404
    assert client.get("/api/scans/1/files").status_code == 404
