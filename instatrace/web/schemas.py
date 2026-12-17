"""Pydantic request models for the dashboard API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ScanRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=120)
    modules: list[str] = Field(default_factory=lambda: ["all"])
    engines: list[str] | None = None
    depth: str | None = "standard"
    formats: list[str] = Field(default_factory=lambda: ["html", "csv", "json"])
    validate_network: bool = False
    resume: bool = False


class ControlRequest(BaseModel):
    job_id: str | None = None


class GeneralUpdate(BaseModel):
    rate_limit: float | None = Field(default=None, ge=0.05, le=20)
    concurrency: int | None = Field(default=None, ge=1, le=16)
    request_timeout: float | None = Field(default=None, ge=1, le=180)
    max_retries: int | None = Field(default=None, ge=0, le=10)
    verify_tls: bool | None = None
    open_reports: bool | None = None
    proxy: str | None = None


class SearchUpdate(BaseModel):
    providers: list[str] | None = None
    default_depth: str | None = None


class WebUpdate(BaseModel):
    token: str | None = None


class AIUpdate(BaseModel):
    enabled: bool | None = None
    base_url: str | None = Field(default=None, max_length=300)
    model: str | None = Field(default=None, max_length=160)
    timeout: float | None = Field(default=None, ge=5, le=600)
    keep_alive: str | None = Field(default=None, max_length=40)
    context_limit: int | None = Field(default=None, ge=512, le=131072)
    max_output_tokens: int | None = Field(default=None, ge=64, le=8192)
    num_gpu: int | None = Field(default=None, ge=-1, le=999)
    num_thread: int | None = Field(default=None, ge=0, le=128)
    batch_size: int | None = Field(default=None, ge=1, le=40)
    max_evidence_chars: int | None = Field(default=None, ge=1000, le=60000)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_retries: int | None = Field(default=None, ge=0, le=3)


class AIAnalyzeRequest(BaseModel):
    scan_id: int | None = Field(default=None, ge=1)
    model: str | None = Field(default=None, max_length=160)
    force: bool = False
    tasks: list[str] = Field(default_factory=lambda: ["classify", "summary", "notes"])


class AIAskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=1000)
    model: str | None = Field(default=None, max_length=160)


class AIModelRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=160)


class AIDorkRequest(BaseModel):
    username: str | None = Field(default=None, max_length=120)
    scan_id: int | None = Field(default=None, ge=1)
    model: str | None = Field(default=None, max_length=160)


class UpdateSettingsUpdate(BaseModel):
    auto_check: bool | None = None
    check_on_startup: bool | None = None
    check_interval_hours: int | None = Field(default=None, ge=1, le=720)
    notify: bool | None = None
    auto_download: bool | None = None
    auto_install: bool | None = None
    channel: str | None = Field(default=None, pattern="^(stable|beta)$")
    ask_before_install: bool | None = None
    auto_backup: bool | None = None
    auto_rollback: bool | None = None
    repository: str | None = Field(default=None, max_length=200)
    retain_backups: int | None = Field(default=None, ge=1, le=20)

    def changes(self) -> dict[str, Any]:
        return {key: value for key, value in self.model_dump().items() if value is not None}


class UpdateActionRequest(BaseModel):
    confirm: bool = False
    force: bool = False
    channel: str | None = Field(default=None, pattern="^(stable|beta)$")
    backup_id: str | None = Field(default=None, max_length=200)
    restore_data: bool = False


class SettingsUpdate(BaseModel):
    general: GeneralUpdate | None = None
    search: SearchUpdate | None = None
    api_keys: dict[str, str] | None = None
    clear_api_keys: list[str] = Field(default_factory=list)
    web: WebUpdate | None = None
    ai: AIUpdate | None = None


class ImportRequest(BaseModel):
    username: str
    kind: str = "both"


__all__ = [
    "AIAnalyzeRequest",
    "AIAskRequest",
    "AIDorkRequest",
    "AIModelRequest",
    "AIUpdate",
    "ControlRequest",
    "ImportRequest",
    "ScanRequest",
    "SettingsUpdate",
    "UpdateActionRequest",
    "UpdateSettingsUpdate",
]
