"""Minimal, dependency-free Ollama client used by the local AI engine.

The client only talks to the configured Ollama HTTP API. It never downloads a
model, never starts a server and never keeps a model resident on its own: model
loading happens inside Ollama when a generation request is made, bounded by the
configured ``keep_alive`` value.
"""

from __future__ import annotations

import ipaddress
import json
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

#: Recommended lightweight models for an 8 GB RAM / 4 GB VRAM machine.
LIGHTWEIGHT_MODELS: tuple[tuple[str, str], ...] = (
    ("qwen2.5:3b", "Qwen 2.5 3B — best small-model JSON reliability"),
    ("llama3.2:3b", "Llama 3.2 3B — fast, strong instruction following"),
    ("phi3.5", "Phi-3.5 mini — compact reasoning"),
    ("gemma2:2b", "Gemma 2 2B — very low memory"),
    ("mistral:7b-instruct-q4", "Mistral 7B Q4 — higher quality, close to the 4 GB budget"),
)

#: Conservative size ceiling for a 4 GB GPU with a 4096-token context.
GPU_FRIENDLY_BYTES = 4_400_000_000


class AIError(RuntimeError):
    """Base class for AI engine failures."""

    status_code = 502
    kind = "ai_error"


class AIUnavailable(AIError):
    """Ollama is not installed, not running or not reachable."""

    status_code = 503
    kind = "unavailable"


class AITimeout(AIError):
    """The local model did not answer before the configured timeout."""

    status_code = 504
    kind = "timeout"


class AIResponseError(AIError):
    """Ollama answered with malformed or unusable output."""

    status_code = 502
    kind = "bad_response"


class AIConfigError(AIError):
    """The requested model or AI setting is invalid."""

    status_code = 422
    kind = "config"


def _local_host(host: str) -> bool:
    """Return True for loopback, private and explicitly local hostnames."""
    name = (host or "").strip("[]").lower()
    if name in {"localhost", "host.docker.internal"} or name.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return bool(address.is_loopback or address.is_private or address.is_link_local)


def validate_base_url(value: str) -> str:
    """Validate and normalise a local Ollama base URL without a request.

    The AI engine is intentionally local/private-network only. Rejecting public
    hosts prevents a misconfiguration (or a stolen dashboard token) from
    silently turning local analysis into a cloud data transfer.
    """
    text = (value or "").strip().rstrip("/")
    if not text:
        raise AIConfigError("Ollama base URL is empty.")
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AIConfigError("Ollama base URL must be an http:// or https:// URL.")
    if parsed.username or parsed.password:
        raise AIConfigError("Do not put credentials in the Ollama base URL.")
    if not _local_host(parsed.hostname):
        raise AIConfigError(
            "Ollama must be a local or private-network address "
            "(for example http://127.0.0.1:11434). Public endpoints are not allowed."
        )
    return text


def _human_size(size: int | float) -> str:
    value = float(size or 0)
    if value <= 0:
        return ""
    units = ("B", "KB", "MB", "GB", "TB")
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    return f"{value:.1f} {units[index]}"


def _recommendation_label(name: str) -> str:
    lowered = name.lower()
    for prefix, label in LIGHTWEIGHT_MODELS:
        if lowered.startswith(prefix):
            return label
    return ""


@dataclass(slots=True)
class AIModel:
    """One model installed in the local Ollama store."""

    name: str
    size: int = 0
    digest: str = ""
    family: str = ""
    parameter_size: str = ""
    quantization: str = ""
    modified_at: str = ""
    loaded: bool = False
    size_hint: str = ""
    recommendation: str = ""
    gpu_friendly: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "size": self.size,
            "size_hint": self.size_hint or _human_size(self.size),
            "digest": self.digest,
            "family": self.family,
            "parameter_size": self.parameter_size,
            "quantization": self.quantization,
            "modified_at": self.modified_at,
            "loaded": self.loaded,
            "recommendation": self.recommendation,
            "gpu_friendly": self.gpu_friendly,
            "recommended": bool(self.recommendation),
        }


@dataclass(slots=True)
class AICompletion:
    """Raw completion plus the metadata needed for diagnostics."""

    text: str
    model: str
    duration_ms: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "duration_ms": self.duration_ms,
            "prompt_tokens": self.prompt_tokens,
            "output_tokens": self.output_tokens,
        }


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from a model response, tolerating code fences."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise AIResponseError("The local model returned an empty response.")
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        data = json.loads(cleaned)
    except (TypeError, ValueError):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise AIResponseError("The local model did not return a JSON object.") from None
        try:
            data = json.loads(cleaned[start : end + 1])
        except (TypeError, ValueError) as exc:
            raise AIResponseError("The local model returned invalid JSON.") from exc
    if not isinstance(data, dict):
        raise AIResponseError("The local model returned JSON that is not an object.")
    return data


