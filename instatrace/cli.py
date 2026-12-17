"""InstaTrace command line interface and interactive menu."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from . import (
    APP_NAME,
    DEVELOPER,
    GITHUB_URL,
    __version__,
    ui,
)
from .config import (
    DEPTHS,
    AppConfig,
    ConfigError,
    default_config_path,
    init_config,
    load_config,
    resolve_depth,
    set_config_value,
)
from .context import ScanOptions
from .database import Database
from .dorks import build_dorks, dorks_as_text, expand_modules
from .http import HttpSettings, RateLimiter, build_client
from .importer import ImportError_, import_export, infer_username_from_filename
from .intake import (
    IntakeError,
    load_manual_source,
    parse_manual_source,
    store_urls,
)
from .modules.url_module import check_public_url
from .report import ReportError, ReportGenerator, regenerate
from .scanner import Scanner, ScannerError
from .services import store_parsed_import
from .utils import ValidationError, scan_stamp, unique_path, validate_username
from .workspace import ScanWorkspace

app = typer.Typer(
    name="instatrace",
    add_completion=False,
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
    help=(
        "InstaTrace OSINT — public Instagram information discovery. "
        "Collects only public or explicitly authorized data."
    ),
)

console = Console()
err_console = Console(stderr=True)


# --------------------------------------------------------------------- utils
def _version_callback(value: bool) -> None:
    if value:
        console.print(
            f"[bold cyan]{APP_NAME}[/] [white]v{__version__}[/] · "
            f"by {DEVELOPER} · {GITHUB_URL}"
        )
        raise typer.Exit()


def _fail(message: str, code: int = 1) -> None:
    ui.error(err_console, message)
    raise typer.Exit(code)


def _resolve_config(
    config_path: Path | None = None,
    output_dir: Path | None = None,
    db_path: Path | None = None,
) -> AppConfig:
    overrides: dict[str, Any] = {}
    if output_dir is not None:
        overrides["output_dir"] = output_dir
    if db_path is not None:
        overrides["database_path"] = db_path
    try:
        config = load_config(config_path, overrides=overrides)
    except ConfigError as exc:
        _fail(str(exc))
        raise  # pragma: no cover - _fail always raises
    for warning in config.warnings:
        ui.warning(console, warning)
    return config


def _split_values(values: list[str] | None) -> list[str]:
    """Flatten repeated and comma-separated CLI values."""
    result: list[str] = []
    for value in values or []:
        for part in str(value).replace(",", " ").split():
            cleaned = part.strip()
            if cleaned and cleaned not in result:
                result.append(cleaned)
    return result


def _interactive() -> bool:
    try:
        return sys.stdin.isatty()
    except (ValueError, OSError):  # pragma: no cover
        return False


def _emitter(verbose: bool = True) -> Callable[[str, str, dict[str, Any]], None]:
    printed = {"reports": False}

    def emit(event: str, message: str, data: dict[str, Any]) -> None:
        if event == "stage":
            console.rule(f"[bold cyan]{message}[/]", style="cyan")
        elif event == "query":
            if verbose:
                console.print(f"[dim]  · {message}[/]")
        elif event == "warning":
            ui.warning(console, message)
        elif event == "info":
            ui.info(console, message)
        elif event == "manual":
            urls = data.get("urls") or []
            ui.info(console, "Manual mode: open these dork URLs in your browser")
            for url in urls[:12]:
                console.print(f"    [blue]{url}[/]")
            if len(urls) > 12:
                console.print(f"    [dim]… {len(urls) - 12} more in dorks.txt[/]")
        elif event == "reports":
            files = data.get("files") or {}
            if files and not printed["reports"]:
                console.print()
                for name, path in files.items():
                    console.print(f"  [green]✓[/] [white]{name}[/] → [dim]{path}[/]")
                printed["reports"] = True

    return emit


def _ensure_username(console_: Console, username: str | None, prompt: bool = True) -> str:
    if username:
        try:
            return validate_username(username)
        except ValidationError as exc:
            _fail(str(exc), code=2)
    if prompt and _interactive():
        value = ui.ask_username(console_)
        if value is None:
            raise typer.Exit(0)
        return value
    _fail("A username is required. Use --username example.", code=2)
    raise typer.Exit(2)  # pragma: no cover


def _execute_scan(
    config: AppConfig,
    db: Database,
    options: ScanOptions,
    *,
    verbose: bool = True,
    open_report: bool = False,
) -> Any:
    scanner = Scanner(config, db=db, emit=_emitter(verbose))
    try:
        result = asyncio.run(scanner.run(options))
    except ScannerError as exc:
        _fail(str(exc))
        raise
    except KeyboardInterrupt as exc:  # pragma: no cover - Ctrl+C path
        ui.warning(console, "Scan interrupted. Re-run with --resume to continue it.")
        raise typer.Exit(130) from exc
    ui.render_summary(console, result.summary, result.files.values())
    if result.resumed:
        ui.info(console, "This run resumed an interrupted scan.")
    if any(outcome.status == "failed" for outcome in result.outcomes):
        ui.warning(
            console,
            "Some modules failed; see scan.log in the results folder for details.",
        )
    if open_report and result.report_path:
        _open_report(Path(result.report_path))
    return result


def _open_report(path: Path) -> None:
    if not path.exists():
        ui.warning(console, f"Report not found: {path}")
        return
    if ui.open_in_browser(path):
        ui.success(console, f"Opened {path}")
    else:
        ui.info(console, f"Open this file in a browser: {path}")


def _require_scan(db: Database, username: str | None, scan_id: int | None) -> tuple[int, str]:
    if scan_id is not None:
        row = db.get_scan(scan_id)
        if row is None:
            _fail(f"Scan #{scan_id} does not exist.", code=2)
        return int(row["id"]), str(row["username"])
    if username is None:
        _fail("Provide --username or --scan-id.", code=2)
    target = _ensure_username(console, username, prompt=False)
    row = db.latest_scan(target)
    if row is None:
        _fail(f"No scans found for @{target}. Run `instatrace scan --username {target}` first.", code=2)
    return int(row["id"]), str(row["username"])


# ------------------------------------------------------------------ commands
@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
) -> None:
    """Launch InstaTrace. Run without a subcommand for the interactive menu."""
    if ctx.invoked_subcommand is not None:
        return
    ui.banner(console)
    _interactive_menu(console)


@app.command("scan")
def scan_command(
    username: str | None = typer.Option(None, "--username", "-u", help="Instagram username."),
    module: list[str] | None = typer.Option(
        None, "--module", "-m", help="Module(s): profile, posts, reels, mentions, comments, hashtags, external, liked, comment_import, urls, dorks, all."
    ),
    engine: list[str] | None = typer.Option(
        None, "--engine", "-e", help="Search engine(s): duckduckgo, bing, mojeek, google, brave, serpapi, manual."
    ),
    depth: str | None = typer.Option(
        None, "--depth", "-d", help=f"Search depth: {', '.join(DEPTHS)}."
    ),
    output_format: list[str] | None = typer.Option(
        None, "--format", "-f", help="Report format(s): html, csv, json, all."
    ),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o", help="Results directory."),
    db_path: Path | None = typer.Option(None, "--db", help="SQLite database path."),
    config_path: Path | None = typer.Option(None, "--config", help="Config file path."),
    resume: bool = typer.Option(False, "--resume", help="Resume an interrupted scan."),
    check_links: bool = typer.Option(
        False, "--check-links", help="Probe public reachability of discovered URLs."
    ),
    open_report: bool = typer.Option(False, "--open/--no-open", help="Open the HTML report."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress per-query output."),
    import_file: list[Path] | None = typer.Option(
        None, "--import-file", help="Instagram export (.zip/.json/.html) for likes and comments."
    ),
    liked_file: Path | None = typer.Option(None, "--liked-file", help="Export file for likes only."),
    comments_file: Path | None = typer.Option(
        None, "--comments-file", help="Export file for comments only."
    ),
) -> None:
    """Run a discovery scan for one username."""
    config = _resolve_config(config_path, output_dir, db_path)
    target = _ensure_username(console, username)

    selected = _split_values(module) or ["all"]
    engines = _split_values(engine) or list(config.providers)
    formats = _split_values(output_format) or ["html"]
    depth_name, _ = resolve_depth(depth or config.default_depth)
    if depth and depth.lower() not in DEPTHS:
        ui.warning(console, f"Unknown depth '{depth}', using '{depth_name}'.")

    import_files: dict[str, Path] = {}
    for path in import_file or []:
        import_files["liked"] = path
        import_files["comment_import"] = path
    if liked_file:
        import_files["liked"] = liked_file
    if comments_file:
        import_files["comment_import"] = comments_file
    for _key, path in list(import_files.items()):
        if not Path(path).expanduser().exists():
            _fail(f"Import file not found: {path}", code=2)

    options = ScanOptions(
        username=target,
        modules=selected,
        engines=engines,
        depth=depth_name,
        formats=formats,
        resume=resume,
        validate_network=check_links,
        import_files={key: Path(value).expanduser() for key, value in import_files.items()},
    )

    console.print(
        Panel(
            f"[bold white]@{target}[/] · engines: [cyan]{', '.join(engines)}[/] · "
            f"depth: [cyan]{depth_name}[/]\n"
            f"modules: [cyan]{', '.join(selected)}[/] · formats: [cyan]{', '.join(formats)}[/]",
            title="[bold cyan]SCAN[/]",
            border_style="cyan",
            box=box.ROUNDED,
        )
    )

    with Database(config.database()) as db:
        _execute_scan(config, db, options, verbose=not quiet, open_report=open_report)


@app.command("dorks")
def dorks_command(
    username: str | None = typer.Option(None, "--username", "-u"),
    module: list[str] | None = typer.Option(None, "--module", "-m"),
    engine: list[str] | None = typer.Option(None, "--engine", "-e"),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    config_path: Path | None = typer.Option(None, "--config"),
    open_links: bool = typer.Option(False, "--open-links", help="Open dork URLs in a browser."),
    limit: int = typer.Option(10, "--limit", help="Maximum URLs to open with --open-links."),
) -> None:
    """Generate dork queries (and ready-to-open engine URLs) without scanning."""
    config = _resolve_config(config_path, output_dir)
    target = _ensure_username(console, username)
    try:
        selected = expand_modules(module or ["dorks"])
    except ValueError as exc:
        _fail(str(exc), code=2)
        raise
    engines = _split_values(engine) or list(config.providers)
    dork_set = build_dorks(target, selected, engines, config)
    text = dorks_as_text(dork_set)
    workspace = ScanWorkspace(config.output_dir, target)
    workspace.prepare(archive=False)
    path = workspace.write_text("dorks.txt", text)
    ui.render_dorks(console, text)
    ui.success(console, f"Saved {len(dork_set)} dork entries to {path}")
    if open_links:
        opened = 0
        for dork in dork_set.dorks:
            if not dork.url:
                continue
            ui.info(console, f"Opening {dork.url}")
            _open_external(dork.url)
            opened += 1
            if opened >= max(1, limit):
                break


def _open_external(url: str) -> None:
    try:
        import webbrowser

        webbrowser.open(url)
    except Exception:  # pragma: no cover - headless
        ui.warning(console, f"Could not open a browser. Copy this URL: {url}")


@app.command("import")
def import_command(
    file: Path = typer.Option(..., "--file", "-F", help="Instagram export (.zip/.json/.html/folder)."),
    username: str | None = typer.Option(None, "--username", "-u"),
    kind: str = typer.Option(
        "both", "--kind", "-k", help="Which records to import: both, likes or comments."
    ),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    db_path: Path | None = typer.Option(None, "--db"),
    config_path: Path | None = typer.Option(None, "--config"),
    output_format: list[str] | None = typer.Option(None, "--format", "-f"),
    open_report: bool = typer.Option(False, "--open/--no-open"),
) -> None:
    """Import the account owner's own Instagram data export."""
    config = _resolve_config(config_path, output_dir, db_path)
    _run_import(
        config,
        file=file,
        username=username,
        kind=kind,
        formats=_split_values(output_format) or ["html"],
        open_report=open_report,
    )


