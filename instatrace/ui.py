"""Terminal user interface: banner, menus, prompts and Rich tables."""

from __future__ import annotations

import webbrowser
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

from . import (
    APP_NAME,
    DEVELOPER,
    DISCLAIMER,
    GITHUB_URL,
    INSTAGRAM_URL,
    SUPPORT_URL,
    WEB_DASHBOARD_URL,
    __version__,
)
from .config import DEPTHS, AppConfig
from .models import ScanSummary
from .utils import ValidationError, human_number, truncate, validate_username

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

ART_STYLES = ("bright_cyan", "cyan", "bright_blue", "magenta", "bright_magenta", "bright_cyan")

MENU_OPTIONS: tuple[tuple[str, str, str], ...] = (
    ("1", "profile", "Public profile discovery"),
    ("2", "dorks", "Instagram dork search"),
    ("3", "posts", "Public post discovery"),
    ("4", "reels", "Public Reel discovery"),
    ("5", "mentions", "Public mentions and tagged content"),
    ("6", "comments", "Publicly indexed comment discovery"),
    ("7", "liked", "Authorized liked-post history import"),
    ("8", "comment_import", "Authorized comment history import"),
    ("9", "urls", "Extract and validate URLs"),
    ("10", "all", "Run all supported modules"),
    ("11", "reports", "View saved reports"),
    ("12", "exit", "Exit"),
    ("13", "web", "Launch the web dashboard"),
    ("14", "ai", "Local AI analysis of a saved scan"),
    ("15", "update", "Check for and install updates"),
)


def load_art(compact: bool = False) -> list[str]:
    name = "banner-compact.txt" if compact else "banner.txt"
    try:
        return [
            line.rstrip("\n")
            for line in (ASSETS_DIR / name).read_text(encoding="utf-8").splitlines()
        ]
    except OSError:  # pragma: no cover - assets always ship with the package
        return ["INSTATRACE OSINT"]


def banner(console: Console | None = None, compact: bool | None = None) -> Console:
    """Render the startup banner and developer card."""
    console = console or Console()
    if compact is None:
        compact = console.width < 64

    art = load_art(compact=compact)
    palette = ART_STYLES[: len(art)] if not compact else ("bright_cyan", "cyan", "magenta", "bright_magenta")
    lines = [Text(line, style=f"bold {palette[index % len(palette)]}") for index, line in enumerate(art)]

    info = Text()
    info.append(f"{APP_NAME}", style="bold bright_white")
    info.append(f"  v{__version__}\n", style="bold cyan")
    info.append("Developer  ", style="dim")
    info.append(f"{DEVELOPER}\n", style="bold white")
    info.append("GitHub     ", style="dim")
    info.append(f"{GITHUB_URL}\n", style="bright_cyan underline")
    info.append("Instagram  ", style="dim")
    info.append(f"{INSTAGRAM_URL}\n", style="bright_magenta underline")
    info.append("Support    ", style="dim")
    info.append(f"{SUPPORT_URL}\n", style="bright_yellow underline")
    info.append("Update     ", style="dim")
    try:
        from updater import UpdateManager

        summary = UpdateManager().summary()
        if summary.get("update_available"):
            info.append(
                f"v{summary.get('latest')} available — instatrace update",
                style="yellow",
            )
        elif summary.get("checked_at"):
            info.append("up to date", style="green")
        else:
            info.append("not checked — instatrace update --check", style="dim")
    except Exception:  # update status must never break the banner
        info.append("unavailable", style="dim")

    console.print()
    console.print(Group(*lines))
    console.print(
        Panel(
            info,
            border_style="cyan",
            box=box.ROUNDED,
            padding=(0, 2),
            title="[bold cyan]PUBLIC INFORMATION DISCOVERY[/]",
            subtitle=f"[dim]v{__version__} · Web dashboard · Kali Linux · Termux[/]",
        )
    )
    console.print(f"[dim italic]{DISCLAIMER}[/]")
    console.print(
        f"[dim]Web dashboard →[/] [bold cyan]{WEB_DASHBOARD_URL}[/] "
        "[dim](start it with: instatrace web)[/]\n"
    )
    return console


def section(console: Console, title: str, subtitle: str = "") -> None:
    console.print()
    console.rule(f"[bold cyan]{title}", style="cyan")
    if subtitle:
        console.print(f"[dim]{subtitle}[/]")
    console.print()


