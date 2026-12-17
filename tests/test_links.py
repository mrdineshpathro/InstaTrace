from __future__ import annotations

from pathlib import Path

import pytest

from instatrace.links import (
    ALL_FILE,
    CATEGORY_FILES,
    REQUIRED_FILES,
    LinkStore,
    canonicalize,
    extract_instagram_links,
    extract_instagram_urls,
    parse_instagram_url,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.instagram.com/alice/", "https://www.instagram.com/alice/"),
        ("https://instagram.com/Alice", "https://www.instagram.com/alice/"),
        ("instagram.com/alice/", "https://www.instagram.com/alice/"),
        ("https://www.instagram.com/alice/p/AbC123/", "https://www.instagram.com/p/AbC123/"),
        ("https://www.instagram.com/p/AbC123/?igsh=tracking&utm_source=x", "https://www.instagram.com/p/AbC123/"),
        ("https://www.instagram.com/alice/reels/AbC123/", "https://www.instagram.com/reel/AbC123/"),
        ("https://www.instagram.com/reel/AbC123", "https://www.instagram.com/reel/AbC123/"),
        ("https://www.instagram.com/alice/p/AbC123/#fragment", "https://www.instagram.com/p/AbC123/"),
    ],
)
def test_canonicalize_accepts_only_instagram_paths(raw: str, expected: str) -> None:
    assert canonicalize(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "https://evil.example.com/alice/",
        "https://m.instagram.com/alice/",
        "https://www.instagram.com/explore/tags/osint/",
        "https://www.instagram.com/accounts/login/",
        "https://www.instagram.com/alice/stories/123/",
        "https://www.instagram.com/alice/p/",
        "https://www.instagram.com/p/abc/",  # shortcode too short
        "https://www.instagram.com/alice/p/ABC123/extra/",
        "https://www.instagram.com/alice:443/",
        "ftp://instagram.com/alice/",
        "",
    ],
)
def test_canonicalize_rejects_unsafe_or_unsupported(raw: str) -> None:
    assert canonicalize(raw) is None


def test_owner_is_kept_for_classification_but_not_in_canonical_url() -> None:
    parsed = parse_instagram_url("https://www.instagram.com/Alice/p/AbC123/?igsh=x")
    assert parsed is not None
    assert parsed.kind == "post"
    assert parsed.owner == "alice"
    assert parsed.url == "https://www.instagram.com/p/AbC123/"


def test_extract_from_search_text_strips_tracking_and_duplicates() -> None:
    text = (
        "Profile https://www.instagram.com/alice/ and "
        "post https://www.instagram.com/alice/p/AAA111/?igsh=x "
        "and same https://www.instagram.com/p/AAA111/ "
        "and evil https://notinstagram.example/p/BBB222/"
    )
    assert extract_instagram_urls(text) == [
        "https://www.instagram.com/alice/",
        "https://www.instagram.com/p/AAA111/",
    ]
    links = extract_instagram_links(text)
    assert links[1].owner == "alice"


def test_store_creates_every_txt_file_empty(tmp_path: Path) -> None:
    store = LinkStore(tmp_path / "results", "alice")
    for filename in REQUIRED_FILES:
        path = store.directory / filename
        assert path.is_file()
        assert path.read_text(encoding="utf-8") == ""


def test_store_saves_each_category_immediately_and_merges_confirmed(store: LinkStore) -> None:
    assert store.add("https://www.instagram.com/alice/", "profile") == "added"
    assert store.add("https://www.instagram.com/p/AAA111/?igsh=x", "post") == "added"
    assert store.add("https://www.instagram.com/reel/BBB222/", "reel") == "added"
    assert store.add("https://www.instagram.com/p/CCC333/", "mention") == "added"
    assert store.add("https://www.instagram.com/p/DDD444/", "liked") == "added"
    assert store.add("https://www.instagram.com/p/EEE555/", "commented") == "added"
    assert store.add("https://www.instagram.com/p/FFF666/", "post", confirmed=False) == "added"

    assert store.file_path("profile").read_text().splitlines() == ["https://www.instagram.com/alice/"]
    assert store.file_path("liked").read_text().splitlines() == ["https://www.instagram.com/p/DDD444/"]
    all_lines = (store.directory / ALL_FILE).read_text().splitlines()
    assert "https://www.instagram.com/p/FFF666/" not in all_lines
    assert len(all_lines) == 6
    assert store.counts()["unverified"] == 1