def _run_import(
    config: AppConfig,
    *,
    file: Path,
    username: str | None,
    kind: str,
    formats: list[str],
    open_report: bool = False,
) -> None:
    kind = (kind or "both").lower()
    if kind not in {"both", "likes", "comments"}:
        _fail("--kind must be one of: both, likes, comments", code=2)

    export_path = Path(file).expanduser()
    if not export_path.exists():
        _fail(f"Export not found: {export_path}", code=2)

    inferred = username or infer_username_from_filename(export_path.name)
    target: str | None = None
    if inferred:
        try:
            target = validate_username(inferred)
        except ValidationError as exc:
            _fail(str(exc), code=2)
    elif _interactive():
        target = ui.ask_username(console)
    if not target:
        _fail(
            "Could not determine the account. Pass --username; InstaTrace never guesses "
            "whose export it is.",
            code=2,
        )

    try:
        result = import_export(export_path, target)
    except ImportError_ as exc:
        _fail(str(exc))
        raise

    console.print(
        Panel(
            f"[bold white]@{target}[/] ← [cyan]{export_path}[/]\n"
            f"liked: [cyan]{len(result.likes)}[/] · comments: [cyan]{len(result.comments)}[/] · "
            f"skipped: [cyan]{result.skipped}[/]",
            title="[bold cyan]AUTHORIZED EXPORT IMPORT[/]",
            border_style="cyan",
            box=box.ROUNDED,
        )
    )
    for warning_text in result.warnings:
        ui.warning(console, warning_text)

    with Database(config.database()) as db:
        stored = store_parsed_import(
            config,
            db,
            target=target,
            export_path=export_path,
            parsed=result,
            kind=kind,
            formats=formats,
        )

    ui.info(console, f"{stored.stored_comments} comment records stored")
    ui.success(
        console,
        f"Imported {stored.added_urls} new URLs and {len(stored.result.comments)} comments",
    )
    ui.render_summary(console, stored.summary, stored.files.values())
    if open_report and stored.files.get("report.html"):
        _open_report(Path(stored.files["report.html"]))


