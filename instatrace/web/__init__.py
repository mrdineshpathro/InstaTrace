"""Local FastAPI dashboard for InstaTrace (v2.0)."""

from __future__ import annotations

__all__ = ["create_app", "serve"]


def create_app(*args, **kwargs):
    """Lazy wrapper so importing the subpackage stays lightweight."""
    from .app import create_app as factory

    return factory(*args, **kwargs)


def serve(*args, **kwargs):
    """Lazy wrapper around :func:`instatrace.web.app.serve`."""
    from .app import serve as runner

    return runner(*args, **kwargs)
