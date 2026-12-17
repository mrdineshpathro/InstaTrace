"""Scan orchestration: database session, modules, reports and logging."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import AppConfig
from .context import ModuleOutcome, ScanContext, ScanOptions
from .control import ScanCancelled, ScanControl, ScanProgress
from .database import Database
from .dorks import DORK_MODULES, build_dorks, dorks_as_text, expand_modules, render_queries
from .http import HttpSettings, RateLimiter, build_client
from .models import ScanSummary, isoformat, utcnow
from .modules import ordered_modules
from .plugins import PluginLoadResult, load_plugins
from .report import ReportGenerator
from .search import SearchProvider, build_provider, known_providers
from .utils import validate_username
from .workspace import ScanWorkspace


@dataclass
class ScanResult:
    """Everything a completed (or resumed) scan produced."""

    scan_id: int
    summary: ScanSummary
    workspace: ScanWorkspace
    files: dict[str, Path] = field(default_factory=dict)
    outcomes: list[ModuleOutcome] = field(default_factory=list)
    resumed: bool = False
    cancelled: bool = False
    plugins: PluginLoadResult | None = None

    @property
    def report_path(self) -> Path | None:
        return self.files.get("report.html")

    @property
    def results_dir(self) -> Path:
        return self.workspace.directory


class ScannerError(RuntimeError):
    """Raised when a scan cannot be started at all."""


class Scanner:
    """Runs modules, persists results and writes reports."""

    def __init__(
        self,
        config: AppConfig,
        db: Database | None = None,
        emit: Any | None = None,
        control: ScanControl | None = None,
    ) -> None:
        self.config = config
        self._owns_db = db is None
        self.db = db or Database(config.database())
        self.db.connect()
        self.emit = emit or (lambda event, message, data=None: None)
        self.control = control
        self.plugins: PluginLoadResult = PluginLoadResult()
        self.logger: logging.Logger = logging.getLogger("instatrace.scanner")

    # ------------------------------------------------------------- providers
    def _build_providers(self, engine_names: list[str]) -> tuple[list[SearchProvider], list[str]]:
        providers: list[SearchProvider] = []
        notes: list[str] = []
        for name in engine_names:
            try:
                provider = build_provider(name, self.config)
            except ValueError:
                notes.append(f"Unknown search engine '{name}' ignored.")
                continue
            ok, reason = provider.availability()
            if not ok:
                notes.append(f"Provider '{name}' is unavailable: {reason}")
                continue
            providers.append(provider)
        return providers, notes

    # ------------------------------------------------------------------ run
    async def run(self, options: ScanOptions) -> ScanResult:
        username = validate_username(options.username)
        options.username = username

        self.plugins = load_plugins(config=self.config, logger=self.logger)
        for problem in self.plugins.errors:
            self.emit("warning", f"Plugin: {problem}", {"plugin_error": problem})

        try:
            selected = expand_modules(options.modules, extra=self.plugins.names)
        except ValueError as exc:
            raise ScannerError(str(exc)) from exc
        modules = ordered_modules(selected, extra=self.plugins.modules)
        if not modules:
            raise ScannerError("No runnable modules were selected.")

        engine_names = [str(name).strip().lower() for name in (options.engines or self.config.providers)]
        if not engine_names:
            engine_names = ["manual"]
        providers, provider_notes = self._build_providers(engine_names)
        if not providers:
            providers = [build_provider("manual", self.config)]
            provider_notes.append(
                "No search provider was usable; falling back to manual dork URLs only."
            )

        needs_search = any(module.name in DORK_MODULES for module in modules)
        if needs_search and not providers:
            raise ScannerError(
                "Search modules were requested but no search provider is available. "
                f"Known providers: {', '.join(known_providers())}."
            )

        # ---------------------------------------------------------- workspace
        workspace = ScanWorkspace(self.config.output_dir, username)
        resumed = False
        resumable = self.db.find_resumable_scan(username) if options.resume else None
        if options.resume and resumable is None:
            provider_notes.append("No interrupted scan was found; started a fresh scan.")
            self.emit("info", "Nothing to resume — starting a new scan.", {})

        if resumable is not None:
            scan_id = int(resumable["id"])
            resumed = True
            if resumable["results_dir"] and Path(str(resumable["results_dir"])) != workspace.directory:
                provider_notes.append(
                    "Previous scan used a different output directory; results continue in "
                    f"{workspace.directory}."
                )
            workspace.prepare(archive=False)
            self.db.update_scan(scan_id, status="running", results_dir=str(workspace.directory))
        else:
            self.db.mark_stale_scans(username)
            archived = workspace.prepare(archive=options.archive)
            scan_id = self.db.start_scan(
                username,
                engine=",".join(provider.name for provider in providers),
                depth=options.depth,
                modules=[module.name for module in modules],
                results_dir=str(workspace.directory),
            )
            if archived is not None:
                self.emit("info", f"Previous report archived to {archived}", {"archive": str(archived)})

        self.logger = workspace.logger()
        self.logger.info("=== InstaTrace scan #%s for @%s ===", scan_id, username)
        self.logger.info("Modules: %s", ", ".join(module.name for module in modules))
        self.logger.info("Engines: %s", ", ".join(provider.name for provider in providers))
        for note in provider_notes:
            self.logger.info("Note: %s", note)
            if not resumed:
                self.db.add_scan_note(scan_id, note)

        dork_modules = [name for name in selected if name in DORK_MODULES] or ["profile"]
        dork_set = build_dorks(username, dork_modules, [p.name for p in providers], self.config)
        dork_text = dorks_as_text(dork_set)
        dorks_path = workspace.write_text("dorks.txt", dork_text)
        self.logger.info("Wrote %s dorks to %s", len(dork_set), dorks_path)

        # Planned query count drives the deterministic progress bar in the UI.
        total_queries = 0
        for module in modules:
            if module.name not in DORK_MODULES:
                continue
            try:
                total_queries += len(
                    [query for _module, query in render_queries(username, [module.name])]
                ) * len(providers)
            except ValueError:  # plugin modules have no dork templates
                continue

        progress = ScanProgress(
            username=username,
            scan_id=scan_id,
            total_queries=total_queries,
            modules_total=len(modules),
            current_module=modules[0].name if modules else "",
            current_label=modules[0].label if modules else "",
            state="running",
        )
        self.emit(
            "started",
            f"Scan #{scan_id} started for @{username}",
            {
                "scan_id": scan_id,
                "username": username,
                "engine": ",".join(provider.name for provider in providers),
                "depth": options.depth,
                "modules": [module.name for module in modules],
                "total_queries": total_queries,
                "started_at": isoformat(utcnow()),
            },
        )

        outcomes: list[ModuleOutcome] = []
        client = build_client(HttpSettings.from_config(self.config))
        rate_limiter = RateLimiter(self.config.rate_limit, burst=max(1, self.config.concurrency))
        context = ScanContext(
            db=self.db,
            scan_id=scan_id,
            username=username,
            config=self.config,
            workspace=workspace,
            options=options,
            client=client,
            rate_limiter=rate_limiter,
            providers=providers,
            logger=self.logger,
            emit=lambda event, message, data=None: self.emit(event, message, data or {}),
            control=self.control,
            progress=progress,
        )

        cancelled = False
        try:
            for index, module in enumerate(modules):
                if self.control is not None:
                    await self.control.checkpoint()
                progress.current_module = module.name
                progress.current_label = module.label
                progress.modules_done = index
                self.emit(
                    "stage",
                    f"Module {module.name}: {module.label}",
                    {
                        "module": module.name,
                        "label": module.label,
                        "index": index + 1,
                        "total": len(modules),
                        "progress": progress.snapshot(),
                    },
                )
                self.logger.info("--- module %s ---", module.name)
                try:
                    outcome = await module.run(context)
                except ScanCancelled:
                    raise
                except Exception as exc:  # a broken module must not kill the scan
                    self.logger.exception("Module %s failed", module.name)
                    outcome = ModuleOutcome(name=module.name, status="failed")
                    outcome.note(f"Module crashed: {exc}")
                    context.outcomes.append(outcome)
                    self.emit("warning", f"Module {module.name} failed: {exc}", {"module": module.name})
                outcomes.append(outcome)
                progress.modules_done = index + 1
                context._emit_progress(force=True, message=f"Module {module.name} complete")
            if self.control is not None:
                await self.control.checkpoint()
        except ScanCancelled:
            cancelled = True
            progress.state = "cancelled"
            self.db.add_scan_note(
                scan_id, "Scan cancelled by user; partial results are preserved and reports were generated."
            )
            self.logger.warning("Scan #%s cancelled by user", scan_id)
            self.emit(
                "cancelled",
                "Scan cancelled; writing partial reports",
                {"scan_id": scan_id, "progress": progress.snapshot()},
            )
        finally:
            await client.aclose()

        summary = self.db.scan_summary(scan_id)
        self._add_final_notes(scan_id, summary, outcomes, provider_notes)

        files: dict[str, Path] = {}
        if cancelled:
            status = "cancelled"
        elif any(o.status in {"ok", "partial"} for o in outcomes):
            status = "completed"
        else:
            status = "partial"
        try:
            generator = ReportGenerator(self.config, self.db)
            files = generator.write(
                scan_id,
                workspace,
                formats=options.formats or ["html"],
                dorks_text=dork_text,
            )
            self.emit(
                "reports",
                "Reports written",
                {"files": {name: str(path) for name, path in files.items()}},
            )
        except Exception as exc:
            self.logger.exception("Report generation failed")
            self.emit("warning", f"Report generation failed: {exc}", {})
            self.db.add_scan_note(scan_id, f"Report generation failed: {exc}")
            status = "partial"

        summary = self.db.scan_summary(scan_id)
        self.db.finish_scan(scan_id, status, str(files.get("report.html", "")))
        summary = self.db.scan_summary(scan_id)
        self.logger.info(
            "Scan #%s finished with status %s: %s URLs, %s queries",
            scan_id,
            status,
            summary.urls_total,
            summary.queries,
        )
        progress.state = status
        progress.urls = summary.urls_total
        progress.modules_done = len(outcomes)
        self.emit(
            "finished",
            f"Scan #{scan_id} finished: {summary.urls_total} URLs discovered",
            {
                "scan_id": scan_id,
                "status": status,
                "urls": summary.urls_total,
                "summary": summary.to_dict(),
                "progress": progress.snapshot(),
                "cancelled": cancelled,
            },
        )
        workspace.close_logger()
        if self._owns_db:
            self.db.close()

        return ScanResult(
            scan_id=scan_id,
            summary=summary,
            workspace=workspace,
            files=files,
            outcomes=outcomes,
            resumed=resumed,
            cancelled=cancelled,
            plugins=self.plugins,
        )

    # ---------------------------------------------------------------- notes
    def _add_final_notes(
        self,
        scan_id: int,
        summary: ScanSummary,
        outcomes: list[ModuleOutcome],
        provider_notes: list[str],
    ) -> None:
        notes: list[str] = []
        failed = [outcome for outcome in outcomes if outcome.status == "failed"]
        if summary.urls_total == 0:
            notes.append(
                "No public URLs were discovered. This usually means the account is private, "
                "does not exist, is not indexed for the selected queries, or the providers "
                "blocked automated access."
            )
        if failed and len(failed) == len(outcomes):
            notes.append("Every selected module failed; see scan.log for details.")
        blocked = sum(
            1
            for outcome in outcomes
            for note in outcome.notes
            if "blocked" in note.lower()
        )
        if blocked:
            notes.append(
                "One or more search providers refused automated access (CAPTCHA/rate limit). "
                "InstaTrace does not bypass this; use the manual engine, add an API key, or retry later."
            )
        for outcome in outcomes:
            for note in outcome.notes:
                if note and note not in notes:
                    notes.append(note[:300])
                if len(notes) >= 20:
                    break
        for note in notes:
            self.logger.info("Final note: %s", note)
            self.db.add_scan_note(scan_id, note)


def run_scan(
    config: AppConfig,
    options: ScanOptions,
    db: Database | None = None,
    emit: Any | None = None,
    control: ScanControl | None = None,
) -> ScanResult:
    """Synchronous wrapper around :meth:`Scanner.run`."""
    scanner = Scanner(config, db=db, emit=emit, control=control)
    return asyncio.run(scanner.run(options))


async def run_scan_async(
    config: AppConfig,
    options: ScanOptions,
    db: Database | None = None,
    emit: Any | None = None,
    control: ScanControl | None = None,
) -> ScanResult:
    scanner = Scanner(config, db=db, emit=emit, control=control)
    return await scanner.run(options)


__all__ = ["ScanResult", "Scanner", "ScannerError", "run_scan", "run_scan_async"]
