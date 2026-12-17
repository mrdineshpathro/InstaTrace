from __future__ import annotations

import httpx
import pytest

from instatrace.context import ScanOptions
from instatrace.extract import make_discovered_url
from instatrace.models import SearchHit
from instatrace.scanner import Scanner, ScannerError
from instatrace.workspace import ScanWorkspace

from .conftest import fixture_path


def hits_for(query: str) -> list[SearchHit]:
    return [
        SearchHit(
            title="Post by @cyber_owl_demo",
            url="https://www.instagram.com/p/POST0001/",
            snippet="A public post by cyber_owl_demo about OSINT.",
            engine="fake",
            query=query,
        ),
        SearchHit(
            title="Reel by @cyber_owl_demo",
            url="https://www.instagram.com/reel/REEL0001/",
            snippet="Reel caption mentioning cyber_owl_demo.",
            engine="fake",
            query=query,
        ),
        SearchHit(
            title="External write-up",
            url="https://example.org/mentions",
            snippet="Interview with @cyber_owl_demo.",
            engine="fake",
            query=query,
        ),
    ]


def options(modules: list[str], engines: list[str] | None = None, **kwargs) -> ScanOptions:
    kwargs.setdefault("depth", "quick")
    kwargs.setdefault("formats", ["html"])
    return ScanOptions(
        username="cyber_owl_demo",
        modules=modules,
        engines=engines or ["fake"],
        **kwargs,
    )


async def test_full_scan_end_to_end(config, db, fake_provider, fake_profile, fake_client) -> None:
    _provider, configure = fake_provider
    configure(hits_for)
    fake_client()
    events: list[tuple[str, str]] = []

    async def run() -> object:
        scanner = Scanner(config, db=db, emit=lambda event, message, data: events.append((event, message)))
        return await scanner.run(options(["profile", "posts", "reels", "mentions", "comments", "hashtags", "external", "urls"]))

    result = await run()
    assert result.scan_id > 0
    assert result.summary.status == "completed"
    assert result.summary.urls_total >= 4
    assert result.summary.queries > 0
    assert result.report_path is not None and result.report_path.exists()
    assert result.results_dir.exists()

    files = {path.name for path in result.results_dir.iterdir()}
    for name in (
        "profile.json",
        "post_links.txt",
        "reel_links.txt",
        "all_links.txt",
        "scan_results.csv",
        "report.html",
        "scan.log",
        "dorks.txt",
        "public_mentions.txt",
    ):
        assert name in files

    scan = db.latest_scan("cyber_owl_demo")
    assert scan["status"] == "completed"
    assert db.get_profile(scan_id=result.scan_id)["username"] == "cyber_owl_demo"

    rows = db.urls_for_scan(result.scan_id, "cyber_owl_demo")
    categories = {row["category"] for row in rows}
    assert {"post", "reel", "profile", "external"}.issubset(categories)
    verification = {row["verification"] for row in rows}
    assert "confirmed" in verification and "probable" in verification

    queries = db.queries_for_scan(result.scan_id)
    assert len(queries) == result.summary.queries
    assert {query["status"] for query in queries} == {"ok"}

    log_text = (result.results_dir / "scan.log").read_text()
    assert "InstaTrace scan" in log_text
    assert "module posts" in log_text

    html = result.report_path.read_text()
    assert "cyber_owl_demo" in html
    assert any(event == "stage" for event, _ in events)
    assert any(event == "reports" for event, _ in events)


async def test_profile_module_records_public_profile(config, db, fake_provider, fake_profile, fake_client) -> None:
    _provider, configure = fake_provider
    configure(lambda query: [])
    fake_client()
    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["profile"], depth="quick"))
    rows = db.urls_for_scan(result.scan_id, "cyber_owl_demo")
    profile_rows = [row for row in rows if row["category"] == "profile"]
    assert profile_rows
    assert all(row["verification"] == "confirmed" for row in profile_rows)
    assert any(row["category"] == "external" for row in rows)


async def test_manual_engine_creates_dorks_only(config, db, fake_provider, fake_client) -> None:
    fake_client()
    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["posts"], engines=["manual"]))
    assert result.summary.status in {"completed", "partial"}
    assert result.summary.queries > 0
    queries = db.queries_for_scan(result.scan_id)
    assert all(query["status"] == "manual" for query in queries)
    assert (result.results_dir / "dorks.txt").exists()
    assert result.summary.urls_total == 0


async def test_blocked_provider_is_reported(config, db, fake_provider, fake_client) -> None:
    _provider, configure = fake_provider
    configure([], status="blocked", error="CAPTCHA required")
    fake_client()
    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["posts"]))
    assert result.summary.queries_failed > 0
    assert result.summary.status == "partial"
    scan = db.get_scan(result.scan_id)
    assert "blocked" in (scan["notes"] or "").lower()
    assert "CAPTCHA" in (result.results_dir / "scan.log").read_text()


async def test_empty_results_get_actionable_note(config, db, fake_provider, fake_client) -> None:
    _provider, configure = fake_provider
    configure(lambda query: [])
    fake_client()
    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["posts"]))
    assert result.summary.urls_total == 0
    notes = db.get_scan(result.scan_id)["notes"]
    assert "No public URLs were discovered" in notes


