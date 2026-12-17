from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from instatrace.importer import (
    ImportError_,
    import_export,
    infer_username_from_filename,
    parse_export_file,
    parse_html_export,
    parse_json_export,
)

from .conftest import fixture_path, load_fixture, load_json_fixture


def test_parse_liked_posts_json() -> None:
    result = parse_json_export(load_json_fixture("liked_posts.json"), "liked_posts.json")
    assert result.export_type == "json"
    assert len(result.likes) == 2  # duplicate removed
    urls = {like.url for like in result.likes}
    assert "https://www.instagram.com/p/DEMOpost001/" in urls
    assert "https://www.instagram.com/reel/DEMOreel002/" in urls
    assert result.likes[0].timestamp is not None
    assert result.likes[0].timestamp.year == 2024
    assert result.comments == []


def test_parse_comments_json() -> None:
    data = load_json_fixture("export/comments/post_comments_1.json")
    result = parse_json_export(data, "post_comments_1.json")
    assert len(result.comments) == 1
    comment = result.comments[0]
    assert comment.url == "https://www.instagram.com/p/DEMOpost003/"
    assert comment.text == "Great breakdown of OSINT hygiene!"
    assert comment.title == "demo_creator"
    assert result.skipped >= 1  # entry with no string_list_data


def test_parse_nested_export() -> None:
    result = parse_json_export(load_json_fixture("nested_export.json"), "nested.json")
    assert len(result.likes) == 2
    assert len(result.comments) == 1


def test_parse_json_without_known_blocks() -> None:
    result = parse_json_export({"unrelated": [1, 2, 3]}, "x.json")
    assert result.likes == [] and result.comments == []
    assert result.warnings


def test_parse_html_liked() -> None:
    html = load_fixture("liked_posts.html")
    result = parse_html_export(html, "liked_posts.html", kind_hint="liked")
    assert len(result.likes) == 2
    assert result.likes[0].timestamp is not None
    assert result.likes[0].timestamp.month == 4


def test_parse_html_comments() -> None:
    html = load_fixture("post_comments.html")
    result = parse_html_export(html, "post_comments.html")
    assert len(result.comments) == 1
    assert "OSINT tooling" in result.comments[0].text


def test_parse_html_empty() -> None:
    result = parse_html_export("<html><body>nothing</body></html>", "liked_posts.html")
    assert result.warnings


def test_parse_export_file_formats() -> None:
    json_result = parse_export_file(fixture_path("liked_posts.json"))
    assert json_result.likes
    html_result = parse_export_file(fixture_path("liked_posts.html"))
    assert html_result.likes


def test_parse_export_file_missing() -> None:
    with pytest.raises(ImportError_):
        parse_export_file(Path("/nonexistent/file.json"))


def test_parse_export_file_invalid_json(tmp_path: Path) -> None:
    bad = tmp_path / "broken.json"
    bad.write_text("{not json")
    with pytest.raises(ImportError_):
        parse_export_file(bad)


def test_parse_export_file_unsupported(tmp_path: Path) -> None:
    other = tmp_path / "export.pdf"
    other.write_text("x")
    with pytest.raises(ImportError_):
        parse_export_file(other)


def test_import_directory() -> None:
    result = import_export(fixture_path("export"), username="cyber_owl_demo")
    assert result.export_type == "directory"
    assert len(result.likes) == 2
    assert len(result.comments) == 1
    assert result.total == 3


def test_import_zip(tmp_path: Path) -> None:
    archive = tmp_path / "instagram-cyber_owl_demo-2026-01-01.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("your_instagram_activity/likes/liked_posts.json", load_fixture("liked_posts.json"))
        bundle.writestr(
            "your_instagram_activity/comments/post_comments_1.json",
            load_fixture("export/comments/post_comments_1.json"),
        )
        bundle.writestr("media/other.jpg", b"binary")
    result = import_export(archive)
    assert result.export_type == "zip"
    assert len(result.likes) == 2
    assert len(result.comments) == 1


def test_import_zip_blocks_traversal(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../escape.json", "{}")
    with pytest.raises(ImportError_, match="unsafe archive path"):
        import_export(archive)


def test_import_zip_without_data(tmp_path: Path) -> None:
    archive = tmp_path / "empty.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("media/photo.jpg", b"x")
    with pytest.raises(ImportError_):
        import_export(archive)


def test_import_missing_file() -> None:
    with pytest.raises(ImportError_):
        import_export("/definitely/not/here.json")


def test_import_unsupported_extension(tmp_path: Path) -> None:
    other = tmp_path / "file.txt"
    other.write_text("x")
    with pytest.raises(ImportError_):
        import_export(other)


def test_infer_username() -> None:
    assert infer_username_from_filename("instagram-cyber_owl_demo-2026-01-01.zip") == "cyber_owl_demo"
    assert infer_username_from_filename("export.zip") == ""


def test_import_infers_username_from_zip_name(tmp_path: Path) -> None:
    archive = tmp_path / "instagram-demo_account-2026-02-02.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("likes/liked_posts.json", load_fixture("liked_posts.json"))
    result = import_export(archive)
    assert any("demo_account" in warning for warning in result.warnings)
