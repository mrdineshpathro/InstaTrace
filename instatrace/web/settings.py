"""Web server settings (bind address, port and optional access token)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]

from .. import DEFAULT_WEB_HOST, DEFAULT_WEB_PORT, GITHUB_URL, __version__
from ..config import AppConfig

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0:0:0:0:0:0:0:1"}


def is_loopback(host: str) -> bool:
    """True when binding to a loopback address (no remote exposure)."""
    value = (host or "").strip().strip("[]").lower()
    return value in LOOPBACK_HOSTS or value.startswith("127.")


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _config_web_section(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    section = data.get("web", {})
    return section if isinstance(section, dict) else {}


@dataclass
class WebSettings:
    """Resolved settings for the local dashboard."""

    host: str = DEFAULT_WEB_HOST
    port: int = DEFAULT_WEB_PORT
    token: str = ""
    open_browser: bool = False
    config_path: Path | None = None

    @property
    def loopback(self) -> bool:
        return is_loopback(self.host)

    @property
    def auth_required(self) -> bool:
        return bool(self.token)

    @property
    def url(self) -> str:
        host = self.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{self.port}"

    @property
    def local_url(self) -> str:
        """Address to open on the machine running the dashboard."""
        if not self.loopback:
            return f"http://127.0.0.1:{self.port}"
        host = self.host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{self.port}"

    def public_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "loopback": self.loopback,
            "auth_required": self.auth_required,
            "token_set": bool(self.token),
            "open_browser": self.open_browser,
            "url": self.url,
        }

    @classmethod
    def load(
        cls,
        config: AppConfig,
        *,
        host: str | None = None,
        port: int | None = None,
        token: str | None = None,
        open_browser: bool | None = None,
    ) -> WebSettings:
        section = _config_web_section(config.config_path)
        env = os.environ
        resolved_host = (
            host
            or env.get("INSTATRACE_WEB_HOST")
            or str(section.get("host") or DEFAULT_WEB_HOST)
        )
        try:
            resolved_port = int(
                port
                if port is not None
                else env.get("INSTATRACE_WEB_PORT", section.get("port") or DEFAULT_WEB_PORT)
            )
        except (TypeError, ValueError):
            resolved_port = DEFAULT_WEB_PORT
        resolved_port = max(1, min(65535, resolved_port))
        resolved_token = (
            token
            if token is not None
            else env.get("INSTATRACE_WEB_TOKEN", str(section.get("token") or ""))
        ).strip()
        resolved_browser = (
            open_browser
            if open_browser is not None
            else _as_bool(env.get("INSTATRACE_WEB_OPEN_BROWSER"), _as_bool(section.get("open_browser"), False))
        )
        return cls(
            host=str(resolved_host).strip() or DEFAULT_WEB_HOST,
            port=resolved_port,
            token=resolved_token,
            open_browser=resolved_browser,
            config_path=config.config_path,
        )

    def ensure_remote_token(self) -> tuple[str, bool]:
        """Return ``(token, generated)``; remote binding always gets a token."""
        if self.token:
            return self.token, False
        self.token = secrets.token_urlsafe(24)
        return self.token, True

    def user_agent(self) -> str:
        return f"InstaTrace/{__version__} (+{GITHUB_URL})"


__all__ = ["LOOPBACK_HOSTS", "WebSettings", "is_loopback"]
