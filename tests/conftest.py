"""Shared pytest fixtures for InstaTrace."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote_plus

import httpx
import pytest

from instatrace.config import load_config
from instatrace.database import Database
from instatrace.models import ProfileInfo, SearchHit
from instatrace.search.base import SearchProvider, SearchResult, register_provider

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture_path(name: str) -> Path:
    return FIXTURES / name


def load_fixture(name: str) -> str:
    return fixture_path(name).read_text(encoding="utf-8")


def load_json_fixture(name: str) -> dict:
    return json.loads(load_fixture(name))


@pytest.fixture()
def config(tmp_path: Path):
    return load_config(
        root=tmp_path,
        overrides={
            "output_dir": tmp_path / "results",
            "database_path": tmp_path / "database" / "instatrace.db",
        },
    )


@pytest.fixture()
def db(config):
    database = Database(config.database())
    database.connect()
    try:
        yield database
    finally:
        database.close()


def make_handler(*, status: int = 200, body: str = "", json_body: object = None, headers=None):
    """Build an httpx MockTransport handler returning a canned response."""

    def handler(request: httpx.Request) -> httpx.Response:
        if json_body is not None:
            return httpx.Response(status, json=json_body, headers=headers or {})
        return httpx.Response(status, text=body, headers=headers or {})

    return handler


@pytest.fixture()
def mock_client_factory():
    clients: list[httpx.AsyncClient] = []

    def factory(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        clients.append(client)
        return client

    yield factory
    # Clients are closed by the code under test; nothing else to clean up here.


class FakeProvider(SearchProvider):
    """Deterministic provider used by scanner tests (no network)."""

    name = "fake"
    display_name = "Fake provider"

    instances: list[FakeProvider] = []
    hit_factory: Callable[[str], list[SearchHit]] = staticmethod(lambda query: [])
    status = "ok"
    error = ""

    def __init__(self, config) -> None:
        super().__init__(config)
        self.calls: list[str] = []
        FakeProvider.instances.append(self)

    def dork_url(self, query: str) -> str:
        return f"https://search.invalid/?q={quote_plus(query)}"

    async def search(self, client, query, limit=20, rate_limiter=None) -> SearchResult:
        self.calls.append(query)
        if FakeProvider.status != "ok":
            return self.make_result(query, status=FakeProvider.status, error=FakeProvider.error)
        hits = FakeProvider.hit_factory(query)[:limit]
        return self.make_result(query, hits=hits, status="ok")


register_provider(FakeProvider)


@pytest.fixture()
def fake_provider():
    FakeProvider.instances.clear()
    FakeProvider.calls = []
    FakeProvider.status = "ok"
    FakeProvider.error = ""
    FakeProvider.hit_factory = staticmethod(lambda query: [])

    def configure(hits: list[SearchHit] | Callable[[str], list[SearchHit]], status: str = "ok", error: str = ""):
        FakeProvider.status = status
        FakeProvider.error = error
        if callable(hits):
            FakeProvider.hit_factory = staticmethod(hits)
        else:
            FakeProvider.hit_factory = staticmethod(lambda query: list(hits))

    yield FakeProvider, configure
    FakeProvider.instances.clear()
    FakeProvider.hit_factory = staticmethod(lambda query: [])


@pytest.fixture()
def fake_profile(monkeypatch):
    """Replace the profile fetch with a deterministic public profile."""
    profile = ProfileInfo(
        username="cyber_owl_demo",
        url="https://www.instagram.com/cyber_owl_demo/",
        status="ok",
        full_name="Cyber Owl Demo",
        biography="Fictional OSINT educator.",
        follower_count=1234,
        following_count=56,
        post_count=78,
        external_links=["https://example.org/owl"],
        source="test fixture",
    )

    async def _fetch(client, username, config, rate_limiter=None):
        return profile

    monkeypatch.setattr("instatrace.modules.profile_module.fetch_profile", _fetch)
    return profile


@pytest.fixture()
def fake_client(monkeypatch):
    """Patch scanner.build_client with a MockTransport-backed client."""

    def install(handler: Callable[[httpx.Request], httpx.Response] | None = None):
        def default_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html><body>ok</body></html>")

        transport = httpx.MockTransport(handler or default_handler)
        original_build = httpx.AsyncClient

        def build(settings):
            return original_build(transport=transport)

        monkeypatch.setattr("instatrace.scanner.build_client", build)
        return transport

    return install
