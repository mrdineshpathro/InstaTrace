from __future__ import annotations

import httpx

from instatrace.profile import (
    fetch_profile,
    parse_count,
    parse_profile_api,
    parse_profile_html,
    profile_is_relevant,
    profile_links,
)

from .conftest import load_fixture, load_json_fixture


def test_parse_profile_api() -> None:
    payload = load_json_fixture("profile_api.json")
    profile = parse_profile_api(payload, "cyber_owl_demo")
    assert profile is not None
    assert profile.username == "cyber_owl_demo"
    assert profile.full_name == "Cyber Owl Demo"
    assert profile.status == "ok"
    assert profile.follower_count == 1234
    assert profile.following_count == 56
    assert profile.post_count == 78
    assert profile.is_business
    assert profile.business_category == "Education"
    assert profile.contact_email == "demo@example.invalid"
    assert "https://example.org/owl" in profile.external_links
    assert profile.profile_pic_url.endswith("pic.jpg")


def test_parse_profile_api_rejects_other_user() -> None:
    payload = load_json_fixture("profile_api.json")
    assert parse_profile_api(payload, "someone_else") is None
    assert parse_profile_api({}, "cyber_owl_demo") is None
    assert parse_profile_api({"data": {"user": {}}}, "cyber_owl_demo") is None
    assert parse_profile_api(None, "cyber_owl_demo") is None


def test_parse_profile_api_private() -> None:
    payload = {
        "data": {
            "user": {
                "username": "private_demo",
                "is_private": True,
                "biography": "",
            }
        }
    }
    profile = parse_profile_api(payload, "private_demo")
    assert profile is not None
    assert profile.status == "private"
    assert "private" in profile.notes.lower()


def test_parse_profile_html() -> None:
    profile = parse_profile_html(load_fixture("profile.html"), "cyber_owl_demo")
    assert profile.status == "ok"
    assert profile.follower_count == 1234
    assert profile.following_count == 56
    assert profile.post_count == 78
    assert "Cyber Owl Demo" in profile.full_name
    assert profile.external_url.startswith("https://example.org/owl")
    assert profile.source == "public profile HTML page"


def test_parse_profile_html_private_and_missing() -> None:
    private = parse_profile_html(load_fixture("profile_private.html"), "x")
    assert private.status == "private"
    missing = parse_profile_html(load_fixture("profile_missing.html"), "x")
    assert missing.status == "not_found"


def test_parse_profile_html_unknown() -> None:
    profile = parse_profile_html("<html><body>hello</body></html>", "x")
    assert profile.status in {"unknown", "login_wall"}
    assert profile.notes


def test_parse_count() -> None:
    assert parse_count("1,234") == 1234
    assert parse_count("1.2K") == 1200
    assert parse_count("3M") == 3_000_000
    assert parse_count("2.5B") == 2_500_000_000
    assert parse_count("n/a") is None
    assert parse_count("") is None


async def test_fetch_profile_api_success(config) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "web_profile_info" in str(request.url)
        assert request.headers.get("x-ig-app-id")
        return httpx.Response(200, json=load_json_fixture("profile_api.json"))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with client:
        profile = await fetch_profile(client, "cyber_owl_demo", config)
    assert profile.status == "ok"
    assert profile.follower_count == 1234


async def test_fetch_profile_falls_back_to_html(config) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "web_profile_info" in str(request.url):
            return httpx.Response(500, text="server error")
        return httpx.Response(200, text=load_fixture("profile.html"))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with client:
        profile = await fetch_profile(client, "cyber_owl_demo", config)
    assert profile.status == "ok"
    assert profile.source == "public profile HTML page"


async def test_fetch_profile_404(config) -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(404, text="not found"))
    )
    async with client:
        profile = await fetch_profile(client, "ghost_account", config)
    assert profile.status == "not_found"


async def test_fetch_profile_login_wall(config) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "web_profile_info" in str(request.url):
            return httpx.Response(200, json={"data": {"user": None}})
        return httpx.Response(200, text="<html><body>Log in to continue</body></html>")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with client:
        profile = await fetch_profile(client, "cyber_owl_demo", config)
    assert profile.status == "login_wall"


def test_profile_links_and_relevance() -> None:
    profile = parse_profile_api(load_json_fixture("profile_api.json"), "cyber_owl_demo")
    assert profile is not None
    links = profile_links(profile, "cyber_owl_demo")
    assert "https://www.instagram.com/cyber_owl_demo/" in links
    assert any("/p/DEMObio02/" in link for link in links)
    assert profile_is_relevant(profile, "CYBER_OWL_DEMO")
    assert not profile_is_relevant(profile, "other")