@app.command("history")
def history_command(
    limit: int = typer.Option(20, "--limit", "-n", help="Number of scans to show."),
    username: str | None = typer.Option(None, "--username", "-u"),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    db_path: Path | None = typer.Option(None, "--db"),
    config_path: Path | None = typer.Option(None, "--config"),
    as_json: bool = typer.Option(False, "--json", help="Print machine-readable JSON."),
) -> None:
    """Show scan history from the local SQLite database."""
    config = _resolve_config(config_path, output_dir, db_path)
    target = validate_username(username) if username else None
    with Database(config.database()) as db:
        rows = db.list_scans(limit=limit, username=target)
        if as_json:
            payload = []
            for row in rows:
                item = dict(row)
                item["url_count"] = db.count_urls(int(row["id"]), str(row["username"])).get("total", 0)
                payload.append(item)
            console.print_json(json.dumps(payload, default=str))
            return
        if not rows:
            ui.warning(console, "No scans recorded yet.")
            return
        enriched: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["url_count"] = db.count_urls(int(row["id"]), str(row["username"])).get("total", 0)
            enriched.append(item)
        ui.render_history(console, enriched)
        stats = db.aggregate_stats()
        console.print(
            f"\n[dim]{stats['scans']} scans · {stats['users']} accounts · "
            f"{stats['urls']} stored URLs · {stats['imports']} imports[/]"
        )


