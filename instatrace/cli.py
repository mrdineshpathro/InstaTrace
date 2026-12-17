"""InstaTrace command-line interface (interactive menu + one-shot mode)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

from . import DISCLAIMER, __version__
from .config import DEPTHS, AppConfig, init_config
from .discovery import Discoverer, DiscoveryStats
from .dorks import MODULES
from .imports import import_export
from .links import LinkStore
from .ui import (
    MENU_BY_CODE,
    ask_username,
    banner,
    confirm,
    error,
    info,
    pause,
    print_menu,
    prompt,
    prompt_choice,
    rule,
    success,
    warning,
)
from .utils import ValidationError, truncate, validate_username

MODULE_BY_CODE = {
    "01": "profile",
    "02": "posts",
    "03": "reels",
    "04": "mentions",
    "05": "comments",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="instatrace",
        description="Discover publicly indexed Instagram URLs for one account.",
        epilog=DISCLAIMER,
    )
    parser.add_argument("--version", action="store_true", help="show the installed version and exit")
    parser.add_argument("-u", "--username", help="Instagram username (prompted when omitted)")
    parser.add_argument(
        "--module",
        choices=[*MODULES, "all"],
        help="run one discovery module non-interactively and exit",
    )
    parser.add_argument("--depth", choices=sorted(DEPTHS), help="dork depth (default: standard)")
    parser.add_argument("--providers", help="comma-separated: duckduckgo,bing,mojeek")
    parser.add_argument("--timeout", type=float, help="per-request timeout in seconds")
    parser.add_argument("--output-dir", type=Path, help="results directory (default: ./results)")
    parser.add_argument("--config", type=Path, help="path to config/config.json")
    parser.add_argument("--no-update-check", action="store_true", help="skip the startup update check")
    parser.add_argument("--check-updates", action="store_true", help="check GitHub releases and exit")
    parser.add_argument("--update", action="store_true", help="download and install an available update")
    parser.add_argument("--yes", action="store_true", help="confirm --update without a prompt")
    return parser


def _manager(config: AppConfig):
    from updater import UpdateManager

    return UpdateManager(config.root, config_path=config.config_path, database_path=None)


def _summary_line(manager) -> str:
    try:
        summary = manager.summary()
    except Exception as exc:  # pragma: no cover - local updater failure
        return f"status unavailable ({truncate(str(exc), 50)})"
    if summary.get("status") == "update_available":
        return f"v{summary.get('latest')} available · installed v{summary.get('current')}"
    if summary.get("status") == "current":
        return f"up to date · installed v{summary.get('current')}"
    if summary.get("status") == "error":
        return "check failed (offline or rate limited)"
    return "not checked"


def _print_update_summary(payload: dict[str, Any]) -> None:
    if payload.get("error"):
        warning(f"Update check failed: {truncate(str(payload['error']), 180)}")
        return
    if payload.get("update_available"):
        info(f"Installed v{payload.get('current')} · latest v{payload.get('latest')}")
        if payload.get("notes"):
            info("Release notes (display only, never executed):")
            for line in str(payload["notes"]).splitlines()[:12]:
                info(f"  {line}")
        if not payload.get("compatible", True):
            warning(str(payload.get("compatibility_error") or "This release is not compatible."))
    else:
        success(f"InstaTrace is up to date (v{payload.get('current')}).")


def check_for_updates(config: AppConfig, *, force: bool = True) -> dict[str, Any] | None:
    try:
        manager = _manager(config)
        manager.recover_pending()
        payload = manager.check(force=force)
    except Exception as exc:
        warning(f"Could not check for updates: {truncate(str(exc), 180)}")
        return None
    _print_update_summary(payload)
    return payload


def install_update(config: AppConfig, *, assume_yes: bool = False) -> bool:
    try:
        manager = _manager(config)
        manager.check(force=True)
        summary = manager.summary()
        if summary.get("error"):
            warning(f"Update check failed: {truncate(str(summary['error']), 180)}")
            return False
        if not summary.get("update_available"):
            success(f"InstaTrace is already up to date (v{summary.get('current')}).")
            return True
        latest = summary.get("latest")
        info(f"Installed v{summary.get('current')} · available v{latest}")
        if summary.get("notes"):
            info("Release notes (display only, never executed):")
            for line in str(summary["notes"]).splitlines()[:12]:
                info(f"  {line}")
        if not assume_yes and not confirm(f"Download, verify and install v{latest}?", default=False):
            warning("Update cancelled.")
            return False
        info("Downloading signed release assets…")
        downloaded = manager.download(force_check=True)
        info(f"Verified v{downloaded.release.version}; creating a rollback backup and installing…")
        result = manager.install(actor="cli", confirm=True)
        success(f"Installed v{result.version} (previous v{result.previous_version}).")
        if result.backup:
            info(f"Rollback backup: {result.backup.backup_id}")
        info("Restart InstaTrace to run the new version. Saved links were not modified.")
        return True
    except Exception as exc:
        error(f"Update failed: {truncate(str(exc), 240)}")
        return False


def _startup(config: AppConfig, *, disabled: bool = False):
    manager = None
    try:
        manager = _manager(config)
        recovery = manager.recover_pending()
        if recovery.get("recovered"):
            info("Recovered an interrupted update before starting.")
    except Exception:
        manager = None
    line = "not checked (disabled)" if disabled else (_summary_line(manager) if manager is not None else "unavailable")
    banner(__version__, line)
    if disabled or manager is None:
        return manager
    try:
        settings = manager.settings
        if not (settings.auto_check and settings.check_on_startup):
            return manager
        payload = manager.check(force=False)
        if payload.get("error"):
            warning("Update check unavailable; continuing offline.")
        elif payload.get("update_available"):
            info(f"Update available: v{payload.get('latest')} (menu [11]/[12]).")
            if settings.auto_install and not settings.ask_before_install:
                info("Auto-install is enabled in config/update.json; installing verified update…")
                try:
                    manager.download()
                    manager.install(actor="auto", confirm=True)
                    success("Update installed. Restart InstaTrace to use it.")
                except Exception as exc:
                    warning(f"Automatic update failed: {truncate(str(exc), 160)}")
        elif settings.notify:
            success(f"InstaTrace is up to date (v{payload.get('current')}).")
    except Exception as exc:
        warning(f"Startup update check skipped: {truncate(str(exc), 140)}")
    return manager


def _run_discovery(config: AppConfig, store: LinkStore, username: str, module: str) -> DiscoveryStats:
    discoverer = Discoverer(config, store, username)
    info(f"Depth: {config.depth} · providers: {', '.join(config.providers)}")
    try:
        stats = asyncio.run(discoverer.run(module, progress=info))
    except Exception as exc:
        error(f"Discovery failed: {truncate(str(exc), 180)}")
        return DiscoveryStats(module=module, errors=1)
    success(stats.line())
    if stats.results == 0:
        warning(
            "No public results were returned. Search engines may not index this account; "
            "absence of results is not proof that links do not exist."
        )
    elif stats.added == 0:
        info("No new links to save; existing files are unchanged.")
    if stats.blocked:
        warning("A provider demanded verification. InstaTrace stopped instead of bypassing it.")
    return stats


def _run_all(config: AppConfig, store: LinkStore, username: str) -> list[DiscoveryStats]:
    discoverer = Discoverer(config, store, username)
    info(f"Depth: {config.depth} · providers: {', '.join(config.providers)}")
    try:
        stats = asyncio.run(discoverer.run_all(progress=info))
    except Exception as exc:
        error(f"Discovery failed: {truncate(str(exc), 180)}")
        return [DiscoveryStats(module="all", errors=1)]
    rule()
    for item in stats:
        success(item.line())
    if not any(item.results for item in stats):
        warning(
            "No public results were returned. Likes and complete comment histories are not "
            "publicly indexed; use menu [06]/[07] with an authorized account export."
        )
    return stats


def _import(config: AppConfig, store: LinkStore, kind: str) -> None:
    label = "liked posts" if kind == "liked" else "commented posts"
    info(
        f"Importing {label} requires an Instagram data export that you own or are "
        "authorized to use."
    )
    path_text = prompt("Export file, folder or ZIP path")
    if not path_text:
        warning("No export path provided.")
        return
    if not confirm("Do you confirm this is your account export or an authorized export?", default=False):
        warning("Import cancelled. Only authorized exports are supported.")
        return
    try:
        summary = import_export(Path(path_text.strip().strip("'\"")).expanduser(), kind, store)
    except (OSError, ValueError) as exc:
        error(str(exc))
        return
    info(f"Scanned {summary.files} file(s) in {summary.source}")
    for message in summary.warnings:
        warning(message)
    if summary.found == 0:
        warning(
            f"No {label} links were found. Instagram does not expose complete "
            "liked/comment histories through public pages; only an authorized export works."
        )
        return
    success(summary.line())
    info(f"Saved to: {store.file_path(kind)}")


def _view(store: LinkStore) -> None:
    data = store.view()
    print()
    for label, key, count in store.summary_lines():
        print(f"  {label}: {count}  ({store.file_path(key).name})")
        for url in data[key]:
            print(f"    {url}")
    print(f"\n  All confirmed links: {len(data['all'])}  (all_instagram_links.txt)")
    print(f"  Folder: {store.directory}")


def _menu(config: AppConfig, username: str) -> int:
    store = LinkStore(config.output_dir, username)
    while True:
        print_menu(username, store.directory)
        choice = prompt_choice()
        if choice in {"00", "0", "q", "quit", "exit"}:
            info("Goodbye.")
            return 0
        option = MENU_BY_CODE.get(choice)
        if option is None:
            error("Unknown option. Enter 01–12 or 00.")
            continue
        if choice in MODULE_BY_CODE:
            _run_discovery(config, store, username, MODULE_BY_CODE[choice])
        elif choice == "06":
            _import(config, store, "liked")
        elif choice == "07":
            _import(config, store, "commented")
        elif choice == "08":
            _run_all(config, store, username)
        elif choice == "09":
            _view(store)
        elif choice == "10":
            removed = store.dedupe()
            success(f"Removed {removed} duplicate or invalid line(s).")
            info(f"All confirmed links: {store.counts()['all']}")
        elif choice == "11":
            check_for_updates(config, force=True)
        elif choice == "12":
            install_update(config)
        pause()


def _one_shot(config: AppConfig, username: str, module: str) -> int:
    store = LinkStore(config.output_dir, username)
    if module == "all":
        _run_all(config, store, username)
    else:
        _run_discovery(config, store, username, module)
    info(f"Results: {store.directory}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.version:
        print(f"InstaTrace v{__version__}")
        return 0

    try:
        config = AppConfig.load(
            config_file=args.config,
            output_dir=args.output_dir,
            depth=args.depth,
            providers=args.providers,
            timeout=args.timeout,
        )
    except (OSError, ValueError) as exc:
        error(f"Configuration error: {exc}")
        return 2

    if not config.config_path.exists():
        try:
            init_config(config.config_path)
        except OSError:
            pass

    if args.check_updates and not args.update:
        banner(__version__)
        check_for_updates(config, force=True)
        return 0
    if args.update:
        banner(__version__)
        return 0 if install_update(config, assume_yes=args.yes) else 1

    _startup(config, disabled=args.no_update_check)

    username = args.username
    if username:
        try:
            username = validate_username(username)
        except ValidationError as exc:
            error(str(exc))
            return 2
    else:
        if not sys.stdin.isatty():
            error("No username provided. Use --username for non-interactive runs.")
            return 2
        username = ask_username()
        if not username:
            info("No username entered. Goodbye.")
            return 0

    if args.module:
        try:
            return _one_shot(config, username, args.module)
        except (KeyboardInterrupt, EOFError):
            print()
            return 130

    try:
        return _menu(config, username)
    except KeyboardInterrupt:
        print()
        info("Cancelled.")
        return 130


def cli_entry() -> None:
    """Console-script entry point."""
    raise SystemExit(main())


def app() -> None:
    """Backward-compatible alias for ``python main.py``."""
    cli_entry()


__all__ = ["app", "check_for_updates", "cli_entry", "install_update", "main"]


if __name__ == "__main__":  # pragma: no cover
    cli_entry()
