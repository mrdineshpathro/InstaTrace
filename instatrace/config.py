"""Configuration for the InstaTrace CLI.

There is no database and no server configuration. Settings live in an optional
JSON file (``config/config.json``) and every value can be overridden with an
environment variable for one-off runs.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .utils import ensure_dir

PROVIDER_NAMES = ("duckduckgo", "bing", "mojeek")
#: Number of queries rendered per module for each depth.
DEPTHS: dict[str, int] = {"quick": 1, "standard": 2, "deep": 3}
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36 InstaTrace"
)
TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off"}


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    return default


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def find_project_root(start: Path | None = None) -> Path:
    """Find the source checkout or installation root that holds ``VERSION``."""
    env_home = os.environ.get("INSTATRACE_HOME", "").strip()
    candidates: list[Path] = []
    if env_home:
        candidates.append(Path(env_home).expanduser())
    if start is not None:
        candidates.append(start)
    candidates.append(Path.cwd())
    candidates.append(Path(__file__).resolve().parent.parent)
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if (resolved / "VERSION").is_file():
            return resolved
    # Wheel installs do not ship VERSION at a project root. Use the working
    # directory so result files never land inside site-packages.
    return Path.cwd().resolve()


def _normalise_providers(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        raw = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple)):
        raw = [str(part).strip() for part in value]
    else:
        return PROVIDER_NAMES
    selected = tuple(name for name in PROVIDER_NAMES if name in raw)
    return selected or PROVIDER_NAMES


def _normalise_depth(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in DEPTHS else "standard"


@dataclass(frozen=True)
class AppConfig:
    """Immutable, validated run configuration."""

    root: Path
    output_dir: Path
    timeout: float = 15.0
    retries: int = 1
    rate_limit: float = 1.0
    concurrency: int = 3
    depth: str = "standard"
    providers: tuple[str, ...] = field(default=PROVIDER_NAMES)
    verify_tls: bool = True
    proxy: str | None = None
    user_agent: str = DEFAULT_USER_AGENT
    max_hits: int = 25

    @property
    def config_path(self) -> Path:
        return self.root / "config" / "config.json"

    def results_dir(self, username: str) -> Path:
        from .utils import safe_path_component

        return self.output_dir / safe_path_component(username, "unknown")

    @classmethod
    def load(
        cls,
        *,
        root: Path | str | None = None,
        config_file: Path | str | None = None,
        output_dir: Path | str | None = None,
        depth: str | None = None,
        providers: str | list[str] | tuple[str, ...] | None = None,
        timeout: float | None = None,
    ) -> AppConfig:
        root_path = Path(root).expanduser().resolve() if root else find_project_root()
        path = Path(config_file).expanduser() if config_file else root_path / "config" / "config.json"
        raw: dict[str, Any] = {}
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"Could not read configuration {path}: {exc}") from exc
            if not isinstance(loaded, dict):
                raise ValueError(f"Configuration {path} must contain a JSON object.")
            raw = loaded

        env_output = os.environ.get("INSTATRACE_OUTPUT_DIR")
        env_depth = os.environ.get("INSTATRACE_DEPTH")
        env_providers = os.environ.get("INSTATRACE_PROVIDERS")
        env_timeout = os.environ.get("INSTATRACE_TIMEOUT")
        env_rate = os.environ.get("INSTATRACE_RATE_LIMIT")
        env_concurrency = os.environ.get("INSTATRACE_CONCURRENCY")
        env_tls = os.environ.get("INSTATRACE_VERIFY_TLS")
        env_proxy = os.environ.get("INSTATRACE_PROXY")
        env_max_hits = os.environ.get("INSTATRACE_MAX_HITS")

        raw_output = os.fspath(output_dir) if output_dir else env_output or raw.get("output_dir") or "results"
        out = Path(raw_output).expanduser()
        if not out.is_absolute():
            out = root_path / out

        chosen_depth = _normalise_depth(
            depth if depth is not None else env_depth or raw.get("depth", "standard")
        )
        chosen_providers = _normalise_providers(
            providers if providers is not None else env_providers or raw.get("providers")
        )
        chosen_timeout = _as_float(env_timeout if env_timeout else raw.get("timeout", 15.0), 15.0)
        chosen_timeout = min(max(chosen_timeout, 3.0), 60.0)
        chosen_rate = _as_float(env_rate if env_rate else raw.get("rate_limit", 1.0), 1.0)
        chosen_rate = min(max(chosen_rate, 0.2), 5.0)
        chosen_concurrency = _as_int(
            env_concurrency if env_concurrency else raw.get("concurrency", 3), 3
        )
        chosen_concurrency = min(max(chosen_concurrency, 1), 8)
        max_hits = _as_int(env_max_hits if env_max_hits else raw.get("max_hits", 25), 25)
        max_hits = min(max(max_hits, 1), 100)
        retries = min(max(_as_int(raw.get("retries", 1), 1), 0), 3)
        proxy = (env_proxy or raw.get("proxy") or "").strip() or None
        user_agent = str(raw.get("user_agent") or DEFAULT_USER_AGENT).strip() or DEFAULT_USER_AGENT
        verify_tls = _as_bool(
            env_tls if env_tls is not None else raw.get("verify_tls", True), True
        )
        timeout_override = timeout if timeout is not None else chosen_timeout
        timeout_override = min(max(float(timeout_override), 3.0), 60.0)

        return cls(
            root=root_path,
            output_dir=out.resolve(),
            timeout=timeout_override,
            retries=retries,
            rate_limit=chosen_rate,
            concurrency=chosen_concurrency,
            depth=chosen_depth,
            providers=chosen_providers,
            verify_tls=verify_tls,
            proxy=proxy,
            user_agent=user_agent,
            max_hits=max_hits,
        )

    def with_overrides(self, **changes: Any) -> AppConfig:
        return replace(self, **changes)

    def as_dict(self) -> dict[str, Any]:
        return {
            "output_dir": str(self.output_dir),
            "timeout": self.timeout,
            "retries": self.retries,
            "rate_limit": self.rate_limit,
            "concurrency": self.concurrency,
            "depth": self.depth,
            "providers": list(self.providers),
            "verify_tls": self.verify_tls,
            "proxy": self.proxy,
            "user_agent": self.user_agent,
            "max_hits": self.max_hits,
        }

    def save(self, path: Path | str | None = None) -> Path:
        target = Path(path) if path else self.config_path
        ensure_dir(target.parent)
        target.write_text(json.dumps(self.as_dict(), indent=2) + "\n", encoding="utf-8")
        return target


def init_config(path: Path | str | None = None, *, force: bool = False) -> Path:
    """Create a starter config file without overwriting an existing one."""
    root = find_project_root()
    target = Path(path) if path else root / "config" / "config.json"
    if target.exists() and not force:
        return target
    ensure_dir(target.parent)
    template = {
        "output_dir": "results",
        "timeout": 15,
        "retries": 1,
        "rate_limit": 1.0,
        "concurrency": 3,
        "depth": "standard",
        "providers": list(PROVIDER_NAMES),
        "verify_tls": True,
        "proxy": None,
        "max_hits": 25,
    }
    target.write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
    return target


__all__ = [
    "DEFAULT_USER_AGENT",
    "DEPTHS",
    "PROVIDER_NAMES",
    "AppConfig",
    "find_project_root",
    "init_config",
]
