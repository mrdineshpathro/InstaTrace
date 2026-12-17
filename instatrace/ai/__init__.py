"""Optional local AI engine for InstaTrace (Ollama; no cloud calls)."""

from __future__ import annotations

from .analyzer import AIAnalyzer
from .client import (
    AIConfigError,
    AIError,
    AIModel,
    AIResponseError,
    AITimeout,
    AIUnavailable,
    OllamaClient,
)
from .reporting import findings_json, render_ai_markdown

__all__ = [
    "AIAnalyzer",
    "AIConfigError",
    "AIError",
    "AIModel",
    "AIResponseError",
    "AITimeout",
    "AIUnavailable",
    "OllamaClient",
    "findings_json",
    "render_ai_markdown",
]