class OllamaClient:
    """Small synchronous Ollama API client.

    A fresh short-lived :class:`httpx.Client` is used for each request so this
    object never holds sockets or background resources after a call.
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 120.0,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_base_url(base_url)
        self.timeout = max(1.0, float(timeout))
        self.max_retries = max(0, min(3, int(max_retries)))
        self._transport = transport

    # ---------------------------------------------------------------- helpers
    def _client(self, timeout: float | None = None) -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(
                timeout if timeout is not None else self.timeout,
                connect=min(5.0, timeout if timeout is not None else self.timeout),
            ),
            # A developer proxy must not intercept localhost Ollama traffic.
            trust_env=False,
            transport=self._transport,
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        timeout: float | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        attempts = self.max_retries + 1 if retry else 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                with self._client(timeout) as client:
                    response = client.request(method, f"{self.base_url}{path}", json=payload)
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                raise AITimeout(
                    f"Ollama did not respond within {self.timeout:.0f}s. "
                    "Reduce the context limit or increase the AI timeout."
                ) from exc
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    time.sleep(0.15 * (attempt + 1))
                    continue
                raise AIUnavailable(
                    f"Cannot reach Ollama at {self.base_url}. Start it with `ollama serve` "
                    "and check the base URL in AI settings."
                ) from exc

            if response.status_code in {429, 500, 502, 503, 504} and attempt + 1 < attempts:
                time.sleep(0.25 * (attempt + 1))
                continue
            try:
                data = response.json()
            except ValueError as exc:
                raise AIResponseError(
                    f"Ollama returned a non-JSON response (HTTP {response.status_code})."
                ) from exc
            if response.status_code >= 400:
                message = ""
                if isinstance(data, dict):
                    message = str(data.get("error") or data.get("message") or "")
                if response.status_code == 404:
                    raise AIUnavailable(
                        message or "Ollama API endpoint not found. Check the base URL."
                    )
                raise AIError(
                    message or f"Ollama request failed with HTTP {response.status_code}."
                )
            if not isinstance(data, dict):
                raise AIResponseError("Ollama returned an unexpected JSON value.")
            return data
        raise AIUnavailable(f"Cannot reach Ollama at {self.base_url}.") from last_error

    # -------------------------------------------------------------- discovery
    def list_models(self, *, timeout: float = 5.0) -> list[AIModel]:
        """Return installed models. This endpoint does not load a model."""
        data = self._request("GET", "/api/tags", timeout=timeout, retry=False)
        loaded: set[str] = set()
        try:
            running = self._request("GET", "/api/ps", timeout=3.0, retry=False)
            for item in running.get("models") or []:
                if isinstance(item, dict) and item.get("name"):
                    loaded.add(str(item["name"]))
        except AIError:
            loaded = set()
        models: list[AIModel] = []
        for item in data.get("models") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("model") or item.get("name") or "").strip()
            if not name:
                continue
            details = item.get("details") if isinstance(item.get("details"), dict) else {}
            try:
                size = int(item.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            model = AIModel(
                name=name,
                size=size,
                digest=str(item.get("digest") or ""),
                family=str(details.get("family") or ""),
                parameter_size=str(details.get("parameter_size") or ""),
                quantization=str(details.get("quantization_level") or ""),
                modified_at=str(item.get("modified_at") or ""),
                loaded=name in loaded,
                size_hint=_human_size(size),
                recommendation=_recommendation_label(name),
                gpu_friendly=size == 0 or size <= GPU_FRIENDLY_BYTES,
            )
            models.append(model)
        models.sort(key=lambda model: (not bool(model.recommendation), model.size or 10**15, model.name))
        return models

    def loaded_models(self) -> list[dict[str, Any]]:
        """Return models currently resident in Ollama memory (no loading)."""
        try:
            data = self._request("GET", "/api/ps", timeout=3.0, retry=False)
        except AIError:
            return []
        items: list[dict[str, Any]] = []
        for item in data.get("models") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("model") or "").strip()
            if not name:
                continue
            items.append(
                {
                    "name": name,
                    "size": int(item.get("size") or 0),
                    "size_vram": int(item.get("size_vram") or 0),
                    "size_hint": _human_size(int(item.get("size") or 0)),
                    "vram_hint": _human_size(int(item.get("size_vram") or 0)),
                    "expires_at": str(item.get("expires_at") or ""),
                }
            )
        return items

    def unload(self, model: str) -> dict[str, Any]:
        """Ask Ollama to unload ``model`` immediately."""
        data = self._request(
            "POST",
            "/api/generate",
            payload={"model": model, "keep_alive": 0, "stream": False},
            timeout=10.0,
            retry=False,
        )
        return {"model": model, "unloaded": True, "response": data}

    # ------------------------------------------------------------- generation
    def generate_json(
        self,
        *,
        model: str,
        prompt: str,
        system: str,
        keep_alive: str = "2m",
        context_limit: int = 4096,
        max_output_tokens: int = 700,
        temperature: float = 0.0,
        num_gpu: int = -1,
        num_thread: int = 0,
    ) -> AICompletion:
        """Run one JSON-mode generation with memory-bounded options."""
        options: dict[str, Any] = {
            "temperature": max(0.0, min(2.0, float(temperature))),
            "top_p": 0.9,
            "num_ctx": max(512, min(131072, int(context_limit))),
            "num_predict": max(64, min(8192, int(max_output_tokens))),
        }
        if int(num_gpu) >= 0:
            options["num_gpu"] = max(0, min(999, int(num_gpu)))
        if int(num_thread) > 0:
            options["num_thread"] = max(1, min(128, int(num_thread)))
        payload = {
            "model": model,
            "prompt": prompt,
            "system": system,
            "stream": False,
            "format": "json",
            "keep_alive": keep_alive or "2m",
            "options": options,
        }
        started = time.perf_counter()
        data = self._request("POST", "/api/generate", payload=payload)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        text = str(data.get("response") or "").strip()
        if not text:
            raise AIResponseError("The local model returned an empty response.")
        return AICompletion(
            text=text,
            model=str(data.get("model") or model),
            duration_ms=int(data.get("total_duration", 0) // 1_000_000) or elapsed_ms,
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0),
            raw=data,
        )


__all__ = [
    "AIConfigError",
    "AICompletion",
    "AIError",
    "AIModel",
    "AIResponseError",
    "AITimeout",
    "AIUnavailable",
    "GPU_FRIENDLY_BYTES",
    "LIGHTWEIGHT_MODELS",
    "OllamaClient",
    "parse_json_object",
    "validate_base_url",
]
