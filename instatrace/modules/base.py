"""Module interface for InstaTrace discovery modules."""

from __future__ import annotations

import abc

from ..context import ModuleOutcome, ScanContext


class BaseModule(abc.ABC):
    """A single, independently runnable discovery module."""

    name: str = "base"
    label: str = "Base module"
    description: str = ""
    #: True when the module never performs network requests itself.
    offline: bool = False

    @abc.abstractmethod
    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        """Execute the module and return its outcome."""

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<{self.__class__.__name__} name={self.name!r}>"


def merge_outcome(target: ModuleOutcome, child: ModuleOutcome) -> ModuleOutcome:
    """Fold one module outcome into another (used by composite modules)."""
    target.discovered += child.discovered
    target.queries += child.queries
    target.failed_queries += child.failed_queries
    for note in child.notes:
        target.note(note)
    if child.status == "failed":
        target.status = "failed" if target.discovered == 0 else "partial"
    elif child.status == "partial" and target.status == "ok":
        target.status = "partial"
    elif child.status == "skipped" and target.status == "ok" and target.discovered == 0:
        target.status = "skipped"
    return target


__all__ = ["BaseModule", "merge_outcome"]
