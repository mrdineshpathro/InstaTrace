"""Local AI analysis over already-collected InstaTrace evidence.

The analyzer is deliberately offline-first: it reads results from SQLite and
talks only to the user's local Ollama endpoint. It never fetches a URL, never
loads Instagram content and never lets the model supply provenance.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterable, Sequence
from typing import Any
from urllib.parse import urlparse

from ..config import AppConfig
from ..database import Database
from ..models import CATEGORIES, VERIFICATIONS, isoformat, utcnow
from .client import (
    AIConfigError,
    AIError,
    AIModel,
    AIResponseError,
    AIUnavailable,
    OllamaClient,
    parse_json_object,
)
from .prompts import (
    SYSTEM_PROMPT,
    classification_prompt,
    clean_text,
    dork_prompt,
    evidence_block,
    query_prompt,
    summary_prompt,
)

VERIFICATION_RANK = {"confirmed": 3, "probable": 2, "unverified": 1}
_BANNED_DORK_TERMS = {
    "password",
    "passwd",
    "login",
    "session",
    "cookie",
    "token",
    "captcha",
    "dm ",
    "dms",
    "direct message",
    "private",
    "credential",
    "email",
    "phone",
    "2fa",
    "one-time",
    "bypass",
    "leak",
    "dox",
}
_WORD_RE = re.compile(r"[a-z0-9_@#]{3,}")
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "what",
    "which",
    "who",
    "how",
    "does",
    "did",
    "are",
    "was",
    "were",
    "has",
    "have",
    "any",
    "all",
    "about",
    "into",
    "over",
    "under",
    "there",
    "their",
    "they",
    "you",
    "your",
    "can",
    "could",
    "should",
    "would",
    "instagram",
    "username",
    "account",
}


def _chunks(items: Sequence[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for index in range(0, len(items), max(1, size)):
        yield list(items[index : index + max(1, size)])


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def _normalise(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _url_key(value: Any) -> str:
    text = str(value or "").strip().rstrip("/")
    return text.lower()


class AIAnalyzer:
    """Classify, verify, deduplicate and summarise saved scan evidence."""

    def __init__(
        self,
        config: AppConfig,
        db: Database | None = None,
        *,
        client: OllamaClient | None = None,
    ) -> None:
        self.config = config
        self.db = db
        self._client = client

    # --------------------------------------------------------------- client
    def client(self) -> OllamaClient:
        if self._client is None:
            self._client = OllamaClient(
                self.config.ai_base_url,
                timeout=self.config.ai_timeout,
                max_retries=self.config.ai_max_retries,
            )
        return self._client

    def _require_db(self) -> Database:
        if self.db is None:
            raise AIConfigError("A database is required for this AI operation.")
        return self.db

    # --------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        """Detect Ollama and installed/loaded models without loading a model."""
        started = time.perf_counter()
        models: list[AIModel] = []
        loaded: list[dict[str, Any]] = []
        available = False
        error = ""
        try:
            models = self.client().list_models()
            loaded = self.client().loaded_models()
            available = True
        except AIError as exc:
            error = str(exc)
        except Exception as exc:  # pragma: no cover - defensive
            error = f"Unexpected Ollama error: {exc}"
        selected = self.config.ai_model or ""
        names = {model.name for model in models}
        recommended = self.recommended_model(models)
        if selected and selected not in names:
            matching = [model.name for model in models if model.name.lower() == selected.lower()]
            selected = matching[0] if matching else ""
        if not selected and recommended:
            selected = recommended.name
        return {
            "enabled": bool(self.config.ai_enabled),
            "available": available,
            "base_url": self.config.ai_base_url,
            "error": error,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "checked_at": isoformat(utcnow()),
            "model": selected,
            "recommended_model": recommended.name if recommended else "",
            "models": [model.to_dict() for model in models],
            "loaded_models": loaded,
            "context_limit": self.config.ai_context_limit,
            "max_output_tokens": self.config.ai_max_output_tokens,
            "keep_alive": self.config.ai_keep_alive,
            "num_gpu": self.config.ai_num_gpu,
            "num_thread": self.config.ai_num_thread,
            "timeout": self.config.ai_timeout,
            "max_evidence_chars": self.config.ai_max_evidence_chars,
            "batch_size": self.config.ai_batch_size,
        }

    @staticmethod
    def recommended_model(models: Sequence[AIModel]) -> AIModel | None:
        preferred = [model for model in models if model.recommendation and model.size <= 4_400_000_000]
        if preferred:
            return sorted(preferred, key=lambda model: (model.size or 10**15, model.name))[0]
        small = [model for model in models if model.size and model.size <= 4_400_000_000]
        if small:
            return sorted(small, key=lambda model: model.size)[0]
        return models[0] if models else None

    def select_model(self, requested: str | None = None) -> tuple[str, list[AIModel]]:
        models = self.client().list_models()
        if not models:
            raise AIConfigError(
                "Ollama is running but no models are installed. "
                "Run `ollama pull qwen2.5:3b` (about 2 GB, quantized)."
            )
        wanted = (requested or self.config.ai_model or "").strip()
        if wanted:
            exact = next((model for model in models if model.name == wanted), None)
            if exact is None:
                fuzzy = next((model for model in models if model.name.lower() == wanted.lower()), None)
            else:
                fuzzy = exact
            if fuzzy is None:
                if requested:
                    names = ", ".join(model.name for model in models[:8])
                    raise AIConfigError(f"Model '{wanted}' is not installed. Installed models: {names}")
                # A stale configured model should not block automatic selection;
                # an explicitly requested missing model still fails above.
                wanted = ""
            else:
                return fuzzy.name, models
        recommended = self.recommended_model(models)
        if recommended is None:  # pragma: no cover - covered by not models above
            raise AIConfigError("No usable Ollama model is installed.")
        return recommended.name, models

    def unload(self, model: str | None = None) -> dict[str, Any]:
        target = (model or self.config.ai_model or "").strip()
        if not target:
            target, _models = self.select_model()
        return self.client().unload(target)

    # ------------------------------------------------------------- evidence
    def evidence(self, scan_id: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        db = self._require_db()
        row = db.get_scan(scan_id)
        if row is None:
            raise AIConfigError(f"Scan #{scan_id} does not exist.")
        username = str(row["username"])
        rows = db.urls_for_scan(scan_id, username, include_imports=True)
        sources = db.sources_for_urls([int(item["id"]) for item in rows])
        evidence: list[dict[str, Any]] = []
        for item in rows:
            url = str(item.get("normalized_url") or item.get("url") or "").strip()
            if not url:
                continue
            source_urls: list[str] = []
            for source in sources.get(int(item["id"]), []):
                candidate = str(source.get("source_url") or "").strip()
                if candidate.startswith(("http://", "https://")) and candidate not in source_urls:
                    source_urls.append(candidate)
            if url.startswith(("http://", "https://")) and url not in source_urls:
                source_urls.insert(0, url)
            evidence.append(
                {
                    "id": int(item["id"]),
                    "url": url,
                    "source_url": url,
                    "source_urls": source_urls or [url],
                    "title": clean_text(item.get("title"), 300),
                    "snippet": clean_text(item.get("snippet"), 500),
                    "category": str(item.get("category") or "other"),
                    "verification": str(item.get("verification") or "unverified"),
                    "origin": str(item.get("origin") or ""),
                    "module": str(item.get("module") or ""),
                    "owner_username": str(item.get("owner_username") or ""),
                    "shortcode": str(item.get("shortcode") or ""),
                    "normalized_url": str(item.get("normalized_url") or url),
                    "query": clean_text(item.get("query"), 220),
                    "engine": clean_text(item.get("engine"), 60),
                }
            )
        return dict(row), evidence

    # ------------------------------------------------------------- analysis
    def analyze(
        self,
        scan_id: int,
        *,
        model: str | None = None,
        force: bool = False,
        tasks: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        if not self.config.ai_enabled:
            raise AIConfigError("Local AI processing is disabled. Enable it in AI settings.")
        db = self._require_db()
        selected_tasks = {str(task).strip().lower() for task in (tasks or ["classify", "summary", "notes"])}
        if not selected_tasks:
            raise AIConfigError("Choose at least one AI task.")
        unknown = selected_tasks - {"classify", "categorize", "verify", "false-positive", "duplicates", "summary", "notes"}
        if unknown:
            raise AIConfigError(f"Unknown AI task(s): {', '.join(sorted(unknown))}")
        scan_row, evidence = self.evidence(scan_id)
        if not evidence:
            raise AIConfigError("This scan has no saved results to analyse.")
        model_name, _models = self.select_model(model)
        if not force:
            latest = db.latest_ai_analysis(scan_id)
            if (
                latest
                and latest.get("model") == model_name
                and latest.get("status") in {"completed", "partial"}
                and latest.get("findings")
            ):
                latest["cached"] = True
                return latest

        started = time.perf_counter()
        deterministic_dupes, duplicate_groups = self._duplicate_map(evidence)
        findings: dict[int, dict[str, Any]] = {}
        errors: list[str] = []
        batches_done = 0
        batch_size = max(1, int(self.config.ai_batch_size))
        for batch in _chunks(evidence, batch_size):
            try:
                batch_findings = self._classify_batch(scan_row, batch, model_name, deterministic_dupes)
                for finding in batch_findings:
                    findings[int(finding["url_id"])] = finding
                batches_done += 1
            except AIError as exc:
                errors.append(str(exc))
            except Exception as exc:  # pragma: no cover - defensive isolation
                errors.append(f"AI classification error: {exc}")

        all_findings = list(findings.values())
        summary = ""
        notes: list[dict[str, Any]] = []
        if "summary" in selected_tasks or "notes" in selected_tasks:
            try:
                summary_data = self._summarise(scan_row, model_name, all_findings, evidence)
                if "summary" in selected_tasks:
                    summary = str(summary_data.get("summary") or "").strip()
                if "notes" in selected_tasks:
                    notes = list(summary_data.get("notes") or [])
            except AIError as exc:
                errors.append(str(exc))
            except Exception as exc:  # pragma: no cover - defensive isolation
                errors.append(f"AI summary error: {exc}")

        source_count = len(
            {str(item.get("source_url")) for item in all_findings if item.get("source_url")}
        )
        status = "completed"
        if errors:
            status = "partial" if all_findings or summary else "failed"
        payload = {
            "scan_id": scan_id,
            "username": str(scan_row["username"]),
            "model": model_name,
            "status": status,
            "summary": summary,
            "error": "; ".join(errors)[:2000],
            "sources": sorted(
                {str(item.get("source_url")) for item in all_findings if item.get("source_url")}
            ),
            "findings": all_findings,
            "notes": notes,
            "duplicate_groups": duplicate_groups,
            "tasks": sorted(selected_tasks),
            "batches_total": (len(evidence) + batch_size - 1) // batch_size,
            "batches_done": batches_done,
            "context_limit": self.config.ai_context_limit,
            "max_output_tokens": self.config.ai_max_output_tokens,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "disclaimer": (
                "AI output is an assistive lead, not proof. Every finding links to its original "
                "collected source URL. No private or unavailable data was used."
            ),
        }
        analysis_id = db.save_ai_analysis(
            scan_id,
            model=model_name,
            status=status,
            summary=summary,
            payload=payload,
            findings=all_findings,
            notes=notes,
            error=payload["error"],
            source_count=source_count,
        )
        result = db.ai_analysis(analysis_id) or {}
        result["cached"] = False
        if status == "failed":
            raise AIError(f"Local AI analysis failed: {payload['error'] or 'no model response'}")
        return result

    def _classify_batch(
        self,
        scan_row: dict[str, Any],
        batch: Sequence[dict[str, Any]],
        model: str,
        deterministic_dupes: dict[int, str],
    ) -> list[dict[str, Any]]:
        username = str(scan_row["username"])
        block, selected = evidence_block(batch, max_chars=self.config.ai_max_evidence_chars)
        if not selected:
            return []
        prompt = classification_prompt(
            username, batch, max_chars=self.config.ai_max_evidence_chars
        )
        completion = self._generate(model, prompt)
        data = parse_json_object(completion.text)
        raw_items = data.get("items")
        if not isinstance(raw_items, list):
            raise AIResponseError("The model response did not contain an items list.")
        known_urls = {item["url"] for item in batch}
        local = {index: item for index, item in enumerate(selected, start=1)}
        findings: list[dict[str, Any]] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            local_id = _as_int(raw.get("id"))
            if local_id is None or local_id not in local:
                continue
            evidence = local[local_id]
            category = str(raw.get("category") or "").strip().lower()
            if category not in CATEGORIES:
                category = str(evidence.get("category") or "other")
            allowed = self._allowed_verification(evidence, username)
            verdict = str(raw.get("verification") or "").strip().lower()
            if verdict not in VERIFICATIONS:
                verdict = allowed
            if VERIFICATION_RANK.get(verdict, 1) > VERIFICATION_RANK.get(allowed, 1):
                verdict = allowed
            false_positive = _as_bool(raw.get("false_positive"))
            if allowed in {"confirmed", "probable"}:
                # A model may not contradict local URL/import provenance.
                false_positive = False
            elif self._heuristic_false_positive(evidence, username):
                false_positive = True
            confidence = max(0.0, min(1.0, _float(raw.get("confidence"), 0.0)))
            if false_positive:
                confidence = min(confidence, 0.35)
            duplicate_of = deterministic_dupes.get(int(evidence["id"]))
            if not duplicate_of:
                candidate = self._validate_duplicate(
                    raw.get("duplicate_of"), evidence, local, known_urls
                )
                if candidate and self._looks_duplicate(evidence, candidate):
                    duplicate_of = str(candidate["source_url"])
            reason = clean_text(raw.get("reason") or "", 400)
            if not reason:
                reason = "No explanation supplied by the local model."
            findings.append(
                {
                    "url_id": int(evidence["id"]),
                    "url": str(evidence["url"]),
                    "source_url": str(evidence["source_url"]),
                    "source_urls": list(evidence.get("source_urls") or [evidence["source_url"]]),
                    "category": category,
                    "original_category": str(evidence.get("category") or ""),
                    "verification": verdict,
                    "false_positive": false_positive,
                    "duplicate_of": duplicate_of,
                    "confidence": round(confidence, 3),
                    "reason": reason,
                    "model": model,
                }
            )
        return findings

    def _summarise(
        self,
        scan_row: dict[str, Any],
        model: str,
        findings: Sequence[dict[str, Any]],
        evidence: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        summary = self.db.scan_summary(int(scan_row["id"])).to_dict() if self.db else {}
        if not findings:
            findings = [
                {
                    "category": item.get("category"),
                    "verification": item.get("verification"),
                    "false_positive": False,
                    "source_url": item.get("source_url"),
                    "reason": "Saved evidence record (not AI-classified).",
                    "url_id": item.get("id"),
                }
                for item in evidence[:40]
            ]
        # summary_prompt numbers only the first 60 findings. Notes may cite
        # only those visible ids; never attach a source to a hidden record.
        displayed = list(findings[:60])
        prompt = summary_prompt(
            str(scan_row["username"]),
            summary,
            displayed,
            max_chars=self.config.ai_max_evidence_chars,
        )
        completion = self._generate(model, prompt)
        data = parse_json_object(completion.text)
        text = clean_text(data.get("summary") or "", 4000)
        if not text:
            raise AIResponseError("The model did not produce a scan summary.")
        notes: list[dict[str, Any]] = []
        raw_notes = data.get("notes")
        if isinstance(raw_notes, list):
            for raw in raw_notes[:5]:
                if not isinstance(raw, dict):
                    continue
                body = clean_text(raw.get("body") or "", 1600)
                title = clean_text(raw.get("title") or "Research note", 160)
                if not body:
                    continue
                ids = raw.get("ids") if isinstance(raw.get("ids"), list) else []
                source_urls: list[str] = []
                for raw_id in ids:
                    index = _as_int(raw_id)
                    if index is None or index < 1 or index > len(displayed):
                        continue
                    source = str(displayed[index - 1].get("source_url") or "").strip()
                    if source and source not in source_urls:
                        source_urls.append(source)
                if not source_urls:
                    # Notes without a local source would be unverifiable.
                    continue
                notes.append(
                    {
                        "title": title,
                        "body": body,
                        "source_urls": source_urls,
                        "model": model,
                    }
                )
        return {"summary": text, "notes": notes}

    # --------------------------------------------------------- natural query
    def ask(self, scan_id: int, question: str, *, model: str | None = None) -> dict[str, Any]:
        if not self.config.ai_enabled:
            raise AIConfigError("Local AI processing is disabled. Enable it in AI settings.")
        text = clean_text(question, 500)
        if len(text) < 3:
            raise AIConfigError("Ask a question with at least three characters.")
        db = self._require_db()
        scan_row, evidence = self.evidence(scan_id)
        if not evidence:
            raise AIConfigError("This scan has no saved results to query.")
        model_name, _models = self.select_model(model)
        ranked = self._rank_evidence(text, evidence)
        block, selected = evidence_block(ranked, max_chars=self.config.ai_max_evidence_chars)
        if not selected:
            raise AIConfigError("No saved evidence fits the configured context limit.")
        prompt = query_prompt(str(scan_row["username"]), text, ranked, max_chars=self.config.ai_max_evidence_chars)
        completion = self._generate(model_name, prompt)
        data = parse_json_object(completion.text)
        answer = clean_text(data.get("answer") or "", 3000)
        if not answer:
            raise AIResponseError("The model returned an empty answer.")
        ids = data.get("ids") if isinstance(data.get("ids"), list) else []
        sources: list[str] = []
        for raw_id in ids:
            index = _as_int(raw_id)
            if index is None or index < 1 or index > len(selected):
                continue
            source = str(selected[index - 1].get("source_url") or "").strip()
            if source and source not in sources:
                sources.append(source)
        confidence = str(data.get("confidence") or "").strip().lower()
        if confidence not in {"high", "medium", "low"}:
            confidence = "low"
        error = ""
        if not sources:
            error = "The model did not cite a saved source; treat this answer as unsupported."
        query_id = db.save_ai_query(
            scan_id,
            question=text,
            answer=answer,
            model=model_name,
            source_urls=sources,
            confidence=confidence,
            error=error,
        )
        return {
            "id": query_id,
            "scan_id": scan_id,
            "question": text,
            "answer": answer,
            "model": model_name,
            "confidence": confidence,
            "source_urls": sources,
            "error": error,
            "created_at": isoformat(utcnow()),
        }

    @staticmethod
    def _rank_evidence(question: str, evidence: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        terms = [word for word in _WORD_RE.findall(question.lower()) if word not in _STOPWORDS]
        if not terms:
            return list(evidence)
        scored: list[tuple[int, dict[str, Any]]] = []
        for item in evidence:
            url = str(item.get("url") or "").lower()
            title = str(item.get("title") or "").lower()
            snippet = str(item.get("snippet") or "").lower()
            query = str(item.get("query") or "").lower()
            score = 0
            for term in terms:
                if term in url:
                    score += 5
                if term in title:
                    score += 3
                if term in snippet:
                    score += 2
                if term in query:
                    score += 1
            scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        positive = [item for score, item in scored if score > 0]
        return positive or [item for _score, item in scored]

    # ---------------------------------------------------------------- dorks
    def suggest_dorks(self, username: str, *, scan_id: int | None = None, model: str | None = None) -> dict[str, Any]:
        if not self.config.ai_enabled:
            raise AIConfigError("Local AI processing is disabled. Enable it in AI settings.")
        target = str(username or "").strip().lstrip("@")
        if not target:
            raise AIConfigError("A username is required for dork suggestions.")
        db = self._require_db()
        existing: list[str] = []
        if scan_id is not None:
            existing = [str(item["query"]) for item in db.queries_for_scan(scan_id)]
        existing.extend(item["query"] for item in db.latest_ai_dork_suggestions(target))
        model_name, _models = self.select_model(model)
        completion = self._generate(model_name, dork_prompt(target, existing))
        data = parse_json_object(completion.text)
        raw_items = data.get("dorks")
        if not isinstance(raw_items, list):
            raise AIResponseError("The model response did not contain a dorks list.")
        accepted: list[dict[str, Any]] = []
        for raw in raw_items[:12]:
            if not isinstance(raw, dict):
                continue
            query = clean_text(raw.get("query") or "", 400)
            lowered = query.lower()
            if target.lower() not in lowered:
                continue
            if any(term in lowered for term in _BANNED_DORK_TERMS):
                continue
            if query in existing or any(item["query"] == query for item in accepted):
                continue
            accepted.append(
                {
                    "query": query,
                    "rationale": clean_text(raw.get("rationale") or "", 300),
                    "model": model_name,
                }
            )
            if len(accepted) >= 8:
                break
        saved = db.save_ai_dork_suggestions(target, items=accepted, model=model_name)
        return {
            "username": target,
            "model": model_name,
            "dorks": accepted,
            "saved": saved,
        }

    # ------------------------------------------------------------- internals
    def _generate(self, model: str, prompt: str):
        return self.client().generate_json(
            model=model,
            prompt=prompt,
            system=SYSTEM_PROMPT,
            keep_alive=self.config.ai_keep_alive,
            context_limit=self.config.ai_context_limit,
            max_output_tokens=self.config.ai_max_output_tokens,
            temperature=self.config.ai_temperature,
            num_gpu=self.config.ai_num_gpu,
            num_thread=self.config.ai_num_thread,
        )

    @staticmethod
    def _allowed_verification(evidence: dict[str, Any], username: str) -> str:
        origin = str(evidence.get("origin") or "")
        if origin.startswith("import:"):
            return "confirmed"
        handle = username.lower()
        parsed = urlparse(str(evidence.get("url") or ""))
        path = parsed.path.lower().strip("/")
        host = parsed.netloc.lower()
        if "instagram.com" in host:
            if path.split("/")[0] == handle or f"/{handle}/" in f"/{path}/":
                return "confirmed"
        haystack = f"{evidence.get('title') or ''} {evidence.get('snippet') or ''}".lower()
        if handle in haystack:
            return "probable"
        return "unverified"

    @staticmethod
    def _heuristic_false_positive(evidence: dict[str, Any], username: str) -> bool:
        """Flag only records that local metadata can show are unrelated.

        A missing handle in a caption is *not* proof of a false positive: an
        Instagram post URL normally contains only a shortcode. Force a flag only
        for a conflicting owner or a plainly unrelated external page.
        """
        if str(evidence.get("origin") or "").startswith("import:"):
            return False
        handle = username.lower().lstrip("@")
        owner = str(evidence.get("owner_username") or "").strip().lower().lstrip("@")
        if owner and owner != handle:
            return True
        url = str(evidence.get("url") or "")
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        path = parsed.path.strip("/").lower()
        first = path.split("/")[0] if path else ""
        haystack = " ".join(
            str(evidence.get(key) or "")
            for key in ("url", "title", "snippet", "owner_username")
        ).lower()
        if "instagram.com" in host:
            if first in {"p", "reel", "reels", "tv"}:
                # Public content page: relevance comes from title/snippet and the
                # model, not from a username in the URL.
                return False
            if first and first not in {"explore", "accounts", "about"} and first != handle:
                return True
            return handle not in haystack
        if str(evidence.get("category") or "") == "external":
            return handle not in haystack
        return False

    @staticmethod
    def _validate_duplicate(
        value: Any,
        evidence: dict[str, Any],
        local: dict[int, dict[str, Any]],
        known_urls: set[str],
    ) -> dict[str, Any] | None:
        if value is None or value == "":
            return None
        index = _as_int(value)
        if index is not None:
            target = local.get(index)
            if target is None or int(target["id"]) == int(evidence["id"]):
                return None
            return target
        candidate = str(value).strip()
        if candidate in known_urls and candidate != evidence.get("url"):
            return {
                "id": None,
                "url": candidate,
                "source_url": candidate,
                "title": "",
                "snippet": "",
                "shortcode": "",
            }
        return None

    @staticmethod
    def _looks_duplicate(left: dict[str, Any], right: dict[str, Any]) -> bool:
        """Only accept model duplicate claims with a local deterministic signal."""
        if _url_key(left.get("url")) == _url_key(right.get("url")):
            return True
        if left.get("shortcode") and left.get("shortcode") == right.get("shortcode"):
            return True
        left_title = _normalise(left.get("title"))
        right_title = _normalise(right.get("title"))
        if len(left_title) >= 20 and left_title == right_title:
            return True
        words = lambda item: {  # noqa: E731
            word for word in _WORD_RE.findall(_normalise(f"{item.get('title')} {item.get('snippet')}")) if len(word) >= 4
        }
        return len(words(left) & words(right)) >= 2

    @staticmethod
    def _duplicate_map(
        evidence: Sequence[dict[str, Any]],
    ) -> tuple[dict[int, str], list[dict[str, Any]]]:
        """Deterministic duplicates: canonical URL, shortcode and exact title."""
        by_norm: dict[str, dict[str, Any]] = {}
        by_short: dict[str, dict[str, Any]] = {}
        by_title: dict[str, dict[str, Any]] = {}
        duplicates: dict[int, str] = {}
        groups: list[dict[str, Any]] = []
        for item in evidence:
            url = str(item.get("url") or "")
            normal = _url_key(item.get("normalized_url") or url)
            shortcode = str(item.get("shortcode") or "").strip().lower()
            title = _normalise(item.get("title"))
            canonical: dict[str, Any] | None = None
            reason = ""
            if normal and normal in by_norm:
                canonical = by_norm[normal]
                reason = "same normalized URL"
            elif shortcode and shortcode in by_short:
                canonical = by_short[shortcode]
                reason = "same Instagram shortcode"
            elif len(title) >= 24 and title in by_title:
                canonical = by_title[title]
                reason = "same title content"
            if canonical is not None:
                duplicates[int(item["id"])] = str(canonical.get("source_url") or canonical.get("url"))
                groups.append(
                    {
                        "reason": reason,
                        "url": str(canonical.get("url") or ""),
                        "duplicate": url,
                    }
                )
                continue
            if normal:
                by_norm.setdefault(normal, item)
            if shortcode:
                by_short.setdefault(shortcode, item)
            if len(title) >= 24:
                by_title.setdefault(title, item)
        return duplicates, groups


__all__ = ["AIAnalyzer", "AIError", "AIUnavailable"]
