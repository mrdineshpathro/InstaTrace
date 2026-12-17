from __future__ import annotations

from datetime import datetime, timezone

from instatrace.database import Database
from instatrace.extract import make_discovered_url
from instatrace.models import ImportedLike, ImportResult, ProfileInfo


def make_item(url: str, origin: str = "search", module: str = "posts", target: str = "cyber_owl_demo"):
    item = make_discovered_url(url, target=target, origin=origin, module=module)
    assert item is not None
    return item


def test_schema_and_scan_lifecycle(db: Database) -> None:
    assert db.schema_version() == 2
    scan_id = db.start_scan(
        "cyber_owl_demo", engine="fake", depth="quick", modules=["posts"], results_dir="/tmp/x"
    )
    row = db.get_scan(scan_id)
    assert row is not None
    assert row["status"] == "running"
    db.add_scan_note(scan_id, "first note")
    db.add_scan_note(scan_id, "second note")
    assert "second note" in db.get_scan(scan_id)["notes"]
    db.finish_scan(scan_id, "completed", "/tmp/x/report.html")
    row = db.get_scan(scan_id)
    assert row["status"] == "completed"
    assert row["finished_at"]
    assert row["report_path"].endswith("report.html")
    assert db.latest_scan("CYBER_OWL_DEMO")["id"] == scan_id
    assert db.list_scans()[0]["id"] == scan_id


def test_add_url_deduplicates_and_links_scans(db: Database) -> None:
    first = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    second = db.start_scan("cyber_owl_demo", results_dir="/tmp/b")
    item = make_item("https://www.instagram.com/p/ABC123/?igshid=1")
    url_id, created = db.add_url(first, "cyber_owl_demo", item)
    assert created and url_id > 0

    duplicate = make_item("https://www.instagram.com/p/ABC123/", module="reels")
    duplicate.confidence = 1.0
    duplicate.verification = "confirmed"
    dup_id, dup_created = db.add_url(second, "cyber_owl_demo", duplicate)
    assert dup_id == url_id
    assert dup_created is False
    stored = db.get_url(url_id)
    assert stored["confidence"] == 1.0
    assert stored["verification"] == "confirmed"

    assert db.count_urls(first, "cyber_owl_demo")["total"] == 1
    assert db.count_urls(second, "cyber_owl_demo")["total"] == 1
    rows = db.urls_for_scan(second, "cyber_owl_demo")
    assert len(rows) == 1
    assert db.sources_for_urls([url_id])[url_id]


