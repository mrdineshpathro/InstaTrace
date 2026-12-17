"""Pydantic request models for the dashboard API."""

from __future__ import annotations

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


class SettingsUpdate(BaseModel):
    general: GeneralUpdate | None = None
    search: SearchUpdate | None = None
    api_keys: dict[str, str] | None = None
    clear_api_keys: list[str] = Field(default_factory=list)
    web: WebUpdate | None = None


class ImportRequest(BaseModel):
    username: str
    kind: str = "both"


__all__ = ["ControlRequest", "ImportRequest", "ScanRequest", "SettingsUpdate"]
