"""Shared scan context passed to every discovery module."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .config import DEPTHS, AppConfig
from .database import Database
from .dorks import render_queries
from .extract import DiscoveredURL, discover_from_hit
from .http import RateLimiter
from .models import ImportResult, SearchHit
from .search import SearchProvider, SearchResult
from .workspace import ScanWorkspace

EventEmitter = Callable[[str, str, dict[str, Any]], None]


def _noop_emit(event: str, message: str, data: dict[str, Any]) -> None:  # pragma: no cover
    return None


@dataclass
class ScanOptions:
    """Everything the user chose for this run."""

    username: str
    modules: list[str] = field(default_factory=list)
    engines: list[str] = field(default_factory=list)
    depth: str = "standard"
    formats: list[str] = field(default_factory=lambda: ["html"])
    resume: bool = False
    archive: bool = True
    validate_network: bool = False
    import_files: dict[str, Path] = field(default_factory=dict)

    def results_per_query(self) -> int:
        return DEPTHS.get(self.depth, DEPTHS["standard"])


@dataclass
class ModuleOutcome:
    """Result of one discovery module."""

    name: str
    status: str = "ok"  # ok | skipped | partial | failed
    discovered: int = 0
    queries: int = 0
    failed_queries: int = 0
    notes: list[str] = field(default_factory=list)

    def note(self, message: str) -> None:
        if message and message not in self.notes:
            self.notes.append(message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "discovered": self.discovered,
            "queries": self.queries,
            "failed_queries": self.failed_queries,
            "notes": list(self.notes),
        }


@dataclass
class ScanContext:
    """Runtime services and state shared by modules."""

    db: Database
    scan_id: int
    username: str
    config: AppConfig
    workspace: ScanWorkspace
    options: ScanOptions
    client: httpx.AsyncClient
    rate_limiter: RateLimiter
    providers: list[SearchProvider]
    logger: logging.Logger
    emit: EventEmitter = _noop_emit
    outcomes: list[ModuleOutcome] = field(default_factory=list)

    # --------------------------------------------------------------- helpers
    def log(self, message: str, level: int = logging.INFO) -> None:
        self.logger.log(level, message)

    def announce(self, message: str, **data: Any) -> None:
        self.emit("info", message, data)

    def warn(self, message: str, **data: Any) -> None:
        self.log(f"WARNING: {message}")
        self.emit("warning", message, data)

    def dork_urls(self) -> list[str]:
        urls: list[str] = []
        for provider in self.providers:
            for _module, query in render_queries(self.username, self.options.modules):
                try:
                    url = provider.dork_url(query)
                except NotImplementedError:  # pragma: no cover
                    continue
                if url not in urls:
                    urls.append(url)
        return urls

    # ---------------------------------------------------------------- search
    async def run_dorks(self, module: str) -> ModuleOutcome:
        """Run every built-in dork template for ``module`` across configured engines."""
        try:
            queries = [query for _module, query in render_queries(self.username, [module])]
        except ValueError as exc:
            outcome = ModuleOutcome(name=module, status="skipped")
            outcome.note(str(exc))
            return outcome
        return await self.run_queries(module, queries)

    async def run_queries(self, module: str, queries: list[str]) -> ModuleOutcome:
        """Run an explicit list of search queries across the configured engines."""
        outcome = ModuleOutcome(name=module)
        if not queries:
            outcome.status = "skipped"
            outcome.note(f"No queries supplied for module '{module}'.")
            return outcome

        completed: set[tuple[str, str]] = (
            self.db.completed_queries(self.scan_id) if self.options.resume else set()
        )
        limit = self.options.results_per_query()
        tasks: list[tuple[SearchProvider, str]] = []
        manual_notes: list[str] = []

        for provider in self.providers:
            if provider.supports_manual:
                for query in queries:
                    self.db.record_query(
                        self.scan_id,
                        engine=provider.name,
                        module=module,
                        query=query,
                        status="manual",
                        result_count=0,
                        error="Manual mode: open the dork URL in a browser.",
                    )
                    manual_notes.append(f"[{provider.name}] {query} → {provider.dork_url(query)}")
                continue
            for query in queries:
                if (provider.name, query) in completed:
                    self.log(f"Resuming: skipping completed query [{provider.name}] {query}")
                    continue
                tasks.append((provider, query))

        if manual_notes:
            outcome.status = "partial"
            outcome.note("Manual mode: dork URLs generated for browser use (no automated requests).")
            self.emit("manual", "Manual dork URLs generated", {"urls": manual_notes})
            for line in manual_notes:
                self.log(f"MANUAL {line}")

        if not tasks:
            if outcome.status == "ok":
                self.log(f"Module {module}: no pending queries (all completed already).")
                outcome.note("All queries were already completed for this scan.")
            return outcome

        semaphore = asyncio.Semaphore(max(1, self.config.concurrency))

        async def execute(provider: SearchProvider, query: str) -> tuple[SearchProvider, str, SearchResult]:
            async with semaphore:
                try:
                    result = await provider.search(
                        self.client, query, limit=limit, rate_limiter=self.rate_limiter
                    )
                except asyncio.CancelledError:  # pragma: no cover - cooperative cancel
                    raise
                except Exception as exc:  # defensive: providers should never raise
                    self.log(f"Provider {provider.name} raised: {exc}", logging.ERROR)
                    result = SearchResult(
                        engine=provider.name, query=query, status="error", error=str(exc)
                    )
                return provider, query, result

        results = await asyncio.gather(*(execute(provider, query) for provider, query in tasks))

        for provider, query, result in results:
            outcome.queries += 1
            self.db.record_query(
                self.scan_id,
                engine=provider.name,
                module=module,
                query=query,
                status=result.status,
                result_count=result.count,
                error=result.error,
            )
            if result.status in {"error", "blocked"}:
                outcome.failed_queries += 1
                outcome.note(f"[{provider.name}] {result.status}: {result.error}")
                self.warn(f"{provider.name}: {result.status} for '{query}'", engine=provider.name)
                self.log(f"[{provider.name}] {query} → {result.status}: {result.error}")
                continue

            hits: list[SearchHit] = result.hits
            added = 0
            for hit in hits:
                items = discover_from_hit(hit, self.username, module=module)
                added += await self.add_urls(items, module)
            outcome.discovered += added
            self.log(f"[{provider.name}] {query} → {len(hits)} hits, {added} new URLs")
            self.emit(
                "query",
                f"[{provider.name}] {query} → {len(hits)} hits, {added} new URLs",
                {"engine": provider.name, "query": query, "hits": len(hits), "new": added},
            )

        if outcome.queries and outcome.failed_queries == outcome.queries:
            outcome.status = "failed"
        elif outcome.failed_queries:
            outcome.status = "partial"
        return outcome

    # ------------------------------------------------------------------ URLs
    async def add_urls(self, items: Iterable[DiscoveredURL], module: str = "") -> int:
        created = 0
        for item in items:
            if not item.module:
                item.module = module
            _url_id, is_new = self.db.add_url(self.scan_id, self.username, item)
            if is_new:
                created += 1
        return created

    def record_import(self, result: ImportResult) -> int:
        return self.db.record_import(self.username, result)

    def finish_outcome(self, outcome: ModuleOutcome) -> ModuleOutcome:
        self.outcomes.append(outcome)
        self.log(f"Module '{outcome.name}' finished: {outcome.status}")
        return outcome


__all__ = ["EventEmitter", "ModuleOutcome", "ScanContext", "ScanOptions"]