def test_duplicate_and_invalid_links_are_skipped(store: LinkStore) -> None:
    assert store.add("https://www.instagram.com/alice/p/AAA111/", "post") == "added"
    assert store.add("https://instagram.com/alice/p/AAA111/?igsh=x", "post") == "skipped"
    assert store.add("https://www.instagram.com/alice/p/AAA111/", "mention") == "added"
    assert store.add("https://evil.example/p/AAA111/", "post") == "invalid"
    assert store.add("https://www.instagram.com/p/BBB222/", "post", confirmed=False) == "added"
    assert store.add("https://www.instagram.com/p/BBB222/", "post") == "added"
    assert store.file_path("unverified").read_text() == ""
    assert store.file_path("post").read_text().splitlines() == [
        "https://www.instagram.com/p/AAA111/",
        "https://www.instagram.com/p/BBB222/",
    ]
    assert store.file_path("mention").read_text().splitlines() == ["https://www.instagram.com/p/AAA111/"]


def test_all_file_is_rebuilt_in_category_order(store: LinkStore) -> None:
    store.add("https://www.instagram.com/p/CCC333/", "post")
    store.add("https://www.instagram.com/alice/", "profile")
    store.add("https://www.instagram.com/p/DDD444/", "mention")
    assert (store.directory / ALL_FILE).read_text().splitlines() == [
        "https://www.instagram.com/alice/",
        "https://www.instagram.com/p/CCC333/",
        "https://www.instagram.com/p/DDD444/",
    ]


def test_dedupe_normalizes_and_removes_cross_file_duplicates(tmp_path: Path) -> None:
    store = LinkStore(tmp_path / "results", "alice")
    store.file_path("post").write_text(
        "https://www.instagram.com/p/AAA111/?igsh=x\nhttps://www.instagram.com/p/AAA111/\nnot-a-url\n",
        encoding="utf-8",
    )
    store.file_path("mention").write_text("https://www.instagram.com/p/AAA111/\n", encoding="utf-8")
    store.file_path("unverified").write_text("https://www.instagram.com/p/AAA111/\n", encoding="utf-8")
    reloaded = LinkStore(tmp_path / "results", "alice")
    removed = reloaded.dedupe()
    assert removed >= 1
    assert reloaded.file_path("post").read_text().splitlines() == ["https://www.instagram.com/p/AAA111/"]
    assert reloaded.file_path("mention").read_text().splitlines() == ["https://www.instagram.com/p/AAA111/"]
    assert reloaded.file_path("unverified").read_text() == ""
    assert (reloaded.directory / ALL_FILE).read_text().splitlines() == ["https://www.instagram.com/p/AAA111/"]


def test_legacy_all_file_is_preserved_and_categorized(tmp_path: Path) -> None:
    directory = tmp_path / "results" / "alice"
    directory.mkdir(parents=True)
    (directory / ALL_FILE).write_text(
        "https://www.instagram.com/alice/p/LEGACY01/?igsh=x\n"
        "https://www.instagram.com/p/LEGACY02/\n"
        "https://not-instagram.example/p/LEGACY03/\n",
        encoding="utf-8",
    )
    store = LinkStore(tmp_path / "results", "alice")
    assert store.file_path("post").read_text().splitlines() == [
        "https://www.instagram.com/p/LEGACY01/",
        "https://www.instagram.com/p/LEGACY02/",
    ]
    assert (store.directory / ALL_FILE).read_text().splitlines() == [
        "https://www.instagram.com/p/LEGACY01/",
        "https://www.instagram.com/p/LEGACY02/",
    ]


def test_output_files_contain_only_urls(store: LinkStore) -> None:
    store.add("https://www.instagram.com/alice/", "profile")
    for filename in REQUIRED_FILES:
        for line in (store.directory / filename).read_text().splitlines():
            assert line == canonicalize(line)
            assert line.startswith("https://www.instagram.com/")


def test_file_names_are_stable() -> None:
    assert CATEGORY_FILES == {
        "profile": "profile_links.txt",
        "post": "post_links.txt",
        "reel": "reel_links.txt",
        "mention": "mention_links.txt",
        "liked": "liked_post_links.txt",
        "commented": "commented_post_links.txt",
        "unverified": "unverified_links.txt",
    }


def test_v7_all_links_and_public_mentions_are_preserved(tmp_path: Path) -> None:
    directory = tmp_path / "results" / "alice"
    directory.mkdir(parents=True)
    (directory / "all_links.txt").write_text(
        "https://www.instagram.com/alice/p/V7POST01/\n"
        "https://www.instagram.com/p/V7POST02/?igshid=tracking\n"
        "https://example.com/not-instagram\n",
        encoding="utf-8",
    )
    (directory / "public_mentions.txt").write_text(
        "https://www.instagram.com/bob/p/V7MENT01/\n", encoding="utf-8"
    )
    store = LinkStore(tmp_path / "results", "alice")
    assert store.file_path("mention").read_text().splitlines() == [
        "https://www.instagram.com/p/V7MENT01/"
    ]
    assert store.file_path("post").read_text().splitlines() == [
        "https://www.instagram.com/p/V7POST01/",
        "https://www.instagram.com/p/V7POST02/",
    ]
    assert not (store.directory / ALL_FILE).read_text().count("not-instagram")
