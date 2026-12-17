from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from instatrace.database import Database
from instatrace.extract import build_url_record, make_discovered_url
from instatrace.models import ProfileInfo
from instatrace.report import ReportError, ReportGenerator, regenerate
from instatrace.workspace import ScanWorkspace


def seed(db: Database, username: str = "cyber_owl_demo") -> tuple[int, ScanWorkspace]:
    workspace = ScanWorkspace(Path(db.path).parent / "results", username)
    scan_id = db.start_scan(
        username,
        engine="manual",
        depth="standard",
        modules=["posts"],
        results_dir=str(workspace.directory),
    )
    profile = ProfileInfo(
        username=username,
        url=f"https://www.instagram.com/{username}/",
        status="ok",
        full_name="Cyber Owl Demo",
        biography="Fictional OSINT educator.",
        follower_count=100,
        following_count=10,
        post_count=5,
        external_links=["https://example.org/owl"],
    )
    db.save_profile(scan_id, profile)

    entries = [
        (f"https://www.instagram.com/{username}/", "profile", 1.0, "confirmed"),
        ("https://www.instagram.com/p/POST0001/", "post", 0.6, "probable"),
        ("https://www.instagram.com/p/POST0002/", "post", 0.2, "unverified"),
        ("https://www.instagram.com/reel/REEL0001/", "reel", 0.6, "probable"),
        ("https://example.org/owl", "external", 0.5, "probable"),
        ("https://www.instagram.com/explore/tags/osint/", "hashtag", 0.2, "unverified"),
    ]
    for url, category, confidence, verification in entries:
        item = make_discovered_url(url, target=username, module="posts", source_url="https://search.example/x")
        assert item is not None
        item.confidence = confidence
        item.verification = verification
        item.category = category
        db.add_url(scan_id, username, item)

    liked = make_discovered_url(
        "https://www.instagram.com/p/LIKED001/",
        target=username,
        origin="import:liked",
        module="liked",
    )
    db.add_url(scan_id, username, liked)
    commented = build_url_record(
        url="https://www.instagram.com/p/COMMENT01/",
        target=username,
        origin="import:comments",
        module="comment_import",
        source_type="authorized-export",
        snippet="Authorized comment text.",
        discovered_at=datetime(2024, 6, 1, tzinfo=timezone.utc),
    )
    db.add_url(scan_id, username, commented)
    db.add_imported_comments(
        username,
        [("https://www.instagram.com/p/COMMENT01/", "Authorized comment text.", None, "/tmp/export.json")],
    )
    db.record_query(scan_id, engine="manual", module="posts", query='site:instagram.com "cyber_owl_demo"', status="manual")
    db.finish_scan(scan_id, "completed")
    return scan_id, workspace


def test_write_all_artifacts(config, db: Database) -> None:
    scan_id, workspace = seed(db)
    generator = ReportGenerator(config, db)
    files = generator.write(scan_id, workspace, formats=["html", "csv", "json"], dorks_text="site:instagram.com\n")

    for name in (
        "profile.json",
        "profile_links.txt",
        "post_links.txt",
        "reel_links.txt",
        "liked_post_links.txt",
        "commented_post_links.txt",
        "public_mentions.txt",
        "public_comments.json",
        "external_links.txt",
        "hashtags.txt",
        "dorks.txt",
        "all_links.txt",
        "scan_results.csv",
        "scan_results.json",
        "report.html",
    ):
        assert name in files, f"missing {name}"
        assert files[name].exists()

    profile_payload = json.loads(files["profile.json"].read_text())
    assert profile_payload["profile"]["username"] == "cyber_owl_demo"
    assert profile_payload["scan"]["id"] == scan_id
    assert profile_payload["tool"]["version"]
    assert profile_payload["summary"]["urls_total"] >= 6
    assert profile_payload["scan"]["report_path"].endswith("report.html")
    assert profile_payload["counts"]["total"] <= profile_payload["counts"]["records"]
    assert profile_payload["scan"]["report_path"].endswith("report.html")
    assert profile_payload["counts"]["total"] <= profile_payload["counts"]["records"]

    assert "https://www.instagram.com/p/POST0001/" in files["post_links.txt"].read_text()
    assert "https://www.instagram.com/p/LIKED001/" in files["liked_post_links.txt"].read_text()
    assert "https://www.instagram.com/p/COMMENT01/" in files["commented_post_links.txt"].read_text()
    assert "https://example.org/owl" in files["external_links.txt"].read_text()
    assert "https://www.instagram.com/explore/tags/osint/" in files["hashtags.txt"].read_text()

    comments = json.loads(files["public_comments.json"].read_text())
    assert any(record["comment_text"] == "Authorized comment text." for record in comments)

    csv_rows = list(csv.DictReader(io.StringIO(files["scan_results.csv"].read_text())))
    assert csv_rows
    assert "verification" in csv_rows[0]
    assert any(row["category"] == "reel" for row in csv_rows)

    html = files["report.html"].read_text()
    assert "@cyber_owl_demo" in html
    assert "Discovered URLs" in html
    assert "const DATA =" in html
    assert "export-csv" in html
    assert "export-json" in html
    assert "{{" not in html
    assert "SYNTHETIC DEMO" not in html
    assert "https://github.com/mrdineshpathro" in html


