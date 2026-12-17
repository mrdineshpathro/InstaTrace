from __future__ import annotations

import json
import zipfile
from pathlib import Path

from typer.testing import CliRunner

from instatrace import __version__
from instatrace.cli import app

from .conftest import load_fixture

runner = CliRunner()


def cli_env(tmp_path: Path) -> dict[str, str]:
    return {"INSTATRACE_CONFIG": str(tmp_path / "config.toml")}


def paths(tmp_path: Path) -> tuple[str, str]:
    return str(tmp_path / "results"), str(tmp_path / "database" / "test.db")


def test_version_flag(tmp_path: Path) -> None:
    result = runner.invoke(app, ["--version"], env=cli_env(tmp_path))
    assert result.exit_code == 0
    assert __version__ in result.output
    assert __version__ == "7.0.0"
    assert "Dinesh Pathro" in result.output


def test_help_lists_commands(tmp_path: Path) -> None:
    result = runner.invoke(app, ["--help"], env=cli_env(tmp_path))
    assert result.exit_code == 0
    for command in ("scan", "dorks", "import", "history", "report", "export", "config", "web"):
        assert command in result.output


def test_web_command_invokes_dashboard(tmp_path: Path, monkeypatch) -> None:
    recorded: dict[str, object] = {}

    def fake_serve(config, **kwargs):
        recorded["config"] = config
        recorded.update(kwargs)

    monkeypatch.setattr("instatrace.web.app.serve", fake_serve)
    result = runner.invoke(
        app,
        ["web", "--host", "127.0.0.1", "--port", "9091", "--open"],
        env=cli_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    assert recorded["host"] == "127.0.0.1"
    assert recorded["port"] == 9091
    assert recorded["open_browser"] is True


def test_dorks_command(tmp_path: Path) -> None:
    results, _db = paths(tmp_path)
    result = runner.invoke(
        app,
        ["dorks", "-u", "cyber_owl_demo", "-o", results, "-m", "posts", "-e", "duckduckgo,bing"],
        env=cli_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    dorks_file = Path(results) / "cyber_owl_demo" / "dorks.txt"
    assert dorks_file.exists()
    content = dorks_file.read_text()
    assert 'site:instagram.com/p/ "@cyber_owl_demo"' in content
    assert "duckduckgo.com" in content


def test_scan_rejects_invalid_username(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    result = runner.invoke(
        app,
        ["scan", "-u", "bad name", "-o", results, "--db", database],
        env=cli_env(tmp_path),
    )
    assert result.exit_code == 2
    assert "Invalid Instagram username" in result.output


def test_scan_unknown_module(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    result = runner.invoke(
        app,
        ["scan", "-u", "cyber_owl_demo", "-m", "bogus", "-e", "manual", "-o", results, "--db", database],
        env=cli_env(tmp_path),
    )
    assert result.exit_code == 1
    assert "Unknown module" in result.output


def test_scan_manual_engine(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    result = runner.invoke(
        app,
        [
            "scan",
            "-u",
            "cyber_owl_demo",
            "-m",
            "posts",
            "-e",
            "manual",
            "-d",
            "quick",
            "-o",
            results,
            "--db",
            database,
        ],
        env=cli_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    report = Path(results) / "cyber_owl_demo" / "report.html"
    assert report.exists()
    assert "cyber_owl_demo" in report.read_text()
    assert "manual" in result.output.lower()


def test_extract_history_export_report(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    base = ["-u", "cyber_owl_demo", "-o", results, "--db", database]
    extracted = runner.invoke(
        app,
        [
            "extract",
            *base,
            "--text",
            "https://www.instagram.com/p/ABC123/ and https://www.instagram.com/reel/XYZ999/",
        ],
        env=cli_env(tmp_path),
    )
    assert extracted.exit_code == 0, extracted.output
    assert (Path(results) / "cyber_owl_demo" / "report.html").exists()

    history = runner.invoke(app, ["history", *base, "--json"], env=cli_env(tmp_path))
    assert history.exit_code == 0, history.output
    payload = json.loads(history.output)
    assert payload and payload[0]["username"] == "cyber_owl_demo"

    history_table = runner.invoke(app, ["history", *base], env=cli_env(tmp_path))
    assert history_table.exit_code == 0
    assert "cyber_owl_demo" in history_table.output

    export_path = tmp_path / "export.csv"
    exported = runner.invoke(
        app,
        ["export", *base, "-f", "csv", "-O", str(export_path)],
        env=cli_env(tmp_path),
    )
    assert exported.exit_code == 0, exported.output
    assert export_path.read_text().startswith("category,url,")

    report = runner.invoke(app, ["report", *base], env=cli_env(tmp_path))
    assert report.exit_code == 0, report.output
    assert "report.html" in report.output


def test_import_command(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    archive = tmp_path / "instagram-cyber_owl_demo-2026-01-01.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("likes/liked_posts.json", load_fixture("liked_posts.json"))
        bundle.writestr("comments/post_comments_1.json", load_fixture("export/comments/post_comments_1.json"))

    result = runner.invoke(
        app,
        [
            "import",
            "--file",
            str(archive),
            "-u",
            "cyber_owl_demo",
            "-o",
            results,
            "--db",
            database,
        ],
        env=cli_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    liked = (Path(results) / "cyber_owl_demo" / "liked_post_links.txt").read_text()
    assert "https://www.instagram.com/p/DEMOpost001/" in liked
    comments = json.loads((Path(results) / "cyber_owl_demo" / "public_comments.json").read_text())
    assert comments and comments[0]["comment_text"]

    # Importing into an existing scan must not destroy its report.
    history = runner.invoke(app, ["history", "-o", results, "--db", database, "--json"], env=cli_env(tmp_path))
    assert history.exit_code == 0
    assert json.loads(history.output)


def test_validate_command(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    base = ["-u", "cyber_owl_demo", "-o", results, "--db", database]
    runner.invoke(
        app,
        ["extract", *base, "--text", "https://www.instagram.com/p/ABC123/"],
        env=cli_env(tmp_path),
    )
    result = runner.invoke(app, ["validate", *base], env=cli_env(tmp_path))
    assert result.exit_code == 0, result.output
    assert "Validated" in result.output or "validated" in result.output


def test_validate_without_scan(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    result = runner.invoke(
        app,
        ["validate", "-u", "ghost", "-o", results, "--db", database],
        env=cli_env(tmp_path),
    )
    assert result.exit_code == 2
    assert "No scans found" in result.output


def test_providers_command(tmp_path: Path) -> None:
    result = runner.invoke(app, ["providers"], env=cli_env(tmp_path))
    assert result.exit_code == 0
    assert "duckduckgo" in result.output
    assert "manual" in result.output


def test_config_command(tmp_path: Path) -> None:
    config_path = tmp_path / "custom.toml"
    created = runner.invoke(app, ["config", "--init", "--path", str(config_path)])
    assert created.exit_code == 0
    assert config_path.exists()
    text = config_path.read_text()
    assert "[search]" in text
    assert (config_path.stat().st_mode & 0o777) == 0o600

    shown = runner.invoke(app, ["config", "--show", "--path", str(config_path)])
    assert shown.exit_code == 0
    assert "output_dir" in shown.output

    updated = runner.invoke(
        app, ["config", "--set", "search.default_depth=deep", "--path", str(config_path)]
    )
    assert updated.exit_code == 0
    assert 'default_depth = "deep"' in config_path.read_text()

    invalid = runner.invoke(app, ["config", "--set", "nonsense", "--path", str(config_path)])
    assert invalid.exit_code == 2


def test_interactive_menu_exit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("instatrace.ui.ask_choice", lambda console, prompt, default="12": "12")
    result = runner.invoke(app, [], env=cli_env(tmp_path))
    assert result.exit_code == 0, result.output
    assert "MAIN MENU" in result.output
    assert "Stay ethical" in result.output


def test_menu_command_exit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("instatrace.ui.ask_choice", lambda console, prompt, default="12": "12")
    result = runner.invoke(app, ["menu"], env=cli_env(tmp_path))
    assert result.exit_code == 0
    assert "INSTATRACE" in result.output.upper()


def test_export_unsupported_format(tmp_path: Path) -> None:
    results, database = paths(tmp_path)
    base = ["-u", "cyber_owl_demo", "-o", results, "--db", database]
    runner.invoke(app, ["extract", *base, "--text", "https://www.instagram.com/p/ABC123/"], env=cli_env(tmp_path))
    result = runner.invoke(app, ["export", *base, "-f", "pdf"], env=cli_env(tmp_path))
    assert result.exit_code == 2
    assert "csv, json, html, txt" in result.output
