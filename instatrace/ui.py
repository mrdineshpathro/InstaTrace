"""Dependency-free terminal UI for the InstaTrace menu."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import APP_NAME, DEVELOPER, DISCLAIMER, GITHUB_URL, INSTAGRAM_URL, SUPPORT_URL, TAGLINE
from .utils import ValidationError, validate_username

SEPARATOR = "─" * 64


@dataclass(frozen=True)
class MenuOption:
    code: str
    title: str


MENU_OPTIONS: tuple[MenuOption, ...] = (
    MenuOption("01", "Discover Instagram Profile Links"),
    MenuOption("02", "Discover Instagram Post Links"),
    MenuOption("03", "Discover Instagram Reel Links"),
    MenuOption("04", "Discover Public Mention Links"),
    MenuOption("05", "Discover Indexed Comment Links"),
    MenuOption("06", "Import Authorized Liked Post Links"),
    MenuOption("07", "Import Authorized Commented Post Links"),
    MenuOption("08", "Run All Supported Modules"),
    MenuOption("09", "View Saved Links"),
    MenuOption("10", "Remove Duplicate Links"),
    MenuOption("11", "Check for Updates"),
    MenuOption("12", "Update InstaTrace"),
    MenuOption("00", "Exit"),
)
MENU_BY_CODE = {option.code: option for option in MENU_OPTIONS}


def banner(version: str, update_line: str = "") -> None:
    """Render the required startup banner."""
    print()
    print(SEPARATOR)
    print(f"  {APP_NAME}")
    print(f"  {TAGLINE}")
    print()
    print(f"  Developer: {DEVELOPER}")
    print(f"  GitHub: {GITHUB_URL}")
    print(f"  Instagram: {INSTAGRAM_URL}")
    print(f"  Support: {SUPPORT_URL}")
    print()
    print(f"  Version   : v{version}")
    if update_line:
        print(f"  Update    : {update_line}")
    print(SEPARATOR)
    print(f"  {DISCLAIMER}")
    print()


def print_menu(username: str, directory: Path) -> None:
    print(f"  Account: {username}")
    print(f"  Results: {directory}")
    print()
    for option in MENU_OPTIONS:
        print(f"  [{option.code}] {option.title}")
    print()


def prompt(question: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{question}{suffix}: ").strip()
    except EOFError:
        return default
    return value or default


def prompt_choice() -> str:
    try:
        return input("Select an option: ").strip()
    except EOFError:
        return "00"


def ask_username() -> str | None:
    """Prompt until a valid handle is entered; ``None`` means quit."""
    while True:
        raw = prompt("Instagram username")
        if not raw:
            return None
        if raw.lower() in {"q", "quit", "exit"}:
            return None
        try:
            return validate_username(raw)
        except ValidationError as exc:
            error(str(exc))


def confirm(question: str, default: bool = False) -> bool:
    marker = "Y/n" if default else "y/N"
    try:
        answer = input(f"{question} [{marker}]: ").strip().lower()
    except EOFError:
        return default
    if not answer:
        return default
    return answer in {"y", "yes"}


def pause(message: str = "Press Enter to continue") -> None:
    try:
        input(f"{message}… ")
    except EOFError:
        return


def info(message: str) -> None:
    print(f"  {message}")


def success(message: str) -> None:
    print(f"  + {message}")


def warning(message: str) -> None:
    print(f"  ! {message}")


def error(message: str) -> None:
    print(f"  x {message}")


def rule() -> None:
    print(SEPARATOR)


__all__ = [
    "MENU_BY_CODE",
    "MENU_OPTIONS",
    "MenuOption",
    "ask_username",
    "banner",
    "confirm",
    "error",
    "info",
    "pause",
    "print_menu",
    "prompt",
    "prompt_choice",
    "rule",
    "success",
    "warning",
]
