from __future__ import annotations

import pytest

from instatrace.dorks import DORK_TEMPLATES, MODULES, build_dorks, expand_modules, render_queries


def test_exact_module_order() -> None:
    assert MODULES == ("profile", "posts", "reels", "mentions", "comments")


def test_expand_all_and_csv() -> None:
    assert expand_modules("all") == list(MODULES)
    assert expand_modules("comments,profile") == ["profile", "comments"]
    with pytest.raises(ValueError):
        expand_modules("profile,private")


def test_every_query_contains_username_and_instagram_site() -> None:
    for templates in DORK_TEMPLATES.values():
        for query in templates:
            rendered = query.format(username="alice")
            assert "alice" in rendered
            assert "instagram.com" in rendered
            assert "http" not in rendered


def test_depth_selects_query_prefix() -> None:
    quick = render_queries("alice", "posts", "quick")
    standard = render_queries("alice", "posts", "standard")
    deep = render_queries("alice", "posts", "deep")
    assert len(quick) == 1
    assert len(standard) == 2
    assert len(deep) == 3
    assert standard[0] == quick[0]
    assert deep[:2] == standard


def test_build_dorks_shape() -> None:
    result = build_dorks("alice", "profile,reels", "quick")
    assert list(result) == ["profile", "reels"]
    assert all(len(queries) == 1 for queries in result.values())
    with pytest.raises(ValueError):
        render_queries("bad/name", "profile", "quick")
