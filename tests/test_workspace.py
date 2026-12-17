from __future__ import annotations

from pathlib import Path

from instatrace.workspace import ScanWorkspace


def test_workspace_creates_directories(tmp_path: Path) -> None:
    workspace = ScanWorkspace(tmp_path / "results", "cyber_owl_demo")
    assert workspace.directory.exists()
    assert workspace.directory.name == "cyber_owl_demo"
    assert workspace.path("scan_results.csv").parent == workspace.directory


def test_workspace_archives_previous_files(tmp_path: Path) -> None:
    workspace = ScanWorkspace(tmp_path / "results", "cyber_owl_demo")
    workspace.write_text("report.html", "<html>old</html>")
    workspace.write_text("all_links.txt", "https://example.org\n")
    archived = workspace.prepare()
    assert archived is not None
    assert (archived / "report.html").read_text() == "<html>old</html>"
    assert not workspace.path("report.html").exists()
    assert archived.parent.name == "archive"


def test_workspace_archive_no_files(tmp_path: Path) -> None:
    workspace = ScanWorkspace(tmp_path / "results", "cyber_owl_demo")
    assert workspace.prepare() is None


def test_workspace_second_archive_does_not_overwrite(tmp_path: Path) -> None:
    workspace = ScanWorkspace(tmp_path / "results", "cyber_owl_demo")
    workspace.write_text("report.html", "one")
    first = workspace.prepare()
    workspace.write_text("report.html", "two")
    second = workspace.prepare()
    assert first != second
    assert (first / "report.html").read_text() == "one"
    assert (second / "report.html").read_text() == "two"


def test_write_lines_and_logger(tmp_path: Path) -> None:
    workspace = ScanWorkspace(tmp_path / "results", "cyber_owl_demo")
    path = workspace.write_lines("post_links.txt", ["https://a", "https://b"], header="# posts")
    assert path.read_text().splitlines() == ["# posts", "https://a", "https://b"]

    logger = workspace.logger()
    logger.info("hello log")
    workspace.close_logger()
    assert "hello log" in workspace.log_path().read_text()


def test_safe_username_directory(tmp_path: Path) -> None:
    workspace = ScanWorkspace(tmp_path / "results", "../../evil")
    assert ".." not in str(workspace.directory.name)
    assert workspace.directory.parent == tmp_path / "results"