def test_links_are_deduplicated(config, db: Database) -> None:
    scan_id, workspace = seed(db)
    item = make_discovered_url(
        "https://www.instagram.com/p/POST0001/?igshid=1", target="cyber_owl_demo", module="reels"
    )
    db.add_url(scan_id, "cyber_owl_demo", item)
    files = ReportGenerator(config, db).write(scan_id, workspace, formats=["html"])
    lines = files["post_links.txt"].read_text().splitlines()
    assert lines.count("https://www.instagram.com/p/POST0001/") == 1


def test_demo_banner(config, db: Database) -> None:
    scan_id, workspace = seed(db)
    db.add_scan_note(scan_id, "SYNTHETIC DEMO DATA for a fictional account")
    files = ReportGenerator(config, db).write(scan_id, workspace, formats=["html"])
    assert "SYNTHETIC DEMO" in files["report.html"].read_text()


def test_export_formats(config, db: Database) -> None:
    scan_id, _workspace = seed(db)
    generator = ReportGenerator(config, db)
    assert json.loads(generator.export(scan_id, "json"))["scan"]["username"] == "cyber_owl_demo"
    assert generator.export(scan_id, "csv").startswith("category,url,")
    assert "<!DOCTYPE html>" in generator.export(scan_id, "html")
    txt = generator.export(scan_id, "txt")
    assert "# posts" in txt and "https://www.instagram.com/p/POST0001/" in txt
    with pytest.raises(ReportError):
        generator.export(scan_id, "pdf")


def test_regenerate_reads_dorks(config, db: Database) -> None:
    scan_id, workspace = seed(db)
    workspace.prepare(archive=False)
    workspace.write_text("dorks.txt", 'site:instagram.com "cyber_owl_demo"\n')
    files = regenerate(config, db, scan_id)
    assert files["report.html"].exists()
    assert "cyber_owl_demo" in files["dorks.txt"].read_text()


def test_regenerate_missing_scan(config, db: Database) -> None:
    with pytest.raises(ReportError):
        regenerate(config, db, 999)


def test_public_comments_flags_unverified_search_snippets(config, db: Database) -> None:
    scan_id, workspace = seed(db)
    item = make_discovered_url(
        "https://www.instagram.com/p/SNIPPET01/",
        target="cyber_owl_demo",
        module="comments",
        snippet="indexed snippet text",
        source_url="https://search.example/result",
    )
    db.add_url(scan_id, "cyber_owl_demo", item)
    data = ReportGenerator(config, db).collect(scan_id)
    snippet_records = [r for r in data["public_comments"] if r["url"].endswith("SNIPPET01/")]
    assert snippet_records
    assert "not verified" in snippet_records[0]["note"].lower()
    files = ReportGenerator(config, db).write(scan_id, workspace, formats=["html"])
    assert "Indexed comment" not in files["report.html"].read_text()  # exact wording lives in JSON
