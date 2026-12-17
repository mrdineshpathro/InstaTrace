from __future__ import annotations

from pathlib import Path

import pytest

from instatrace.database import Database
from instatrace.intake import (
    IntakeError,
    load_manual_source,
    parse_manual_source,
    read_source,
    store_urls,
)


def test_parse_pasted_text() -> None:
    text = (
        "https://www.instagram.com/p/ABC123/, https://www.instagram.com/reel/XYZ999/ "
        "https://www.instagram.com/p/ABC123/?igshid=1 https://example.org/nope"
    )
    items = parse_manual_source(text, "cyber_owl_demo", source_label="test")
    urls = [item.normalized_url for item in items]
    assert urls == [
        "https://www.instagram.com/p/ABC123/",
        "https://www.instagram.com/reel/XYZ999/",
    ]
    assert all(item.origin == "manual" for item in items)
    assert all(item.source_url == "test" for item in items)


def test_parse_html_source() -> None:
    html = """
    <html><body>
      <a href="https://www.instagram.com/p/SRCH0001/">result one</a>
      <a href="https://www.google.com/search?q=x">not instagram</a>
      <p>Also instagram.com/reel/SRCH0002/ was mentioned.</p>
    </body></html>
    """
    items = parse_manual_source(html, "cyber_owl_demo", source_label="saved.html", is_html=True)
    urls = {item.normalized_url for item in items}
    assert "https://www.instagram.com/p/SRCH0001/" in urls
    assert "https://www.instagram.com/reel/SRCH0002/" in urls


def test_parse_json_source() -> None:
    payload = '{"results": [{"url": "https://www.instagram.com/p/JSON0001/"}]}'
    items = parse_manual_source(payload, "cyber_owl_demo")
    assert [item.normalized_url for item in items] == ["https://www.instagram.com/p/JSON0001/"]


def test_parse_empty_source() -> None:
    assert parse_manual_source("", "cyber_owl_demo") == []
    assert parse_manual_source("nothing to see", "cyber_owl_demo") == []


def test_read_source_errors(tmp_path: Path) -> None:
    missing = tmp_path / "missing.txt"
    with pytest.raises(IntakeError):
        read_source(missing)
    bad = tmp_path / "data.pdf"
    bad.write_text("x")
    with pytest.raises(IntakeError):
        read_source(bad)


def test_load_manual_source(tmp_path: Path) -> None:
    saved = tmp_path / "results.html"
    saved.write_text('<a href="https://www.instagram.com/p/FILE0001/">x</a>')
    items = load_manual_source(saved, "cyber_owl_demo")
    assert items[0].normalized_url == "https://www.instagram.com/p/FILE0001/"


def test_store_urls_creates_scan(config) -> None:
    items = parse_manual_source("https://www.instagram.com/p/ABC123/", "cyber_owl_demo")
    with Database(config.database()) as db:
        scan_id, added = store_urls(db, config, "cyber_owl_demo", items)
        assert added == 1
        assert db.get_scan(scan_id)["modules"] == "manual"
        assert db.get_scan(scan_id)["status"] == "completed"
        second_id, second_added = store_urls(db, config, "cyber_owl_demo", items)
        assert second_id == scan_id
        assert second_added == 0
        assert db.count_urls(scan_id, "cyber_owl_demo")["total"] == 1
