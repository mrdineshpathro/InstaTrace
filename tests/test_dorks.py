from __future__ import annotations

import pytest

from instatrace.dorks import (
    ALL_MODULES,
    DORK_MODULES,
    DORK_TEMPLATES,
    OFFLINE_MODULES,
    build_dorks,
    dorks_as_text,
    expand_modules,
    render_queries,
)


def test_every_dork_module_has_templates() -> None:
    for module in DORK_MODULES:
        assert DORK_TEMPLATES.get(module), f"missing templates for {module}"
        for template in DORK_TEMPLATES[module]:
            assert "{username}" in template


def test_render_queries_replaces_username() -> None:
    pairs = render_queries("cyber_owl_demo", ["posts"])
    assert pairs
    for module, query in pairs:
        assert module == "posts"
        assert "cyber_owl_demo" in query
        assert "{username}" not in query
    queries = [query for _module, query in pairs]
    assert 'site:instagram.com/p/ "@cyber_owl_demo"' in queries


def test_render_queries_deduplicates() -> None:
    queries = [query for _module, query in render_queries("demo_user", ["all"])]
    assert len(queries) == len(set(queries))


@pytest.mark.parametrize(
    "modules,expected",
    [
        (None, list(DORK_MODULES)),
        (["dorks"], list(DORK_MODULES)),
        (["posts"], ["posts"]),
        (["posts,reels"], ["posts", "reels"]),
        (["urls", "liked"], ["liked", "urls"]),
    ],
)
def test_expand_modules(modules, expected) -> None:
    assert expand_modules(modules) == expected


def test_expand_modules_all_includes_offline() -> None:
    result = expand_modules(["all"])
    assert set(DORK_MODULES).issubset(result)
    assert set(OFFLINE_MODULES).issubset(result)


def test_expand_modules_unknown_raises() -> None:
    with pytest.raises(ValueError, match="Unknown module"):
        expand_modules(["nonsense"])


def test_expand_modules_accepts_plugins() -> None:
    assert expand_modules(["reddit_mentions"], extra=["reddit_mentions"]) == ["reddit_mentions"]
    assert "reddit_mentions" in expand_modules(["all"], extra=["reddit_mentions"])


def test_build_dorks_with_engines(config) -> None:
    dork_set = build_dorks("demo_user", ["posts"], ["duckduckgo", "bing"], config)
    assert len(dork_set) == len(DORK_TEMPLATES["posts"]) * 2
    assert all(dork.url.startswith("https://") for dork in dork_set.dorks)
    assert {dork.engine for dork in dork_set.dorks} == {"duckduckgo", "bing"}
    assert len(dork_set.queries()) == len(DORK_TEMPLATES["posts"])


def test_build_dorks_manual_and_unknown_engine(config) -> None:
    dork_set = build_dorks("demo_user", ["reels"], ["manual", "nonexistent"], config)
    assert dork_set.dorks
    assert all(dork.url for dork in dork_set.dorks)


def test_dorks_as_text_contains_queries_and_urls() -> None:
    dork_set = build_dorks("demo_user", ["profile", "mentions"], ["bing"], config=None)
    dork_set.dorks[0].url = "https://www.bing.com/search?q=test"
    text = dorks_as_text(dork_set)
    assert "# InstaTrace dorks for @demo_user" in text
    assert "site:instagram.com" in text
    assert "https://www.bing.com/search?q=test" in text
    assert "## profile" in text


def test_all_modules_contains_expected() -> None:
    assert "all" in ALL_MODULES
    assert "profile" in ALL_MODULES
    assert "liked" in ALL_MODULES