def info(console: Console, message: str) -> None:
    console.print(f"[cyan]ℹ[/] {message}")


def success(console: Console, message: str) -> None:
    console.print(f"[green]✓[/] {message}")


def warning(console: Console, message: str) -> None:
    console.print(f"[yellow]⚠[/] {message}")


def error(console: Console, message: str) -> None:
    console.print(f"[bold red]✗[/] {message}")


def tip(console: Console, message: str) -> None:
    console.print(f"[dim]→ {message}[/]")


# --------------------------------------------------------------------- menu
def render_menu(console: Console) -> None:
    table = Table(
        box=box.SIMPLE,
        show_header=True,
        header_style="bold cyan",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("#", style="bold yellow", width=3, justify="right")
    table.add_column("Module", style="bold white", width=32)
    table.add_column("What it does", style="dim")
    descriptions = {
        "profile": "resolve public bio, follower counts and bio links",
        "dorks": "generate and optionally run Google-style dorks",
        "posts": "discover publicly indexed /p/ posts",
        "reels": "discover publicly indexed /reel/ videos",
        "mentions": "find public mentions, tags and credits",
        "comments": "find indexed comment snippets",
        "liked": "parse your own Instagram export (likes)",
        "comment_import": "parse your own Instagram export (comments)",
        "urls": "extract, deduplicate and validate URLs offline",
        "all": "profile + every dork module + validation",
        "reports": "browse and open saved HTML/JSON/CSV reports",
        "exit": "leave InstaTrace",
        "web": "launch the local web dashboard on 127.0.0.1:8080",
        "ai": "analyse saved evidence with local Ollama (no cloud)",
        "update": "verify, install or roll back a signed GitHub release",
    }
    for key, action, label in MENU_OPTIONS:
        style = "bold red" if action == "exit" else ""
        table.add_row(key, label, descriptions.get(action, ""), style=style)
    console.print(Panel(table, title="[bold cyan]MAIN MENU[/]", border_style="cyan", box=box.ROUNDED))


def ask_choice(console: Console, prompt: str, default: str = "12") -> str:
    return Prompt.ask(f"[bold cyan]{prompt}[/]", default=default, console=console).strip()


# ------------------------------------------------------------------ prompts
def ask_username(console: Console, default: str | None = None) -> str | None:
    while True:
        raw = Prompt.ask(
            "[bold cyan]Instagram username[/] [dim](example, @example or profile URL — blank to cancel)[/]",
            default=default or "",
            console=console,
            show_default=bool(default),
        ).strip()
        if not raw:
            return None
        try:
            return validate_username(raw)
        except ValidationError as exc:
            error(console, str(exc))


def ask_engine(console: Console, config: AppConfig) -> list[str]:
    from .search import build_provider, known_providers

    available: list[str] = []
    unavailable: list[str] = []
    for name in known_providers():
        try:
            provider = build_provider(name, config)
        except ValueError:
            continue
        ok, reason = provider.availability()
        if ok:
            available.append(name)
        else:
            unavailable.append(f"{name} ({reason})")

    default = ",".join(config.providers)
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    table.add_column(style="cyan", width=12)
    table.add_column()
    for name in available:
        table.add_row(name, "[green]ready[/]")
    for name in known_providers():
        if name in available:
            continue
        try:
            provider = build_provider(name, config)
            ok, reason = provider.availability()
        except ValueError:
            continue
        table.add_row(name, f"[yellow]needs setup[/] — [dim]{reason}[/]")
    table.add_row("manual", "[blue]user-driven dork URLs (no automated requests)[/]")
    console.print(Panel(table, title="[bold cyan]Search engines[/]", border_style="cyan", box=box.ROUNDED))
    while True:
        raw = Prompt.ask(
            "[bold cyan]Engines[/] [dim](comma separated, or 'all')[/]",
            default=default,
            console=console,
        ).strip()
        choices = ["manual"] if raw.lower() == "manual" else [
            part.strip().lower() for part in raw.replace(" ", ",").split(",") if part.strip()
        ]
        if raw.lower() == "all":
            choices = available or ["manual"]
        valid = [name for name in choices if name in available or name == "manual"]
        unknown = [name for name in choices if name not in valid]
        if unknown:
            warning(console, f"Ignoring unknown/unconfigured engines: {', '.join(unknown)}")
        if valid:
            return valid
        error(console, "Pick at least one engine (or 'manual').")


def ask_depth(console: Console, default: str = "standard") -> str:
    console.print(
        "[dim]Depth: quick = 10 results/query · standard = 20 · deep = 30 · max = 50[/]"
    )
    while True:
        raw = Prompt.ask(
            "[bold cyan]Search depth[/]",
            default=default if default in DEPTHS else "standard",
            console=console,
        ).strip().lower()
        if raw in DEPTHS:
            return raw
        error(console, f"Choose one of: {', '.join(DEPTHS)}")


def ask_format(console: Console, default: str = "html") -> list[str]:
    console.print("[dim]Reports: html (dashboard) · csv · json · all[/]")
    raw = Prompt.ask("[bold cyan]Output format[/]", default=default, console=console).strip().lower()
    parts = [part.strip() for part in raw.replace(" ", ",").split(",") if part.strip()]
    allowed = {"html", "csv", "json", "all"}
    chosen = [part for part in parts if part in allowed]
    return chosen or ["html"]


def ask_output_dir(console: Console, config: AppConfig) -> Path:
    raw = Prompt.ask(
        "[bold cyan]Output directory[/]",
        default=str(config.output_dir),
        console=console,
    ).strip()
    path = Path(raw).expanduser()
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        error(console, f"Cannot use {path}: {exc}")
        return config.output_dir
    return path


def ask_export_file(console: Console) -> Path | None:
    raw = Prompt.ask(
        "[bold cyan]Path to Instagram export[/] [dim](.zip, .json, .html or extracted folder — blank to cancel)[/]",
        default="",
        console=console,
        show_default=False,
    ).strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.exists():
        error(console, f"Not found: {path}")
        return None
    return path


def ask_modules(console: Console, default: str = "all") -> list[str]:
    console.print("[dim]Modules: profile, posts, reels, mentions, comments, hashtags, external, liked, comment_import, urls, all[/]")
    raw = Prompt.ask("[bold cyan]Modules[/]", default=default, console=console).strip()
    return [part.strip() for part in raw.replace(" ", ",").split(",") if part.strip()]


# ------------------------------------------------------------------- tables
def render_summary(
    console: Console,
    summary: ScanSummary,
    files: Iterable[Path] | None = None,
) -> None:
    table = Table(box=box.ROUNDED, border_style="cyan", show_header=False, padding=(0, 2))
    table.add_column(style="dim", width=22)
    table.add_column(style="bold white")
    table.add_row("Target", f"@{summary.username}")
    table.add_row("Scan", f"#{summary.scan_id} · {summary.status}")
    table.add_row("Engine(s)", summary.engine or "offline")
    table.add_row("Depth", summary.depth)
    table.add_row("Modules", ", ".join(summary.modules) or "—")
    table.add_row("Queries", f"{summary.queries} ({summary.queries_failed} blocked/failed)")
    table.add_row("URLs discovered", human_number(summary.urls_total))
    table.add_row("Profiles / Posts / Reels", f"{summary.profiles} / {summary.posts} / {summary.reels}")
    table.add_row("Mentions", human_number(summary.mentions))
    table.add_row("Liked / Commented (import)", f"{summary.liked} / {summary.comments}")
    table.add_row(
        "Verification",
        f"[green]{summary.confirmed} confirmed[/] · [yellow]{summary.probable} probable[/] · "
        f"[dim]{summary.unverified} unverified[/]",
    )
    console.print(table)
    if files:
        console.print()
        for path in files:
            console.print(f"  [green]✓[/] [white]{path}[/]")
    console.print()


def render_history(console: Console, scans: Sequence[dict[str, Any] | Any]) -> None:
    table = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", border_style="cyan")
    table.add_column("ID", justify="right", style="yellow")
    table.add_column("Username", style="bold white", no_wrap=True)
    table.add_column("Started", style="dim")
    table.add_column("Status")
    table.add_column("Engine", style="dim")
    table.add_column("URLs", justify="right")
    table.add_column("Report", style="dim", no_wrap=True, overflow="ellipsis")
    for scan in scans:
        row = dict(scan) if not isinstance(scan, dict) else scan
        status = str(row.get("status", "unknown"))
        colour = {"completed": "green", "running": "cyan", "interrupted": "yellow", "failed": "red"}.get(status, "dim")
        started = str(row.get("started_at", "")).replace("T", " ").replace("Z", "")[:10]
        report_path = str(row.get("report_path", "") or "")
        report_name = Path(report_path).name if report_path else "—"
        table.add_row(
            str(row.get("id", "")),
            f"@{row.get('username', '')}",
            started,
            f"[{colour}]{status}[/]",
            str(row.get("engine", "") or "—"),
            str(row.get("url_count", "") or "—"),
            report_name,
        )
    console.print(table)


def render_providers(console: Console, config: AppConfig) -> None:
    from .search import build_provider, known_providers

    table = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", border_style="cyan")
    table.add_column("Provider", style="bold white")
    table.add_column("Type", style="dim")
    table.add_column("Status")
    table.add_column("Dork URL", style="blue", overflow="fold")
    for name in known_providers() + ["manual"]:
        provider = build_provider(name, config)
        ok, reason = provider.availability()
        status = "[green]ready[/]" if ok else f"[yellow]{reason}[/]"
        kind = "API key" if provider.requires_key else "public HTML"
        if name == "manual":
            kind = "user-driven"
        table.add_row(name, kind, status, provider.dork_url("{username}"))
    console.print(table)


def render_import_summary(console: Console, result: Any, files: dict[str, Path]) -> None:
    table = Table(box=box.ROUNDED, border_style="cyan", show_header=False, padding=(0, 2))
    table.add_column(style="dim", width=20)
    table.add_column(style="bold white")
    table.add_row("Source", str(result.source))
    table.add_row("Export type", result.export_type)
    table.add_row("Liked posts", str(len(result.likes)))
    table.add_row("Comments", str(len(result.comments)))
    table.add_row("Skipped", str(result.skipped))
    table.add_row("Files scanned", str(len(result.files_scanned) or 1))
    console.print(table)
    for warning_text in result.warnings:
        warning(console, warning_text)
    for _name, path in files.items():
        console.print(f"  [green]✓[/] [white]{path}[/]")


def render_url_table(console: Console, rows: Sequence[dict[str, Any]], limit: int = 25) -> None:
    table = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", border_style="cyan")
    table.add_column("#", justify="right", style="dim", width=3)
    table.add_column("Category", style="cyan", width=9)
    table.add_column("URL", style="white", overflow="fold")
    table.add_column("Verification", width=11)
    for index, row in enumerate(rows[:limit], start=1):
        verification = str(row.get("verification", ""))
        colour = {"confirmed": "green", "probable": "yellow", "unverified": "dim"}.get(verification, "dim")
        table.add_row(
            str(index),
            str(row.get("category", "")),
            truncate(str(row.get("normalized_url", row.get("url", ""))), 90),
            f"[{colour}]{verification}[/]",
        )
    console.print(table)
    if len(rows) > limit:
        console.print(f"[dim]… {len(rows) - limit} more in the saved report files.[/]")


def render_dorks(console: Console, dork_text: str, limit: int = 40) -> None:
    queries = [
        line
        for line in dork_text.splitlines()
        if line and not line.startswith("#") and "://" not in line
    ]
    console.print(
        Panel(
            "\n".join(queries[:limit]) + ("\n[dim]…[/]" if len(queries) > limit else ""),
            title="[bold cyan]Generated dorks[/]",
            subtitle=f"[dim]{len(queries)} queries · ready-to-open URLs saved to dorks.txt[/]",
            border_style="cyan",
            box=box.ROUNDED,
        )
    )


def open_in_browser(path: Path) -> bool:
    """Try to open a local file; returns ``False`` when no browser is available."""
    try:
        return webbrowser.open(path.resolve().as_uri())
    except (OSError, webbrowser.Error):  # pragma: no cover - headless environments
        return False


def confirm(console: Console, question: str, default: bool = True) -> bool:
    try:
        return Confirm.ask(f"[bold cyan]{question}[/]", default=default, console=console)
    except EOFError:  # pragma: no cover - non-interactive stdin
        return default


__all__ = [
    "MENU_OPTIONS",
    "ask_choice",
    "ask_depth",
    "ask_engine",
    "ask_export_file",
    "ask_format",
    "ask_modules",
    "ask_output_dir",
    "ask_username",
    "banner",
    "confirm",
    "error",
    "info",
    "load_art",
    "open_in_browser",
    "render_dorks",
    "render_history",
    "render_import_summary",
    "render_menu",
    "render_providers",
    "render_summary",
    "render_url_table",
    "section",
    "success",
    "tip",
    "warning",
]