def test_separate_origins_are_separate_records(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    db.add_url(scan_id, "cyber_owl_demo", make_item("https://www.instagram.com/p/ABC123/", origin="search"))
    db.add_url(
        scan_id, "cyber_owl_demo", make_item("https://www.instagram.com/p/ABC123/", origin="import:comments")
    )
    counts = db.count_urls(scan_id, "cyber_owl_demo")
    assert counts["post"] == 1  # unique URL
    assert len(db.urls_for_scan(scan_id, "cyber_owl_demo")) == 2  # two records
    assert db.verification_counts(scan_id, "cyber_owl_demo") == {"unverified": 1, "confirmed": 1}


def test_sources_are_deduplicated(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    item = make_item("https://www.instagram.com/p/ABC123/")
    item.source_url = "https://search.example/result"
    item.query = "site:instagram.com"
    item.engine = "fake"
    db.add_url(scan_id, "cyber_owl_demo", item)
    db.add_url(scan_id, "cyber_owl_demo", item)
    rows = db.urls_for_scan(scan_id, "cyber_owl_demo")
    sources = db.sources_for_urls([int(rows[0]["id"])])[int(rows[0]["id"])]
    assert len(sources) == 1


def test_profile_storage(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    profile = ProfileInfo(username="cyber_owl_demo", url="https://www.instagram.com/cyber_owl_demo/", status="ok")
    db.save_profile(scan_id, profile)
    stored = db.get_profile(scan_id=scan_id)
    assert stored is not None
    assert stored["username"] == "cyber_owl_demo"
    assert db.get_profile(username="CYBER_OWL_DEMO")["status"] == "ok"


def test_queries_and_resume(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    db.record_query(scan_id, engine="fake", module="posts", query="q1", status="ok", result_count=3)
    db.record_query(scan_id, engine="fake", module="posts", query="q2", status="blocked", error="captcha")
    db.record_query(scan_id, engine="fake", module="posts", query="q3", status="manual")
    completed = db.completed_queries(scan_id)
    assert ("fake", "q1") in completed
    assert ("fake", "q3") in completed
    assert ("fake", "q2") not in completed
    stats = db.scan_query_stats(scan_id)
    assert stats["total"] == 3
    assert stats["blocked"] == 1
    db.record_query(scan_id, engine="fake", module="posts", query="q1", status="ok", result_count=5)
    assert len(db.queries_for_scan(scan_id)) == 3


def test_mark_stale_scans(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    assert db.mark_stale_scans("cyber_owl_demo") == 1
    assert db.get_scan(scan_id)["status"] == "interrupted"
    assert db.find_resumable_scan("cyber_owl_demo")["id"] == scan_id
    db.finish_scan(scan_id, "completed")
    assert db.find_resumable_scan("cyber_owl_demo") is None
    assert db.mark_stale_scans() == 0


def test_import_comments_and_summary(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    moment = datetime(2024, 6, 1, tzinfo=timezone.utc)
    inserted = db.add_imported_comments(
        "cyber_owl_demo",
        [
            ("https://www.instagram.com/p/ABC123/", "nice post", moment, "/tmp/export.json"),
            ("https://www.instagram.com/p/ABC123/", "nice post", moment, "/tmp/export.json"),
            ("https://www.instagram.com/p/DEF456/", "second", None, "/tmp/export.json"),
        ],
    )
    assert inserted == 2
    comments = db.imported_comments_for("cyber_owl_demo")
    assert len(comments) == 2
    assert comments[0]["timestamp"].startswith("2024-06-01")
    assert db.count_imported_comments("cyber_owl_demo") == 2

    db.add_url(scan_id, "cyber_owl_demo", make_item("https://www.instagram.com/p/ABC123/", origin="import:comments"))
    result = ImportResult(source="/tmp/export.json", export_type="json", comments=[], likes=[ImportedLike("x")])
    db.record_import("cyber_owl_demo", result)
    assert db.imports_for_user("cyber_owl_demo")
    assert db.list_imports()

    summary = db.scan_summary(scan_id)
    assert summary.comments == 2
    assert summary.liked == 0
    assert summary.urls_total >= 1


def test_latest_scan_filters(db: Database) -> None:
    first = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    db.finish_scan(first, "completed")
    second = db.start_scan("cyber_owl_demo", results_dir="/tmp/b")
    assert db.latest_scan("cyber_owl_demo")["id"] == second
    assert db.latest_scan("cyber_owl_demo", statuses=("completed",))["id"] == first
    assert db.latest_scan("other_user") is None


def test_update_url_classification_and_status(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    url_id, _ = db.add_url(scan_id, "cyber_owl_demo", make_item("https://www.instagram.com/p/ABC123/"))
    db.update_url_classification(url_id, category="reel", shortcode="ABC123", owner_username="x")
    db.set_url_status(url_id, "available", 200)
    row = db.get_url(url_id)
    assert row["category"] == "reel"
    assert row["status"] == "available"
    assert row["http_status"] == 200


def test_aggregate_stats(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    db.finish_scan(scan_id, "completed")
    db.add_url(scan_id, "cyber_owl_demo", make_item("https://www.instagram.com/p/ABC123/"))
    stats = db.aggregate_stats()
    assert stats["scans"] == 1
    assert stats["users"] == 1
    assert stats["completed"] == 1
    assert stats["urls"] == 1


def test_delete_scan_cascades(db: Database) -> None:
    scan_id = db.start_scan("cyber_owl_demo", results_dir="/tmp/a")
    url_id, _ = db.add_url(scan_id, "cyber_owl_demo", make_item("https://www.instagram.com/p/ABC123/"))
    db.delete_scan(scan_id)
    assert db.get_scan(scan_id) is None
    # The URL row itself is username-level and survives a scan deletion.
    assert db.get_url(url_id) is not None
