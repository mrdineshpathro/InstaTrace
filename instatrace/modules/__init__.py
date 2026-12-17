"""Built-in discovery modules and the module registry."""

from __future__ import annotations

from collections.abc import Iterable

from .base import BaseModule, merge_outcome
from .import_modules import CommentImportModule, LikedImportModule
from .profile_module import ProfileModule
from .search_modules import (
    CommentsModule,
    DorkSearchModule,
    ExternalMentionsModule,
    HashtagsModule,
    MentionsModule,
    PostsModule,
    ReelsModule,
)
from .url_module import UrlValidationModule, check_public_url

#: Deterministic execution order for ``--module all``.
MODULE_ORDER: tuple[str, ...] = (
    "profile",
    "posts",
    "reels",
    "mentions",
    "comments",
    "hashtags",
    "external",
    "liked",
    "comment_import",
    "urls",
)

BUILTIN_MODULE_CLASSES: tuple[type[BaseModule], ...] = (
    ProfileModule,
    PostsModule,
    ReelsModule,
    MentionsModule,
    CommentsModule,
    HashtagsModule,
    ExternalMentionsModule,
    LikedImportModule,
    CommentImportModule,
    UrlValidationModule,
)


def builtin_modules() -> list[BaseModule]:
    """Instantiate every built-in module."""
    return [cls() for cls in BUILTIN_MODULE_CLASSES]


def module_registry(extra: Iterable[BaseModule] | None = None) -> dict[str, BaseModule]:
    """Ordered mapping of module name -> instance (built-ins first, plugins after)."""
    registry: dict[str, BaseModule] = {module.name: module for module in builtin_modules()}
    for module in extra or []:
        registry.setdefault(module.name, module)
    return registry


def ordered_modules(
    selected: Iterable[str],
    extra: Iterable[BaseModule] | None = None,
) -> list[BaseModule]:
    """Return the selected modules in deterministic execution order."""
    registry = module_registry(extra)
    wanted = list(dict.fromkeys(selected))
    known_order = [name for name in MODULE_ORDER if name in registry]
    plugin_order = [name for name in registry if name not in MODULE_ORDER]
    ordered: list[BaseModule] = []
    for name in known_order + plugin_order:
        if name in wanted:
            ordered.append(registry[name])
    return ordered


def module_names(extra: Iterable[BaseModule] | None = None) -> list[str]:
    registry = module_registry(extra)
    return [name for name in MODULE_ORDER if name in registry] + [
        name for name in registry if name not in MODULE_ORDER
    ]


__all__ = [
    "BaseModule",
    "BUILTIN_MODULE_CLASSES",
    "CommentImportModule",
    "CommentsModule",
    "DorkSearchModule",
    "ExternalMentionsModule",
    "HashtagsModule",
    "LikedImportModule",
    "MODULE_ORDER",
    "MentionsModule",
    "PostsModule",
    "ProfileModule",
    "ReelsModule",
    "UrlValidationModule",
    "builtin_modules",
    "check_public_url",
    "merge_outcome",
    "module_names",
    "module_registry",
    "ordered_modules",
]
