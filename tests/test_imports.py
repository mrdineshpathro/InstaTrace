from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from instatrace.imports import collect_export_urls, import_export, urls_from_text
from instatrace.links import LinkStore
from tests.conftest import fixture_path


def test_liked_posts_json_import(store: LinkStore) -> None:
    summary = import_export(fixture_path("liked_posts.json"), "liked", store)
    assert summary.files == 1
    assert summary.found == 2
    assert summary.added == 2
    assert store.file_path("liked").read_text().splitlines() == [
        "https://www.instagram.com/p/DEMOpost001/",
        "https://www.instagram.com/reel/DEMOreel002/",
    ]
    assert "tracking" not in store.file_path("liked").read_text()


def test_nested_comments_export(store: LinkStore) -> None:
    summary = import_export(fixture_path("nested_export.json"), "commented", store)
    assert summary.found >= 1
    assert summary.added >= 1
    assert all(
        line.startswith("https://www.instagram.com/")
        for line in store.file_path("commented").read_text().splitlines()
    )


def test_directory_export_and_url_only_filter(store: LinkStore) -> None:
    urls, files, warnings = collect_export_urls(fixture_path("export"))
    assert files == 2
    assert warnings == []
    assert "https://www.instagram.com/p/DEMOpost001/" in urls
    assert all("instagram.com" in url for url in urls)
    assert not any("/alice/" in url for url in urls)


def test_zip_export(store: LinkStore, tmp_path: Path) -> None:
    archive = tmp_path / "export.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.write(fixture_path("liked_posts.json"), arcname="your_instagram_activity/likes.json")
        handle.writestr("media/photo.jpg", b"not text")
    summary = import_export(archive, "liked", store)
    assert summary.files == 1
    assert summary.found == 2


def test_zip_traversal_and_symlink_entries_are_ignored(store: LinkStore, tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("../escaped.json", '{"url":"https://www.instagram.com/p/ESCAPE01/"}')
        handle.writestr("/absolute.json", '{"url":"https://www.instagram.com/p/ABS00001/"}')
        handle.writestr("safe.json", '{"url":"https://www.instagram.com/p/SAFE0001/"}')
    urls, files, _warnings = collect_export_urls(archive)
    assert files == 1
    assert urls == ["https://www.instagram.com/p/SAFE0001/"]
    assert not (tmp_path.parent / "escaped.json").exists()


def test_html_export(store: LinkStore, tmp_path: Path) -> None:
    page = tmp_path / "likes.html"
    page.write_text(
        '<a href="https://www.instagram.com/p/HTML0001/?igsh=x">post</a>'
        '<a href="https://example.com/p/NO000001/">not instagram</a>',
        encoding="utf-8",
    )
    summary = import_export(page, "liked", store)
    assert summary.found == 1
    assert store.file_path("liked").read_text().splitlines() == ["https://www.instagram.com/p/HTML0001/"]


def test_json_profile_links_are_not_imported(store: LinkStore, tmp_path: Path) -> None:
    source = tmp_path / "export.json"
    source.write_text(
        json.dumps(
            {
                "profile": "https://www.instagram.com/alice/",
                "post": "https://www.instagram.com/p/POST0001/",
                "outside": "https://example.com/p/OUT00001/",
            }
        ),
        encoding="utf-8",
    )
    summary = import_export(source, "liked", store)
    assert summary.found == 1
    assert store.file_path("liked").read_text().splitlines() == ["https://www.instagram.com/p/POST0001/"]


def test_missing_or_unsupported_export_is_rejected(store: LinkStore, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        import_export(tmp_path / "missing.json", "liked", store)
    binary = tmp_path / "export.bin"
    binary.write_bytes(b"\x00\x01")
    with pytest.raises(ValueError, match="Unsupported export format"):
        import_export(binary, "liked", store)
    with pytest.raises(ValueError, match="kind"):
        import_export(fixture_path("liked_posts.json"), "profile", store)


def test_urls_from_text_rejects_non_post_paths() -> None:
    text = "https://www.instagram.com/alice/ https://www.instagram.com/p/GOOD0001/"
    assert urls_from_text(text) == ["https://www.instagram.com/p/GOOD0001/"]


def test_authorized_like_is_kept_in_its_own_category_when_already_discovered(store: LinkStore) -> None:
    store.add("https://www.instagram.com/p/DEMOpost001/", "post")
    summary = import_export(fixture_path("liked_posts.json"), "liked", store)
    assert summary.added == 2
    assert store.file_path("liked").read_text().splitlines() == [
        "https://www.instagram.com/p/DEMOpost001/",
        "https://www.instagram.com/reel/DEMOreel002/",
    ]
    assert (store.directory / "all_instagram_links.txt").read_text().splitlines() == [
        "https://www.instagram.com/p/DEMOpost001/",
        "https://www.instagram.com/reel/DEMOreel002/",
    ]
