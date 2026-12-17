from __future__ import annotations

from pathlib import Path

from instatrace.modules import module_names, module_registry
from instatrace.plugins import discover_plugin_files, load_plugins, plugin_directory

VALID_PLUGIN = """
from instatrace.context import ModuleOutcome, ScanContext
from instatrace.modules.base import BaseModule


class ProbeModule(BaseModule):
    name = "probe_module"
    label = "Probe module"

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        return ctx.finish_outcome(ModuleOutcome(name=self.name))


MODULE = ProbeModule()
"""


def test_plugin_directory(config) -> None:
    assert plugin_directory(config).name == "modules"


def test_load_valid_plugin(config, tmp_path: Path) -> None:
    directory = tmp_path / "modules"
    directory.mkdir()
    (directory / "probe.py").write_text(VALID_PLUGIN)
    result = load_plugins(directory, config)
    assert result.errors == []
    assert [module.name for module in result.modules] == ["probe_module"]
    assert result.files
    registry = module_registry(result.modules)
    assert "probe_module" in registry
    assert "probe_module" in module_names(result.modules)


def test_load_plugin_errors_are_reported(config, tmp_path: Path) -> None:
    directory = tmp_path / "modules"
    directory.mkdir()
    (directory / "broken.py").write_text("this is not python(")
    (directory / "empty.py").write_text("VALUE = 1\n")
    (directory / "_ignored.py").write_text("raise SystemExit('should not run')")
    result = load_plugins(directory, config)
    assert len(result.errors) == 2
    assert result.modules == []


def test_duplicate_plugin_names_are_ignored(config, tmp_path: Path) -> None:
    directory = tmp_path / "modules"
    directory.mkdir()
    (directory / "first.py").write_text(VALID_PLUGIN)
    (directory / "second.py").write_text(VALID_PLUGIN)
    result = load_plugins(directory, config)
    assert [module.name for module in result.modules] == ["probe_module"]
    assert any("duplicate" in error for error in result.errors)


def test_plugin_class_payload(config, tmp_path: Path) -> None:
    directory = tmp_path / "modules"
    directory.mkdir()
    (directory / "cls.py").write_text(VALID_PLUGIN.replace("MODULE = ProbeModule()", "MODULE = ProbeModule"))
    result = load_plugins(directory, config)
    assert [module.name for module in result.modules] == ["probe_module"]


def test_missing_directory_is_not_an_error(config) -> None:
    result = load_plugins(config.root / "does-not-exist", config)
    assert result.modules == [] and result.errors == []


def test_discover_plugin_files(config, tmp_path: Path) -> None:
    directory = tmp_path / "modules"
    directory.mkdir()
    (directory / "a.py").write_text("")
    (directory / "README.md").write_text("")
    (directory / "_private.py").write_text("")
    assert [path.name for path in discover_plugin_files(directory)] == ["a.py"]


def test_repository_example_plugin_loads(config) -> None:
    from pathlib import Path as _Path

    repo_modules = _Path(__file__).resolve().parents[1] / "modules"
    result = load_plugins(repo_modules, config)
    assert [module.name for module in result.modules] == ["reddit_mentions"]
    assert result.errors == []
