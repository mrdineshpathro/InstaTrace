from __future__ import annotations

from pathlib import Path

from instatrace import __version__, cli
from instatrace.discovery import DiscoveryStats
from instatrace.ui import MENU_OPTIONS, banner


def test_version_flag(capsys) -> None:
    assert cli.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"InstaTrace v{__version__}"


def test_menu_matches_required_layout() -> None:
    assert [(item.code, item.title) for item in MENU_OPTIONS] == [
        ("01", "Discover Instagram Profile Links"),
        ("02", "Discover Instagram Post Links"),
        ("03", "Discover Instagram Reel Links"),
        ("04", "Discover Public Mention Links"),
        ("05", "Discover Indexed Comment Links"),
        ("06", "Import Authorized Liked Post Links"),
        ("07", "Import Authorized Commented Post Links"),
        ("08", "Run All Supported Modules"),
        ("09", "View Saved Links"),
        ("10", "Remove Duplicate Links"),
        ("11", "Check for Updates"),
        ("12", "Update InstaTrace"),
        ("00", "Exit"),
    ]


def test_banner_contains_required_identity(capsys) -> None:
    banner("8.0.0", "not checked")
    output = capsys.readouterr().out
    for expected in (
        "INSTATRACE",
        "Instagram URL Discovery Tool",
        "Developer: Dinesh Pathro",
        "https://github.com/mrdineshpathro",
        "https://www.instagram.com/mr_dineshpatro",
        "https://buymeacoffee.com/mrdineshpathro",
        "v8.0.0",
    ):
        assert expected in output


def test_one_shot_invokes_module_without_menu(monkeypatch, tmp_path: Path, capsys) -> None:
    called: list[tuple[str, str]] = []

    def fake_run(config, store, username, module):
        called.append((username, module))
        return DiscoveryStats(module=module, added=1)

    monkeypatch.setattr(cli, "_run_discovery", fake_run)
    code = cli.main(
        [
            "--username",
            "alice",
            "--module",
            "profile",
            "--depth",
            "quick",
            "--no-update-check",
            "--output-dir",
            str(tmp_path / "results"),
            "--config",
            str(tmp_path / "config.json"),
        ]
    )
    assert code == 0
    assert called == [("alice", "profile")]
    assert "Results:" in capsys.readouterr().out


def test_invalid_username_exits_with_error(capsys) -> None:
    code = cli.main(["--username", "bad/name", "--module", "profile", "--no-update-check"])
    assert code == 2
    assert "not a plain Instagram username" in capsys.readouterr().out


def test_no_username_noninteractive_is_an_error(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "_startup", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.main([]) == 2
    assert "No username provided" in capsys.readouterr().out


def test_view_uses_account_directory_once(store, capsys) -> None:
    store.add("https://www.instagram.com/p/VIEW0001/", "post")
    cli._view(store)
    output = capsys.readouterr().out
    assert "Post links: 1" in output
    assert str(store.directory) in output
    assert output.count("/alice/alice") == 0
