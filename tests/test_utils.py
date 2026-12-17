from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from instatrace.models import isoformat, parse_timestamp
from instatrace.utils import (
    ValidationError,
    atomic_write_text,
    dedupe_preserving_order,
    human_number,
    is_valid_username,
    mask_secret,
    normalise_username,
    safe_path_component,
    scan_stamp,
    truncate,
    unique_path,
    validate_username,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("example", "example"),
        ("@example", "example"),
        ("  @example  ", "example"),
        ("example.user_1", "example.user_1"),
        ("https://www.instagram.com/example/", "example"),
        ("https://instagram.com/example?hl=en", "example"),
        ("instagram.com/example", "example"),
        ("m.instagram.com/example/", "example"),
    ],
)
def test_validate_username_accepts(raw: str, expected: str) -> None:
    assert validate_username(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "with space",
        "a" * 31,
        "bad-slash/extra",
        "https://www.instagram.com/p/ABC123/",
        ".leading",
        "trailing.",
        "double..dot",
        "emoji_🎉",
    ],
)
def test_validate_username_rejects(raw: str) -> None:
    with pytest.raises(ValidationError):
        validate_username(raw)


def test_validate_username_none() -> None:
    with pytest.raises(ValidationError):
        validate_username(None)  # type: ignore[arg-type]


def test_is_valid_username_and_normalise() -> None:
    assert is_valid_username("valid.name")
    assert not is_valid_username("not valid")
    assert normalise_username("@Cyber_Owl") == "cyber_owl"


def test_safe_path_component_blocks_traversal() -> None:
    assert safe_path_component("../../etc/passwd") in {"_.._etc_passwd", "etc_passwd"} or "/" not in safe_path_component(
        "../../etc/passwd"
    )
    assert safe_path_component("") == "unknown"
    assert safe_path_component("a/b").count("/") == 0
    assert safe_path_component('bad:"name') == "bad__name"


def test_unique_path(tmp_path: Path) -> None:
    target = tmp_path / "report.html"
    assert unique_path(target) == target
    target.write_text("one")
    second = unique_path(target)
    assert second.name == "report_2.html"
    second.write_text("two")
    assert unique_path(target).name == "report_3.html"


def test_atomic_write_text(tmp_path: Path) -> None:
    path = atomic_write_text(tmp_path / "nested" / "file.txt", "hello")
    assert path.read_text() == "hello"
    assert not (tmp_path / "nested" / "file.txt.tmp").exists()


def test_scan_stamp() -> None:
    stamp = scan_stamp(datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
    assert stamp == "20260102T030405Z"


def test_helpers() -> None:
    assert human_number(None) == "n/a"
    assert human_number(1234567) == "1,234,567"
    assert mask_secret("abcd1234efgh") == "abcd…efgh"
    assert mask_secret("short") == "*****"
    assert mask_secret("") == ""
    assert dedupe_preserving_order(["b", "a", "b"]) == ["b", "a"]
    assert truncate("a  b   c", 10) == "a b c"
    assert truncate("x" * 20, 10).endswith("…")


def test_timestamp_helpers() -> None:
    moment = parse_timestamp(1717243200)
    assert moment is not None and moment.year == 2024
    assert isoformat(moment) == "2024-06-01T12:00:00Z"
    assert parse_timestamp("2024-06-01T12:00:00+00:00") == moment
    assert parse_timestamp("2024-06-01T12:00:00Z") == moment
    assert parse_timestamp("not a date") is None
    assert parse_timestamp(None) is None
    assert parse_timestamp("") is None