@app.command("report")
def report_command(
    username: str | None = typer.Option(None, "--username", "-u"),
    scan_id: int | None = typer.Option(None, "--scan-id", help="Regenerate a specific scan."),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    db_path: Path | None = typer.Option(None, "--db"),
    config_path: Path | None = typer.Option(None, "--config"),
    output_format: list[str] | None = typer.Option(None, "--format", "-f"),
    open_report: bool = typer.Option(False, "--open/--no-open"),
) -> None:
    """Regenerate reports for a username from stored data."""
    config = _resolve_config(config_path, output_dir, db_path)
    with Database(config.database()) as db:
        target_scan, target_user = _require_scan(db, username, scan_id)
        try:
            files = regenerate(
                config, db, target_scan, formats=_split_values(output_format) or ["html"]
            )
        except ReportError as exc:
            _fail(str(exc))
            raise
        ui.success(console, f"Reports regenerated for @{target_user} (scan #{target_scan})")
        for name, path in files.items():
            console.print(f"  [green]✓[/] {name} → [dim]{path}[/]")
        if open_report and files.get("report.html"):
            _open_report(Path(files["report.html"]))


@app.command("export")
def export_command(
    username: str | None = typer.Option(None, "--username", "-u"),
    scan_id: int | None = typer.Option(None, "--scan-id"),
    fmt: str = typer.Option("csv", "--format", "-f", help="csv, json, html or txt."),
    output: Path | None = typer.Option(None, "--output", "-O", help="Destination file."),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    db_path: Path | None = typer.Option(None, "--db"),
    config_path: Path | None = typer.Option(None, "--config"),
) -> None:
    """Export a scan's collected URLs to CSV, JSON, HTML or TXT."""
    config = _resolve_config(config_path, output_dir, db_path)
    if fmt.lower() not in {"csv", "json", "html", "txt"}:
        _fail("--format must be one of: csv, json, html, txt", code=2)
    with Database(config.database()) as db:
        target_scan, target_user = _require_scan(db, username, scan_id)
        generator = ReportGenerator(config, db)
        try:
            content = generator.export(target_scan, fmt)
        except ReportError as exc:
            _fail(str(exc))
            raise
        if output is None:
            target_dir = config.user_results_dir(target_user)
            suffix = {"csv": "csv", "json": "json", "html": "html", "txt": "txt"}[fmt.lower()]
            destination = unique_path(
                target_dir / f"instatrace_{target_user}_{scan_stamp()}.{suffix}"
            )
        else:
            destination = Path(output).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        ui.success(console, f"Exported scan #{target_scan} to {destination}")


@app.command("validate")
def validate_command(
    username: str | None = typer.Option(None, "--username", "-u"),
    check_links: bool = typer.Option(
        False, "--check-links", help="Probe public reachability (network requests)."
    ),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    db_path: Path | None = typer.Option(None, "--db"),
    config_path: Path | None = typer.Option(None, "--config"),
) -> None:
    """Re-validate and (optionally) probe stored URLs for one username."""
    config = _resolve_config(config_path, output_dir, db_path)
    target = _ensure_username(console, username)
    with Database(config.database()) as db:
        scan = db.latest_scan(target)
        if scan is None:
            _fail(f"No scans found for @{target}.", code=2)
        rows = db.urls_for_scan(int(scan["id"]), target)
        if not rows:
            ui.warning(console, "No stored URLs to validate.")
            return
        reclassified = 0
        from .extract import classify_instagram_url

        for row in rows:
            info = classify_instagram_url(str(row["normalized_url"]))
            if info and (
                info["category"] != row["category"]
                or info["shortcode"] != row["shortcode"]
                or info["owner_username"] != row["owner_username"]
            ):
                db.update_url_classification(
                    int(row["id"]),
                    category=info["category"] or row["category"],
                    shortcode=info["shortcode"],
                    owner_username=info["owner_username"],
                )
                reclassified += 1
        ui.info(console, f"Structurally validated {len(rows)} URLs; {reclassified} reclassified")

        if check_links:
            targets = [
                row
                for row in rows
                if row["category"] in {"profile", "post", "reel", "igtv", "story", "hashtag"}
            ]
            asyncio.run(_probe_urls(config, db, targets))
        files = regenerate(config, db, int(scan["id"]), formats=["html"])
        ui.render_url_table(console, db.urls_for_scan(int(scan["id"]), target), limit=15)
        ui.success(console, f"Report refreshed: {files.get('report.html')}")


