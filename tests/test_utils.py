from __future__ import annotations

import pytest

from instatrace.utils import (
    ValidationError,
    atomic_write_text,
    dedupe_preserving_order,
    mentions_username,
    safe_path_component,
    validate_username,
)


@pytest.mark.parametrize("raw", ["alice", "@alice", "a.b_c", "https://www.instagram.com/alice/"])
def test_valid_usernames(raw: str) -> None:
    result = validate_username(raw)
    assert "/" not in result


@pytest.mark.parametrize(
    "raw",
    ["", "../../etc/passwd", "bad/name", "alice?x=1", ".alice", "alice.", "a..b", "x" * 31],
)
def test_invalid_usernames(raw: str) -> None:
    with pytest.raises(ValidationError):
        validate_username(raw)


def test_mentions_exact_handle_only() -> None:
    assert mentions_username("thanks @alice!", "alice")
    assert mentions_username("instagram.com/alice/p/x", "alice")
    assert not mentions_username("thanks @alice_fan", "alice")
    assert not mentions_username("thanks @malice", "alice")


def test_path_safety_and_atomic_write(tmp_path) -> None:
    safe = safe_path_component("../../alice")
    assert "/" not in safe and ".." not in safe
    target = atomic_write_text(tmp_path / "a" / "b.txt", "ok\n")
    assert target.read_text(encoding="utf-8") == "ok\n"
    assert not (tmp_path / "a" / "b.txt.tmp").exists()


def test_dedupe_preserves_order() -> None:
    assert dedupe_preserving_order(["b", "a", "b", "c", "a"]) == ["b", "a", "c"]
