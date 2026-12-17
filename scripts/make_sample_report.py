#!/usr/bin/env python3
"""Generate the committed sample report using fictional data.

Everything produced here is synthetic: the account ``cyber_owl_demo`` does not
exist and every URL points at a deliberately non-existent shortcode. The report
is generated through the real InstaTrace pipeline (SQLite + Jinja2) so it is a
faithful example of the output format.

Usage:
    python3 scripts/make_sample_report.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from instatrace.config import load_config  # noqa: E402
from instatrace.database import Database  # noqa: E402
from instatrace.dorks import build_dorks, dorks_as_text  # noqa: E402
from instatrace.extract import build_url_record  # noqa: E402
from instatrace.models import ImportedComment, ImportedLike, ImportResult, ProfileInfo  # noqa: E402
from instatrace.report import ReportGenerator  # noqa: E402
from instatrace.workspace import ScanWorkspace  # noqa: E402

USERNAME = "cyber_owl_demo"
EXAMPLES_DIR = ROOT / "examples"
OUTPUT_DIR = EXAMPLES_DIR / "sample_report"
DEMO_NOTE = (
    "SYNTHETIC DEMO DATA — the account cyber_owl_demo is fictional and every URL "
    "in this folder is intentionally non-existent. Generated for documentation only."
)


def _ts(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 1, day, hour, 0, tzinfo=timezone.utc)


def seed_database(db: Database, results_dir: Path) -> int:
    scan_id = db.start_scan(
        USERNAME,
        engine="duckduckgo,bing",
        depth="standard",
        modules=["profile", "posts", "reels", "mentions", "comments", "hashtags", "external", "urls"],
        results_dir=str(results_dir),
    )
    profile = ProfileInfo(
        username=USERNAME,
        url=f"https://www.instagram.com/{USERNAME}/",
        status="ok",
        full_name="Cyber Owl (demo account)",
        biography=(
            "Fictional OSINT educator. Privacy, verification and slow thinking.\n"
            "Talks: https://example.org/owl-talks"
        ),
        is_private=False,
        is_verified=False,
        is_business=True,
        business_category="Education",
        follower_count=1234,
        following_count=56,
        post_count=78,
        external_url="https://example.org/owl?utm_source=ig",
        external_links=["https://example.org/owl", "https://example.org/owl-talks"],
        source="public web_profile_info API",
        notes="Fictional profile used for the shipped demo report.",
        fetched_at=_ts(17, 9),
    )
    db.save_profile(scan_id, profile)

    def add(url: str, *, module: str, origin: str = "search", title: str = "", snippet: str = "",
            source_url: str = "", source_type: str = "", query: str = "", engine: str = "",
            confidence=None, verification=None, when: datetime | None = None):
        item = build_url_record(
            url=url,
            target=USERNAME,
            origin=origin,
            source_type=source_type or ("search-result" if origin == "search" else origin),
            source_url=source_url or "https://search.example/result",
            query=query or "",
            engine=engine,
            title=title,
            snippet=snippet,
            module=module,
            status="available" if origin != "search" else "unknown",
            discovered_at=when or _ts(17),
        )
        assert item is not None, url
        if confidence is not None:
            item.confidence = confidence
        if verification is not None:
            item.verification = verification
        db.add_url(scan_id, USERNAME, item)
        return item

    # Confirmed profile and bio links.
    add(
        f"https://www.instagram.com/{USERNAME}/",
        module="profile",
        origin="profile",
        title="Cyber Owl (demo account)",
        snippet="Fictional public profile.",
        source_url=f"https://www.instagram.com/{USERNAME}/",
        confidence=1.0,
        verification="confirmed",
    )
    add(
        "https://www.instagram.com/p/DEMObio01/",
        module="profile",
        origin="profile",
        source_type="profile",
        source_url=f"https://www.instagram.com/{USERNAME}/",
        title="Bio mention (demo)",
        confidence=1.0,
        verification="confirmed",
    )
    for link in ("https://example.org/owl", "https://example.org/owl-talks"):
        item = add(
            link,
            module="profile",
            origin="profile",
            source_type="profile",
            title="Bio link",
            snippet="Link from the public bio of @cyber_owl_demo.",
            source_url=f"https://www.instagram.com/{USERNAME}/",
        )
        # External pages can be relevant but never "are" the account.
        item.confidence = 0.5
        item.verification = "probable"

    # Public posts and reels found through dorks.
    posts = [
        ("DEMOpost001", "A practical OSINT verification checklist", "@cyber_owl_demo walks through verification"),
        ("DEMOpost002", "Reading a profile like an analyst", "New post from cyber_owl_demo on public data"),
        ("DEMOpost003", "Five privacy settings worth revisiting", "cyber_owl_demo shares a privacy checklist"),
    ]
    for code, title, snippet in posts:
        add(
            f"https://www.instagram.com/p/{code}/",
            module="posts",
            title=title,
            snippet=snippet,
            query='site:instagram.com/p/ "cyber_owl_demo"',
            engine="duckduckgo",
            source_url="https://duckduckgo.com/?q=site%3Ainstagram.com%2Fp%2F+cyber_owl_demo",
            confidence=0.6,
            verification="probable",
        )
    reels = [
        ("DEMOreel001", "60-second verification drill"),
        ("DEMOreel002", "Why screenshots are not evidence"),
    ]
    for code, title in reels:
        add(
            f"https://www.instagram.com/reel/{code}/",
            module="reels",
            title=title,
            snippet="Public Reel by cyber_owl_demo",
            query='site:instagram.com/reel/ "cyber_owl_demo"',
            engine="bing",
            source_url="https://www.bing.com/search?q=site%3Ainstagram.com%2Freel%2F+cyber_owl_demo",
            confidence=0.6,
            verification="probable",
        )

    # Mentions and indexed comments.
    add(
        "https://www.instagram.com/p/DEMOtag01/",
        module="mentions",
        title="Tagged in a public community post",
        snippet="@cyber_owl_demo mentioned in this public round-up",
        query='site:instagram.com "cyber_owl_demo" "mentioned"',
        engine="duckduckgo",
        confidence=0.6,
        verification="probable",
    )
    add(
        "https://www.instagram.com/p/DEMOtag02/",
        module="mentions",
        title="Credited in a public post",
        snippet="Thanks @cyber_owl_demo for the checklist",
        query='site:instagram.com "cyber_owl_demo" "tagged"',
        engine="bing",
        confidence=0.6,
        verification="probable",
    )
    add(
        "https://www.instagram.com/p/DEMOcom01/",
        module="comments",
        title="Indexed comment page",
        snippet="…as cyber_owl_demo notes in the comments, verification comes first…",
        query='site:instagram.com "cyber_owl_demo" "comment"',
        engine="duckduckgo",
        source_url="https://duckduckgo.com/?q=site%3Ainstagram.com+cyber_owl_demo+comment",
    )

    # Hashtags and external coverage.
    add(
        "https://www.instagram.com/explore/tags/osintbasics/",
        module="hashtags",
        title="Hashtag: #osintbasics",
        snippet="Public hashtag page associated with cyber_owl_demo",
        query='site:instagram.com/explore/tags/ "cyber_owl_demo"',
        engine="mojeek",
    )
    add(
        "https://example.org/blog/public-osint-roundup",
        module="external",
        title="Public OSINT round-up (demo site)",
        snippet="Interview with @cyber_owl_demo about ethical collection.",
        query='"cyber_owl_demo" "instagram" -site:instagram.com',
        engine="duckduckgo",
        confidence=0.5,
        verification="probable",
    )

    # Authorized export imports (already imported by the account owner).
    likes = [
        ImportedLike("https://www.instagram.com/p/DEMOliked01/", "demo_creator", _ts(3)),
        ImportedLike("https://www.instagram.com/reel/DEMOliked02/", "another_demo", _ts(5)),
        ImportedLike("https://www.instagram.com/p/DEMOliked03/", "demo_creator", _ts(9)),
    ]
    comments = [
        ImportedComment(
            "https://www.instagram.com/p/DEMOpost003/",
            "Clear, practical checklist — thank you!",
            _ts(11, 18),
            "demo_creator",
        ),
        ImportedComment(
            "https://www.instagram.com/reel/DEMOliked02/",
            "The screenshot point is underrated.",
            _ts(12, 8),
            "another_demo",
        ),
    ]
    for like in likes:
        item = build_url_record(
            url=like.url,
            target=USERNAME,
            origin="import:liked",
            source_type="authorized-export",
            source_url="instagram-cyber_owl_demo-demo.zip",
            title=like.title,
            module="liked",
            discovered_at=like.timestamp,
            status="authorized",
        )
        assert item is not None
        db.add_url(scan_id, USERNAME, item)
    for comment in comments:
        item = build_url_record(
            url=comment.url,
            target=USERNAME,
            origin="import:comments",
            source_type="authorized-export",
            source_url="instagram-cyber_owl_demo-demo.zip",
            title=comment.title,
            snippet=comment.text,
            module="comment_import",
            discovered_at=comment.timestamp,
            status="authorized",
        )
        assert item is not None
        db.add_url(scan_id, USERNAME, item)
    db.add_imported_comments(
        USERNAME,
        [(c.url, c.text, c.timestamp, "instagram-cyber_owl_demo-demo.zip") for c in comments],
    )
    db.record_import(
        USERNAME,
        ImportResult(
            source="instagram-cyber_owl_demo-demo.zip",
            export_type="zip",
            likes=likes,
            comments=comments,
            skipped=1,
            warnings=["Synthetic demo import."],
        ),
    )

    quotes = [
        ("duckduckgo", "posts", 'site:instagram.com/p/ "@cyber_owl_demo"', "ok", 3),
        ("duckduckgo", "profile", 'site:instagram.com "cyber_owl_demo"', "ok", 2),
        ("duckduckgo", "mentions", 'site:instagram.com "cyber_owl_demo" "mentioned"', "ok", 2),
        ("duckduckgo", "comments", 'site:instagram.com "cyber_owl_demo" "comment"', "ok", 1),
        ("bing", "reels", 'site:instagram.com/reel/ "@cyber_owl_demo"', "ok", 2),
        ("bing", "hashtags", 'site:instagram.com/explore/tags/ "cyber_owl_demo"', "empty", 0),
        ("mojeek", "external", '"cyber_owl_demo" "instagram" -site:instagram.com', "ok", 1),
        (
            "mojeek",
            "posts",
            'site:instagram.com/p/ "cyber_owl_demo"',
            "blocked",
            0,
        ),
    ]
    for engine, module, query, status, count in quotes:
        db.record_query(
            scan_id,
            engine=engine,
            module=module,
            query=query,
            status=status,
            result_count=count,
            error="Provider served a CAPTCHA; InstaTrace does not bypass it." if status == "blocked" else "",
        )
    db.add_scan_note(scan_id, DEMO_NOTE)
    db.add_scan_note(scan_id, "One provider was blocked; the manual engine remains available.")
    db.finish_scan(scan_id, "completed")
    return scan_id


def main() -> None:
    # Work from the repository root so committed paths stay relative.
    os.chdir(ROOT)
    EXAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    with tempfile.TemporaryDirectory(prefix="instatrace-demo-") as tmp:
        config = load_config(
            root=ROOT,
            overrides={"output_dir": Path(tmp) / "results", "database_path": Path(tmp) / "demo.db"},
        )
        with Database(config.database()) as db:
            workspace = ScanWorkspace(Path("examples"), "sample_report")
            workspace.prepare(archive=False)
            scan_id = seed_database(db, workspace.directory)

            dork_set = build_dorks(
                USERNAME,
                ["profile", "posts", "reels", "mentions", "comments", "hashtags", "external"],
                ["duckduckgo", "bing", "mojeek"],
                config,
            )
            dork_text = dorks_as_text(dork_set)

            ReportGenerator(config, db).write(
                scan_id,
                workspace,
                formats=["html", "csv", "json"],
                dorks_text=dork_text,
            )
            workspace.write_text(
                "scan.log",
                "\n".join(
                    [
                        "2026-01-17 09:00:00 INFO    === InstaTrace scan #1 for @cyber_owl_demo ===",
                        "2026-01-17 09:00:00 INFO    SYNTHETIC DEMO DATA — fictional account, non-existent URLs.",
                        "2026-01-17 09:00:01 INFO    --- module profile ---",
                        "2026-01-17 09:00:02 INFO    Profile @cyber_owl_demo: ok",
                        "2026-01-17 09:00:03 INFO    [duckduckgo] site:instagram.com \"cyber_owl_demo\" → 2 hits, 1 new URLs",
                        "2026-01-17 09:00:05 INFO    [mojeek] site:instagram.com/p/ \"cyber_owl_demo\" → blocked: CAPTCHA",
                        "2026-01-17 09:00:06 INFO    Module 'liked' finished: ok",
                        "2026-01-17 09:00:07 INFO    Scan #1 finished with status completed",
                    ]
                )
                + "\n",
            )
            print(f"Sample report written to {workspace.directory}")


if __name__ == "__main__":
    main()