async def _probe_urls(config: AppConfig, db: Database, rows: list[dict[str, Any]]) -> None:
    client = build_client(HttpSettings.from_config(config))
    limiter = RateLimiter(config.rate_limit, burst=1)
    counts = {"available": 0, "unavailable": 0, "restricted": 0, "login_wall": 0, "error": 0}
    try:
        for row in rows:
            status, code = await check_public_url(
                client, str(row["normalized_url"]), retries=1, rate_limiter=limiter
            )
            db.set_url_status(int(row["id"]), status, code)
            counts[status] = counts.get(status, 0) + 1
            console.print(f"[dim]  · {row['normalized_url']} → {status}[/]")
    finally:
        await client.aclose()
    ui.info(
        console,
        "Reachability: " + ", ".join(f"{key}={value}" for key, value in counts.items()),
    )


@app.command("extract")
def extract_command(
    username: str | None = typer.Option(None, "--username", "-u"),
    file: Path | None = typer.Option(None, "--file", "-F", help="Saved HTML/TXT/JSON with URLs."),
    text: str | None = typer.Option(None, "--text", "-t", help="URLs pasted on the command line."),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    db_path: Path | None = typer.Option(None, "--db"),
    config_path: Path | None = typer.Option(None, "--config"),
) -> None:
    """Extract Instagram URLs from pasted text or a saved page and store them."""
    config = _resolve_config(config_path, output_dir, db_path)
    target = _ensure_username(console, username)
    if not file and not text:
        _fail("Provide --file or --text.", code=2)

    try:
        if file:
            items = load_manual_source(file, target)
            source_label = str(file)
        else:
            items = parse_manual_source(text or "", target, source_label="cli --text")
            source_label = "cli --text"
    except IntakeError as exc:
        _fail(str(exc))

    if not items:
        ui.warning(console, f"No Instagram URLs found in {source_label}.")
        return

    with Database(config.database()) as db:
        scan_id, added = store_urls(db, config, target, items)
        files = regenerate(config, db, scan_id, formats=["html"])
        rows = db.urls_for_scan(scan_id, target)
        ui.render_url_table(console, rows, limit=20)
        ui.success(console, f"Stored {added} new URLs (of {len(items)} extracted) in scan #{scan_id}")
        console.print(f"  [green]✓[/] {files.get('report.html')}")


@app.command("web")
def web_command(
    host: str | None = typer.Option(
        None, "--host", help="Bind address (default 127.0.0.1; remote binds require a token)."
    ),
    port: int | None = typer.Option(
        None, "--port", "-p", help="Port for the dashboard (default 8080)."
    ),
    token: str | None = typer.Option(
        None, "--token", help="Access token. Generated automatically for non-loopback binds."
    ),
    open_browser: bool = typer.Option(
        False, "--open/--no-open", help="Open the dashboard in the default browser."
    ),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o", help="Results directory."),
    db_path: Path | None = typer.Option(None, "--db", help="SQLite database path."),
    config_path: Path | None = typer.Option(None, "--config", help="Config file path."),
) -> None:
    """Launch the local web dashboard and print its address."""
    config = _resolve_config(config_path, output_dir, db_path)
    if token:
        os.environ["INSTATRACE_WEB_TOKEN"] = token
    try:
        from .web.app import serve
    except ModuleNotFoundError as exc:  # pragma: no cover - optional extras missing
        _fail(
            "The web dashboard needs FastAPI and uvicorn. "
            f"Install them with: pip install -e . ({exc})",
            code=1,
        )
        raise
    try:
        serve(
            config,
            host=host,
            port=port,
            open_browser=open_browser,
        )
    except KeyboardInterrupt:  # pragma: no cover - Ctrl+C shutdown
        console.print()
        ui.info(console, "Dashboard stopped.")


@app.command("serve", hidden=True)
def serve_command(
    host: str | None = typer.Option(None, "--host"),
    port: int | None = typer.Option(None, "--port", "-p"),
    token: str | None = typer.Option(None, "--token"),
    open_browser: bool = typer.Option(False, "--open/--no-open"),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o"),
    db_path: Path | None = typer.Option(None, "--db"),
    config_path: Path | None = typer.Option(None, "--config"),
) -> None:
    """Alias for ``instatrace web``."""
    web_command(
        host=host,
        port=port,
        token=token,
        open_browser=open_browser,
        output_dir=output_dir,
        db_path=db_path,
        config_path=config_path,
    )


