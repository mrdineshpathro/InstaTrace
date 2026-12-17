"""Shared offline fixtures for the InstaTrace v8 test suite."""

from __future__ import annotations

from pathlib import Path

import pytest

from instatrace.config import AppConfig
from instatrace.links import LinkStore

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture_path(name: str) -> Path:
    return FIXTURES / name


def load_fixture(name: str) -> str:
    return fixture_path(name).read_text(encoding="utf-8")


@pytest.fixture()
def config(tmp_path: Path) -> AppConfig:
    return AppConfig.load(
        root=tmp_path,
        output_dir=tmp_path / "results",
        depth="quick",
        providers=("duckduckgo",),
        timeout=5,
    )


@pytest.fixture()
def store(config: AppConfig) -> LinkStore:
    return LinkStore(config.output_dir, "alice")
