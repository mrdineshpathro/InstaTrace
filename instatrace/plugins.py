"""Optional drop-in module loader for ``modules/*.py``.

Plugins are ordinary local Python files that expose ``MODULE`` (a
:class:`~instatrace.modules.base.BaseModule` instance or subclass) or
``MODULES`` (an iterable of them). Loading a plugin executes its code, so only
install plugins you trust.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .config import AppConfig
from .modules.base import BaseModule


@dataclass
class PluginLoadResult:
    modules: list[BaseModule] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [module.name for module in self.modules]


def plugin_directory(config: AppConfig | None = None) -> Path:
    root = config.root if config is not None else Path.cwd()
    return Path(root) / "modules"


def discover_plugin_files(directory: Path) -> list[Path]:
    if not directory.exists() or not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.glob("*.py")
        if path.is_file() and not path.name.startswith("_")
    )


def _coerce_modules(payload: object, seen_names: set[str], source: str, errors: list[str]) -> list[BaseModule]:
    modules: list[BaseModule] = []
    if payload is None:
        return modules
    candidates: Iterable[object]
    if isinstance(payload, (list, tuple, set)):
        candidates = payload
    else:
        candidates = [payload]
    for candidate in candidates:
        instance: BaseModule | None = None
        if isinstance(candidate, BaseModule):
            instance = candidate
        elif isinstance(candidate, type) and issubclass(candidate, BaseModule):
            try:
                instance = candidate()
            except Exception as exc:
                errors.append(f"{source}: cannot instantiate {candidate!r}: {exc}")
                continue
        else:
            errors.append(f"{source}: MODULE must be a BaseModule instance or subclass, got {type(candidate)!r}")
            continue
        name = str(getattr(instance, "name", "") or "")
        if not name or name == "base":
            errors.append(f"{source}: module has no usable name")
            continue
        if name in seen_names:
            errors.append(f"{source}: duplicate module name '{name}' ignored")
            continue
        seen_names.add(name)
        modules.append(instance)
    return modules


def load_plugins(
    directory: Path | None = None,
    config: AppConfig | None = None,
    *,
    logger: object = None,
) -> PluginLoadResult:
    """Load every plugin file; failures are reported, never fatal."""
    target = directory or plugin_directory(config)
    result = PluginLoadResult()
    seen: set[str] = set()
    for path in discover_plugin_files(target):
        result.files.append(str(path))
        module_name = f"instatrace_plugin_{path.stem}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                result.errors.append(f"{path.name}: cannot create import spec")
                continue
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
        except Exception as exc:  # plugin code is untrusted at this point
            result.errors.append(f"{path.name}: {exc}")
            sys.modules.pop(module_name, None)
            continue
        payload = getattr(module, "MODULES", None)
        if payload is None:
            payload = getattr(module, "MODULE", None)
        if payload is None:
            result.errors.append(f"{path.name}: no MODULE or MODULES defined")
            continue
        result.modules.extend(_coerce_modules(payload, seen, path.name, result.errors))
    if logger is not None:
        for message in result.errors:
            logger.warning("Plugin: %s", message)
    return result


__all__ = [
    "PluginLoadResult",
    "discover_plugin_files",
    "load_plugins",
    "plugin_directory",
]