@app.command("providers")
def providers_command(
    config_path: Path | None = typer.Option(None, "--config"),
) -> None:
    """Show availability of every search provider."""
    config = _resolve_config(config_path)
    ui.render_providers(console, config)
    console.print(
        "\n[dim]Key-free providers may serve CAPTCHAs; InstaTrace never bypasses them. "
        "Add API keys via environment variables for higher reliability.[/]"
    )


@app.command("config")
def config_command(
    init: bool = typer.Option(False, "--init", help="Create config/config.toml."),
    show: bool = typer.Option(False, "--show", help="Print effective configuration."),
    set_value: str | None = typer.Option(
        None, "--set", help="Set a value, e.g. --set search.default_depth=deep"
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite an existing config."),
    path: Path | None = typer.Option(None, "--path", help="Config file location."),
) -> None:
    """Initialise, inspect or update the configuration file."""
    target = Path(path).expanduser() if path else default_config_path()
    if init:
        created_path, created = init_config(target, overwrite=overwrite)
        if created:
            ui.success(console, f"Created {created_path} (permissions 0600)")
        else:
            ui.warning(console, f"Config already exists: {created_path} (use --overwrite)")
        return
    if set_value:
        key, separator, value = set_value.partition("=")
        if not separator:
            _fail("Use --set section.key=value", code=2)
        parsed: Any = value.strip()
        lowered = str(parsed).lower()
        if lowered in {"true", "false"}:
            parsed = lowered == "true"
        else:
            try:
                parsed = int(str(parsed))
            except ValueError:
                try:
                    parsed = float(str(parsed))
                except ValueError:
                    parsed = [part.strip() for part in str(parsed).split(",")] if "," in str(parsed) else parsed
        try:
            written = set_config_value(target, key.strip(), parsed)
        except ConfigError as exc:
            _fail(str(exc))
            raise
        ui.success(console, f"Updated {key.strip()} in {written}")

    config = _resolve_config(target)
    table = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", border_style="cyan")
    table.add_column("Setting", style="bold white")
    table.add_column("Value", style="cyan")
    for key, value in config.to_public_dict().items():
        if key == "api_keys":
            rendered = ", ".join(f"{k}={v or 'unset'}" for k, v in value.items()) or "none"
        elif isinstance(value, list):
            rendered = ", ".join(str(item) for item in value)
        else:
            rendered = str(value)
        table.add_row(key, rendered)
    console.print(table)
    if not show and not init and not set_value:
        ui.tip(console, "Use --init to create a config, --set section.key=value to change one.")


@app.command("menu")
def menu_command() -> None:
    """Open the interactive menu."""
    ui.banner(console)
    _interactive_menu(console)


def _launch_web(console_: Console, config: AppConfig) -> None:
    """Start the dashboard from the interactive menu."""
    try:
        from .web.app import serve
    except ModuleNotFoundError:  # pragma: no cover - optional extras missing
        ui.error(console_, "FastAPI/uvicorn are not installed. Run: pip install -e .")
        return
    console_.print()
    ui.info(console_, "Starting the dashboard — press Ctrl+C to stop it and return to the menu.")
    try:
        serve(config)
    except KeyboardInterrupt:  # pragma: no cover - Ctrl+C shutdown
        console_.print()
        ui.info(console_, "Dashboard stopped.")


# --------------------------------------------------------- interactive menu
def _interactive_menu(console_: Console) -> None:
    """Interactive menu loop; options 1–12 match v1, option 13 opens the web UI."""
    config = _resolve_config()
    actions: dict[str, Callable[[Console], None]] = {
        "profile": lambda c: _interactive_scan(c, config, ["profile"]),
        "dorks": lambda c: _interactive_dorks(c, config),
        "posts": lambda c: _interactive_scan(c, config, ["posts"]),
        "reels": lambda c: _interactive_scan(c, config, ["reels"]),
        "mentions": lambda c: _interactive_scan(c, config, ["mentions"]),
        "comments": lambda c: _interactive_scan(c, config, ["comments"]),
        "liked": lambda c: _interactive_import(c, config, "likes"),
        "comment_import": lambda c: _interactive_import(c, config, "comments"),
        "urls": lambda c: _interactive_urls(c, config),
        "all": lambda c: _interactive_scan(c, config, ["all"], offer_imports=True),
        "reports": lambda c: _interactive_reports(c, config),
        "web": lambda c: _launch_web(c, config),
    }
    mapping = {key: action for key, action, _label in ui.MENU_OPTIONS}
    while True:
        ui.render_menu(console_)
        try:
            choice = ui.ask_choice(console_, "Choose an option", "12")
        except (EOFError, KeyboardInterrupt):
            console_.print("\n[bold cyan]Stay ethical. Happy researching.[/]\n")
            return
        action = mapping.get(choice.strip())
        if action is None:
            ui.error(console_, "Invalid option. Choose a number from the menu.")
            continue
        if action == "exit":
            console_.print("\n[bold cyan]Stay ethical. Happy researching.[/]\n")
            return
        handler = actions.get(action)
        if handler is None:  # pragma: no cover - defensive
            continue
        try:
            handler(console_)
        except typer.Exit:
            continue
        except KeyboardInterrupt:
            console_.print("\n[dim]Cancelled.[/]")
        except Exception as exc:  # keep the menu alive on any failure
            ui.error(console_, f"{type(exc).__name__}: {exc}")
            if _interactive():
                from rich.prompt import Confirm

                if Confirm.ask("Show traceback?", default=False, console=console_):
                    raise
        console_.print()
        try:
            Prompt.ask("[dim]Press Enter to return to the menu[/]", default="", console=console_)
        except (EOFError, KeyboardInterrupt):
            console_.print("[bold cyan]Stay ethical. Happy researching.[/]\n")
            return


def _interactive_scan(
    console_: Console,
    config: AppConfig,
    modules: list[str],
    offer_imports: bool = False,
) -> None:
    target = ui.ask_username(console_)
    if target is None:
        return
    engines = ui.ask_engine(console_, config)
    depth = ui.ask_depth(console_, config.default_depth)
    formats = ui.ask_format(console_)
    out_dir = ui.ask_output_dir(console_, config)
    cfg = config.with_overrides(output_dir=out_dir)

    import_files: dict[str, Path] = {}
    wants_import = offer_imports or any(name in modules for name in ("liked", "comment_import"))
    if wants_import and ui.confirm(console_, "Attach your own Instagram data export?", default=False):
        path = ui.ask_export_file(console_)
        if path is not None:
            import_files["liked"] = path
            import_files["comment_import"] = path

    options = ScanOptions(
        username=target,
        modules=modules,
        engines=engines,
        depth=depth,
        formats=formats,
        import_files=import_files,
    )
    console_.print()
    with Database(cfg.database()) as db:
        result = _execute_scan(
            cfg,
            db,
            options,
            open_report=cfg.open_reports and ui.confirm(console_, "Open the HTML report now?", default=True),
        )
    if result.report_path and not cfg.open_reports:
        ui.tip(console_, f"Report: {result.report_path}")


def _interactive_dorks(console_: Console, config: AppConfig) -> None:
    target = ui.ask_username(console_)
    if target is None:
        return
    engines = ui.ask_engine(console_, config)
    depth = ui.ask_depth(console_, config.default_depth)
    formats = ui.ask_format(console_)
    out_dir = ui.ask_output_dir(console_, config)
    cfg = config.with_overrides(output_dir=out_dir)

    dork_set = build_dorks(target, ["dorks"], engines, cfg)
    text = dorks_as_text(dork_set)
    workspace = ScanWorkspace(cfg.output_dir, target)
    workspace.prepare(archive=False)
    path = workspace.write_text("dorks.txt", text)
    ui.render_dorks(console_, text)
    ui.success(console_, f"Saved {len(dork_set)} dork entries to {path}")

    if not ui.confirm(console_, "Run these dork searches now?", default=True):
        return
    options = ScanOptions(
        username=target,
        modules=["dorks"],
        engines=engines,
        depth=depth,
        formats=formats,
    )
    with Database(cfg.database()) as db:
        _execute_scan(cfg, db, options)


def _interactive_import(console_: Console, config: AppConfig, kind: str) -> None:
    path = ui.ask_export_file(console_)
    if path is None:
        return
    inferred = infer_username_from_filename(path.name)
    target: str | None = None
    if inferred:
        ui.info(console_, f"Detected account @{inferred} from the archive name")
        if not ui.confirm(console_, "Use this account?", default=True):
            target = ui.ask_username(console_)
        else:
            target = inferred
    else:
        target = ui.ask_username(console_)
    if not target:
        return
    formats = ui.ask_format(console_)
    out_dir = ui.ask_output_dir(console_, config)
    cfg = config.with_overrides(output_dir=out_dir)
    console_.print()
    _run_import(
        cfg,
        file=path,
        username=target,
        kind=kind,
        formats=formats,
        open_report=ui.confirm(console_, "Open the HTML report now?", default=False),
    )


def _interactive_urls(console_: Console, config: AppConfig) -> None:
    target = ui.ask_username(console_)
    if target is None:
        return
    choice = ui.ask_choice(
        console_,
        "1) re-validate stored URLs  2) paste URLs  3) load a saved page/file",
        "1",
    )
    out_dir = ui.ask_output_dir(console_, config)
    cfg = config.with_overrides(output_dir=out_dir)

    if choice.strip() == "2":
        console_.print("[dim]Paste URLs one per line. Finish with an empty line.[/]")
        lines: list[str] = []
        while True:
            line = Prompt.ask("[cyan]URL[/]", default="", console=console_, show_default=False)
            if not line.strip():
                break
            lines.append(line.strip())
        items = parse_manual_source("\n".join(lines), target, source_label="interactive paste")
        if not items:
            ui.warning(console_, "No Instagram URLs detected.")
            return
        with Database(cfg.database()) as db:
            scan_id, added = store_urls(db, cfg, target, items)
            files = regenerate(cfg, db, scan_id, formats=["html"])
            ui.render_url_table(console_, db.urls_for_scan(scan_id, target), limit=20)
            ui.success(console_, f"Stored {added} new URLs in scan #{scan_id}")
            console_.print(f"  [green]✓[/] {files.get('report.html')}")
        return

    if choice.strip() == "3":
        path = ui.ask_export_file(console_)
        if path is None:
            return
        try:
            items = load_manual_source(path, target)
        except IntakeError as exc:
            ui.error(console_, str(exc))
            return
        if not items:
            ui.warning(console_, "No Instagram URLs found in that file.")
            return
        with Database(cfg.database()) as db:
            scan_id, added = store_urls(db, cfg, target, items)
            files = regenerate(cfg, db, scan_id, formats=["html"])
            ui.render_url_table(console_, db.urls_for_scan(scan_id, target), limit=20)
            ui.success(console_, f"Stored {added} new URLs (of {len(items)}) in scan #{scan_id}")
            console_.print(f"  [green]✓[/] {files.get('report.html')}")
        return

    check_links = ui.confirm(
        console_, "Check public reachability online (slower, network requests)?", default=False
    )
    with Database(cfg.database()) as db:
        scan = db.latest_scan(target)
        if scan is None:
            ui.warning(console_, f"No scans found for @{target}.")
            return
        rows = db.urls_for_scan(int(scan["id"]), target)
        from .extract import classify_instagram_url

        reclassified = 0
        for row in rows:
            info = classify_instagram_url(str(row["normalized_url"]))
            if info and (
                info["category"] != row["category"]
                or info["shortcode"] != row["shortcode"]
                or info["owner_username"] != row["owner_username"]
            ):
                db.update_url_classification(
                    int(row["id"]),
                    category=info["category"] or row["category"],
                    shortcode=info["shortcode"],
                    owner_username=info["owner_username"],
                )
                reclassified += 1
        ui.info(console_, f"Validated {len(rows)} URLs; {reclassified} reclassified")
        if check_links:
            targets = [
                row
                for row in rows
                if row["category"] in {"profile", "post", "reel", "igtv", "story", "hashtag"}
            ]
            asyncio.run(_probe_urls(cfg, db, targets))
        files = regenerate(cfg, db, int(scan["id"]), formats=["html"])
        ui.render_url_table(console_, db.urls_for_scan(int(scan["id"]), target), limit=20)
        ui.success(console_, f"Report refreshed: {files.get('report.html')}")


def _interactive_reports(console_: Console, config: AppConfig) -> None:
    with Database(config.database()) as db:
        rows = db.list_scans(limit=30)
        if not rows:
            ui.warning(console_, "No scans recorded yet. Run a scan first.")
            return
        enriched: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["url_count"] = db.count_urls(int(row["id"]), str(row["username"])).get("total", 0)
            enriched.append(item)
        ui.render_history(console_, enriched)

        raw = Prompt.ask(
            "[bold cyan]Username[/] [dim](blank to open the newest report)[/]",
            default="",
            console=console_,
            show_default=False,
        ).strip()
        if raw:
            try:
                target = validate_username(raw)
            except ValidationError as exc:
                ui.error(console_, str(exc))
                return
            scan = db.latest_scan(target)
        else:
            scan = rows[0]
        if scan is None:
            ui.warning(console_, "No scan found for that username.")
            return
        scan_id = int(scan["id"])
        report_path = Path(str(dict(scan).get("report_path") or "")) if dict(scan).get("report_path") else None
        if report_path is None or not report_path.exists():
            files = regenerate(config, db, scan_id, formats=["html"])
            report_path = Path(files["report.html"])
        console_.print()
        for name in (
            "report.html",
            "scan_results.csv",
            "profile.json",
            "public_comments.json",
            "all_links.txt",
            "scan.log",
        ):
            candidate = report_path.parent / name
            state = "[green]✓[/]" if candidate.exists() else "[dim]·[/]"
            console_.print(f"  {state} {candidate}")
        if ui.confirm(console_, "Open report.html in your browser?", default=True):
            _open_report(report_path)


def cli_entry() -> None:  # pragma: no cover - console_scripts shim
    app()


__all__ = ["app", "cli_entry", "console", "main"]