async def test_unknown_module_raises(config, db) -> None:
    scanner = Scanner(config, db=db)
    with pytest.raises(ScannerError):
        await scanner.run(options(["not_a_module"]))


async def test_import_modules_offline(config, db, fake_client) -> None:
    fake_client()
    scanner = Scanner(config, db=db)
    result = await scanner.run(
        options(
            ["liked", "comment_import"],
            engines=["manual"],
            import_files={
                "liked": fixture_path("liked_posts.json"),
                "comment_import": fixture_path("export/comments/post_comments_1.json"),
            },
        )
    )
    assert result.summary.liked == 2
    assert result.summary.comments == 1
    liked_links = (result.results_dir / "liked_post_links.txt").read_text()
    assert "https://www.instagram.com/p/DEMOpost001/" in liked_links
    commented = (result.results_dir / "commented_post_links.txt").read_text()
    assert "https://www.instagram.com/p/DEMOpost003/" in commented
    comments_json = (result.results_dir / "public_comments.json").read_text()
    assert "Great breakdown of OSINT hygiene!" in comments_json
    assert db.imports_for_user("cyber_owl_demo")


async def test_import_module_without_file_is_skipped(config, db, fake_client) -> None:
    fake_client()
    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["liked"], engines=["manual"]))
    assert any(outcome.status == "skipped" for outcome in result.outcomes)
    assert result.summary.status == "partial"
    notes = db.get_scan(result.scan_id)["notes"]
    assert "Download your data" in notes


async def test_resume_skips_completed_queries(config, db, fake_provider, fake_client) -> None:
    provider_cls, configure = fake_provider
    configure(hits_for)
    fake_client()

    workspace = ScanWorkspace(config.output_dir, "cyber_owl_demo")
    previous_id = db.start_scan(
        "cyber_owl_demo",
        engine="fake",
        depth="quick",
        modules=["posts"],
        results_dir=str(workspace.directory),
    )
    from instatrace.dorks import render_queries

    first_query = render_queries("cyber_owl_demo", ["posts"])[0][1]
    db.record_query(previous_id, engine="fake", module="posts", query=first_query, status="ok", result_count=1)

    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["posts"], resume=True))
    assert result.resumed is True
    assert result.scan_id == previous_id
    assert first_query not in provider_cls.instances[0].calls
    assert len(provider_cls.instances[0].calls) == len(render_queries("cyber_owl_demo", ["posts"])) - 1
    assert db.get_scan(previous_id)["status"] == "completed"


async def test_archive_previous_results(config, db, fake_provider, fake_profile, fake_client) -> None:
    _provider, configure = fake_provider
    configure(lambda query: [])
    fake_client()
    workspace = ScanWorkspace(config.output_dir, "cyber_owl_demo")
    workspace.prepare(archive=False)
    workspace.write_text("report.html", "<html>old scan</html>")

    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["posts"]))
    archive_root = workspace.directory / "archive"
    assert archive_root.exists()
    archived = list(archive_root.iterdir())
    assert archived and (archived[0] / "report.html").read_text() == "<html>old scan</html>"
    assert "old scan" not in (result.results_dir / "report.html").read_text()


async def test_url_module_carries_forward_and_checks_links(config, db, fake_provider, fake_client) -> None:
    _provider, configure = fake_provider
    configure(lambda query: [])
    fake_client(lambda request: httpx.Response(200, text="<html>available</html>"))

    workspace = ScanWorkspace(config.output_dir, "cyber_owl_demo")
    previous = db.start_scan("cyber_owl_demo", engine="fake", results_dir=str(workspace.directory))
    item = make_discovered_url(
        "https://www.instagram.com/p/OLDPOST1/", target="cyber_owl_demo", module="posts"
    )
    db.add_url(previous, "cyber_owl_demo", item)
    db.finish_scan(previous, "completed")

    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["urls"], validate_network=True))
    rows = db.urls_for_scan(result.scan_id, "cyber_owl_demo")
    assert rows
    assert any(row["status"] == "available" for row in rows)
    assert any("carried" in note.lower() for note in result.summary.notes)


async def test_plugins_are_loaded(config, db, fake_provider, fake_client, tmp_path) -> None:
    plugin_dir = config.root / "modules"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "custom.py").write_text(
        "from instatrace.context import ModuleOutcome, ScanContext\n"
        "from instatrace.modules.base import BaseModule\n"
        "class CustomModule(BaseModule):\n"
        "    name = 'custom_probe'\n"
        "    label = 'Custom probe'\n"
        "    async def run(self, ctx: ScanContext) -> ModuleOutcome:\n"
        "        outcome = await ctx.run_queries('custom_probe', ['site:instagram.com \"{u}\"'.format(u=ctx.username)])\n"
        "        return ctx.finish_outcome(outcome)\n"
        "MODULE = CustomModule()\n",
        encoding="utf-8",
    )
    _provider, configure = fake_provider
    configure(lambda query: [])
    fake_client()
    scanner = Scanner(config, db=db)
    result = await scanner.run(options(["custom_probe"]))
    assert result.scan_id > 0
    assert any(query["engine"] == "fake" for query in db.queries_for_scan(result.scan_id))
