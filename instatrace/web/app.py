"""FastAPI application factory for the InstaTrace dashboard."""

from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from updater import UpdateManager, UpdateScheduler

from .. import (
    APP_NAME,
    DEVELOPER,
    DISCLAIMER,
    GITHUB_URL,
    INSTAGRAM_URL,
    SUPPORT_URL,
    WEB_DASHBOARD_URL,
    __version__,
)
from ..config import AppConfig, load_config, project_root, set_config_value
from .api import router as api_router
from .auth import (
    COOKIE_MAX_AGE,
    COOKIE_NAME,
    AuthMiddleware,
    check_login,
    is_authenticated,
    session_value,
)
from .manager import ScanManager
from .settings import WebSettings

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _safe_next(value: str | None) -> str:
    target = (value or "/").strip()
    if not target.startswith("/") or target.startswith("//"):
        return "/"
    return target


def _restart_process() -> None:
    """Replace the current process with the same command line.

    No shell is involved; the executable and argument vector are already
    trusted local values. The browser reconnects after uvicorn restarts.
    """
    executable = sys.executable
    arguments = [executable, *sys.argv]
    os.execv(executable, arguments)


def create_app(
    config: AppConfig | None = None,
    *,
    manager: ScanManager | None = None,
    web_settings: WebSettings | None = None,
    config_overrides: dict[str, Any] | None = None,
    recover_stale: bool = True,
    update_manager: UpdateManager | None = None,
    start_update_scheduler: bool = False,
) -> FastAPI:
    """Build the ASGI app.

    Background update checks are opt-in for embedded/test callers; the CLI
    launcher ``serve`` enables them explicitly. Tests call this directly (with
    ``start_update_scheduler=False``); the launcher adds ``uvicorn`` on top.
    """
    config = config or load_config()
    settings = web_settings or WebSettings.load(config)
    manager = manager or ScanManager(config)
    manager.config = config
    if update_manager is None:
        # The updater always operates on the code installation, not on a
        # temporary data directory used by tests or embedded callers.
        update_root = config.root if (config.root / "VERSION").is_file() else project_root()
        update_manager = UpdateManager(
            update_root,
            database_path=config.database(),
            config_path=config.config_path,
        )
    updates = update_manager
    scheduler = UpdateScheduler(updates) if start_update_scheduler else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.started_at = time.time()
        if recover_stale:
            manager.recover_stale()
        updates.recover_pending()
        if scheduler is not None:
            scheduler.start(startup_delay=2.0)
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.stop()
            await manager.shutdown()

    app = FastAPI(
        title=f"{APP_NAME} dashboard",
        version=__version__,
        description="Local-first public Instagram OSINT dashboard. Public or explicitly authorized data only.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.config_overrides = dict(config_overrides or {})
    app.state.manager = manager
    app.state.web_settings = settings
    app.state.web_token = settings.token
    app.state.started_at = time.time()
    app.state.update_manager = updates
    app.state.update_scheduler = scheduler
    app.state.restart_callback = (
        None if os.environ.get("INSTATRACE_DISABLE_RESTART") == "1" else _restart_process
    )

    app.add_middleware(AuthMiddleware)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(api_router)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self' ws: wss:; font-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'",
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> Any:
        token = str(getattr(request.app.state, "web_token", "") or "")
        if token and not is_authenticated(request, token):
            return RedirectResponse("/login", status_code=303)
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "app_name": APP_NAME,
                "version": __version__,
                "developer": DEVELOPER,
                "github": GITHUB_URL,
                "instagram": INSTAGRAM_URL,
                "support": SUPPORT_URL,
                "disclaimer": DISCLAIMER,
                "dashboard_url": WEB_DASHBOARD_URL,
                "auth_required": bool(token),
                "loopback": settings.loopback,
            },
        )

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, next: str = "/") -> Any:
        token = str(getattr(request.app.state, "web_token", "") or "")
        if not token or is_authenticated(request, token):
            return RedirectResponse(_safe_next(next), status_code=303)
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "app_name": APP_NAME,
                "version": __version__,
                "developer": DEVELOPER,
                "github": GITHUB_URL,
                "next": _safe_next(next),
                "error": "",
                "loopback": settings.loopback,
                "web_url": settings.url,
            },
        )

    @app.post("/login", response_class=HTMLResponse)
    def login_submit(
        request: Request,
        token: str = Form(""),
        next: str = Form("/"),
    ) -> Any:
        expected = str(getattr(request.app.state, "web_token", "") or "")
        if not expected or check_login(expected, token.strip()):
            response = RedirectResponse(_safe_next(next), status_code=303)
            if expected:
                response.set_cookie(
                    COOKIE_NAME,
                    session_value(expected),
                    max_age=COOKIE_MAX_AGE,
                    httponly=True,
                    samesite="lax",
                    secure=request.url.scheme == "https",
                )
            return response
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "app_name": APP_NAME,
                "version": __version__,
                "developer": DEVELOPER,
                "github": GITHUB_URL,
                "next": _safe_next(next),
                "error": "Invalid access token. Check the token printed by `instatrace web`.",
                "loopback": settings.loopback,
                "web_url": settings.url,
            },
            status_code=401,
        )

    @app.get("/logout")
    def logout() -> Any:
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE_NAME)
        return response

    @app.get("/healthz")
    def healthz() -> JSONResponse:
        return JSONResponse({"status": "ok", "version": __version__})

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Any:
        return RedirectResponse("/static/favicon.svg", status_code=307)

    return app


def serve(
    config: AppConfig | None = None,
    *,
    host: str | None = None,
    port: int | None = None,
    open_browser: bool = False,
    config_overrides: dict[str, Any] | None = None,
) -> None:
    """Launch uvicorn, print the dashboard address and optionally open a browser."""
    import uvicorn

    config = config or load_config()
    settings = WebSettings.load(config, host=host, port=port, open_browser=open_browser)

    generated = False
    if not settings.loopback:
        settings.token, generated = settings.ensure_remote_token()
        os.environ["INSTATRACE_WEB_TOKEN"] = settings.token
        try:
            set_config_value(config.config_path, "web.token", settings.token)
        except Exception:
            pass

    app = create_app(
        config,
        web_settings=settings,
        config_overrides=config_overrides,
        start_update_scheduler=True,
    )

    print()
    print("  " + "=" * 66)
    print(f"  {APP_NAME} v{__version__} — WEB DASHBOARD")
    print("  " + "=" * 66)
    print(f"  Local address : {settings.local_url}")
    if settings.host not in {"127.0.0.1", "localhost"}:
        print(f"  Bound to      : {settings.host}:{settings.port}")
    print(f"  Reports       : {config.output_dir}")
    print(f"  Database      : {config.database()}")
    if settings.token:
        print("  Authentication: ENABLED (token required)")
        if generated:
            print(f"  Access token  : {settings.token}")
            print(f"  (saved to {config.config_path} with mode 0600)")
    else:
        print("  Authentication: disabled (localhost only)")
    print("  Stop          : Ctrl+C")
    print("  " + "=" * 66)
    print()

    if settings.open_browser:
        def _open() -> None:
            try:
                webbrowser.open(settings.local_url)
            except Exception:  # pragma: no cover - headless
                pass

        threading.Timer(1.2, _open).start()

    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info",
        access_log=False,
    )


def dashboard_url(host: str = "127.0.0.1", port: int = 8080) -> str:
    """Return the URL the launcher displays."""
    host = host or "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}"


__all__ = ["create_app", "dashboard_url", "serve", "templates"]
