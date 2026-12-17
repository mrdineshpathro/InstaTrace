"""Permitted search-engine dorks for public Instagram URL discovery.

Queries are generated locally from the username. InstaTrace sends only these
queries to the selected search engines; it never visits Instagram while
discovering links and never attempts to authenticate.
"""

from __future__ import annotations

from .config import DEPTHS
from .utils import validate_username

MODULES: tuple[str, ...] = ("profile", "posts", "reels", "mentions", "comments")

MODULE_LABELS: dict[str, str] = {
    "profile": "Instagram profile links",
    "posts": "Instagram post links",
    "reels": "Instagram Reel links",
    "mentions": "public mention links",
    "comments": "publicly indexed comment links",
}

#: Ordered from broad to narrow. The configured depth selects a prefix.
DORK_TEMPLATES: dict[str, tuple[str, ...]] = {
    "profile": (
        '"{username}" site:instagram.com',
        '"@{username}" site:instagram.com',
        'site:instagram.com "{username}" profile',
    ),
    "posts": (
        '"{username}" site:instagram.com/p/',
        '"@{username}" site:instagram.com/p/',
        '"instagram.com/{username}/p/"',
    ),
    "reels": (
        '"{username}" site:instagram.com/reel/',
        '"@{username}" site:instagram.com/reel/',
        '"instagram.com/{username}/reel/"',
    ),
    "mentions": (
        '"@{username}" site:instagram.com',
        '"{username}" mentioned site:instagram.com',
        'site:instagram.com "instagram.com/{username}"',
    ),
    "comments": (
        '"@{username}" commented site:instagram.com',
        '"@{username}" comment site:instagram.com',
        'site:instagram.com "comment" "@{username}"',
    ),
}


def expand_modules(value: str | None) -> list[str]:
    """Expand ``all`` or a comma-separated module list into ordered modules."""
    if not value:
        return list(MODULES)
    cleaned = str(value).strip().lower()
    if cleaned in {"all", "*"}:
        return list(MODULES)
    requested = [part.strip() for part in cleaned.split(",") if part.strip()]
    unknown = [name for name in requested if name not in MODULES]
    if unknown:
        raise ValueError(
            f"Unknown module(s): {', '.join(unknown)}. Choose from {', '.join(MODULES)} or all."
        )
    return [name for name in MODULES if name in requested]


def render_queries(username: str, module: str, depth: str = "standard") -> list[str]:
    """Render the queries for one module at the chosen depth."""
    handle = validate_username(username)
    if module not in DORK_TEMPLATES:
        raise ValueError(f"Unknown module: {module}")
    if depth not in DEPTHS:
        raise ValueError(f"Unknown depth: {depth}")
    templates = DORK_TEMPLATES[module][: DEPTHS[depth]]
    return [template.format(username=handle) for template in templates]


def build_dorks(
    username: str, modules: str | list[str] | None = None, depth: str = "standard"
) -> dict[str, list[str]]:
    """Return an ordered mapping of module -> queries for ``username``."""
    if isinstance(modules, str):
        chosen = expand_modules(modules)
    elif modules is None:
        chosen = list(MODULES)
    else:
        chosen = [name for name in MODULES if name in set(modules)]
    return {module: render_queries(username, module, depth) for module in chosen}


__all__ = [
    "DORK_TEMPLATES",
    "MODULES",
    "MODULE_LABELS",
    "build_dorks",
    "expand_modules",
    "render_queries",
]
