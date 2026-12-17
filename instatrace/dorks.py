"""Google-style dork generation for public Instagram discovery.

Dorks are plain search-engine queries. InstaTrace never bypasses a provider's
CAPTCHA, authentication, rate limit or privacy settings; when a provider blocks
automated access the query is reported as ``blocked`` and the user can open the
same query manually with ``--open``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from urllib.parse import quote_plus

from .config import AppConfig
from .search import build_provider
from .utils import validate_username

#: Search-backed modules and the dork templates they use.
DORK_MODULES: tuple[str, ...] = (
    "profile",
    "posts",
    "reels",
    "mentions",
    "comments",
    "hashtags",
    "external",
)

#: Authorized-import modules are offline and have no dorks.
OFFLINE_MODULES: tuple[str, ...] = ("liked", "comment_import", "urls")

#: Every module name accepted on the command line.
ALL_MODULES: tuple[str, ...] = ("all",) + DORK_MODULES + OFFLINE_MODULES

DORK_TEMPLATES: dict[str, tuple[str, ...]] = {
    "profile": (
        'site:instagram.com "{username}"',
        "site:instagram.com/{username}/",
        'site:instagram.com "{username}" "instagram photos"',
        '"{username}" instagram profile',
    ),
    "posts": (
        'site:instagram.com/p/ "@{username}"',
        'site:instagram.com/p/ "{username}"',
        'site:instagram.com "{username}" "post"',
        '"instagram.com/p/" "{username}"',
    ),
    "reels": (
        'site:instagram.com/reel/ "@{username}"',
        'site:instagram.com/reel/ "{username}"',
        'site:instagram.com/reels/ "{username}"',
    ),
    "mentions": (
        'site:instagram.com "{username}" "mentioned"',
        'site:instagram.com "{username}" "tagged"',
        'site:instagram.com "@{username}" -inurl:/{username}/',
        'site:instagram.com "{username}" "in this photo"',
    ),
    "comments": (
        'site:instagram.com "{username}" "comment"',
        'site:instagram.com/p/ "@{username}" "comment"',
        'site:instagram.com "{username}" "comments"',
    ),
    "hashtags": (
        'site:instagram.com/explore/tags/ "{username}"',
        'site:instagram.com "{username}" hashtag',
    ),
    "external": (
        '"{username}" "instagram" -site:instagram.com',
        '"{username}" "@{username}" -site:instagram.com',
    ),
}


@dataclass(slots=True)
class Dork:
    """One fully rendered query for one engine."""

    module: str
    query: str
    engine: str = ""
    url: str = ""

    def __str__(self) -> str:  # pragma: no cover - convenience only
        return f"[{self.module}/{self.engine or 'any'}] {self.query}"


@dataclass(slots=True)
class DorkSet:
    """All dorks generated for a scan."""

    username: str
    dorks: list[Dork] = field(default_factory=list)

    def by_module(self) -> dict[str, list[Dork]]:
        grouped: dict[str, list[Dork]] = {}
        for dork in self.dorks:
            grouped.setdefault(dork.module, []).append(dork)
        return grouped

    def queries(self, unique: bool = True) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for dork in self.dorks:
            if unique and dork.query in seen:
                continue
            seen.add(dork.query)
            ordered.append(dork.query)
        return ordered

    def __len__(self) -> int:
        return len(self.dorks)


def expand_modules(
    modules: Iterable[str] | None, extra: Iterable[str] = ()
) -> list[str]:
    """Normalise ``--module`` values into a concrete module order.

    ``all`` expands to every module, ``dorks`` to the search-backed modules only.
    ``extra`` lists additional (plugin) module names that are accepted verbatim.
    Unknown names raise ``ValueError``.
    """
    extra_names = [str(name).strip().lower() for name in extra if str(name).strip()]
    known = tuple(ALL_MODULES) + tuple(extra_names)

    if not modules:
        return list(DORK_MODULES)

    requested: list[str] = []
    for raw in modules:
        for name in str(raw).replace(",", " ").split():
            key = name.strip().lower()
            if not key:
                continue
            if key == "dorks":
                requested.extend(DORK_MODULES)
                continue
            if key == "all":
                requested.extend(DORK_MODULES + OFFLINE_MODULES + tuple(extra_names))
                continue
            if key not in known:
                raise ValueError(
                    f"Unknown module '{name}'. Choose from: {', '.join(known)}"
                )
            requested.append(key)

    ordered: list[str] = []
    for name in DORK_MODULES + OFFLINE_MODULES + tuple(extra_names):
        if name in requested and name not in ordered:
            ordered.append(name)
    if not ordered:
        return list(DORK_MODULES)
    return ordered


def render_queries(username: str, modules: Iterable[str] | None = None) -> list[tuple[str, str]]:
    """Return ``(module, query)`` pairs for the requested modules."""
    target = validate_username(username)
    selected = expand_modules(modules)
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for module in selected:
        templates = DORK_TEMPLATES.get(module, ())
        for template in templates:
            query = template.format(username=target)
            if query in seen:
                continue
            seen.add(query)
            pairs.append((module, query))
    return pairs


def build_dorks(
    username: str,
    modules: Iterable[str] | None = None,
    engines: Sequence[str] | None = None,
    config: AppConfig | None = None,
) -> DorkSet:
    """Generate a :class:`DorkSet` with one entry per (module, query, engine)."""
    target = validate_username(username)
    dork_set = DorkSet(username=target)
    engine_names = [str(engine).strip().lower() for engine in (engines or []) if str(engine).strip()]

    urls_by_engine: dict[str, object] = {}
    if config is not None:
        for engine in engine_names:
            try:
                urls_by_engine[engine] = build_provider(engine, config)
            except ValueError:
                continue

    for module, query in render_queries(target, modules):
        if not engine_names:
            dork_set.dorks.append(Dork(module=module, query=query))
            continue
        for engine in engine_names:
            provider = urls_by_engine.get(engine)
            if provider is None:
                url = f"https://duckduckgo.com/?q={quote_plus(query)}"
            else:
                try:
                    url = provider.dork_url(query)  # type: ignore[attr-defined]
                except NotImplementedError:
                    url = f"https://duckduckgo.com/?q={quote_plus(query)}"
            dork_set.dorks.append(Dork(module=module, query=query, engine=engine, url=url))
    return dork_set


def dorks_as_text(dork_set: DorkSet) -> str:
    """Render dorks.txt content: grouped queries plus copy/paste engine URLs."""
    lines = [
        f"# InstaTrace dorks for @{dork_set.username}",
        "# Queries are public search-engine syntax. Open them manually or run a scan.",
        "",
    ]
    grouped = dork_set.by_module()
    for module in DORK_MODULES:
        entries = grouped.get(module)
        if not entries:
            continue
        lines.append(f"## {module}")
        queries = []
        for entry in entries:
            if entry.query not in queries:
                queries.append(entry.query)
        for query in queries:
            lines.append(query)
        urls = [entry for entry in entries if entry.url]
        if urls:
            lines.append("")
            lines.append("### Ready-to-open URLs")
            for entry in urls:
                label = entry.engine or "search"
                lines.append(f"[{label}] {entry.url}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "ALL_MODULES",
    "DORK_MODULES",
    "DORK_TEMPLATES",
    "Dork",
    "DorkSet",
    "OFFLINE_MODULES",
    "build_dorks",
    "dorks_as_text",
    "expand_modules",
    "render_queries",
]
