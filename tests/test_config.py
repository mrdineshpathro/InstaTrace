from __future__ import annotations

import json
from pathlib import Path

import pytest

from instatrace.config import PROVIDER_NAMES, AppConfig, init_config


def test_defaults_are_safe(tmp_path: Path) -> None:
    config = AppConfig.load(root=tmp_path)
    assert config.depth == "standard"
    assert config.providers == PROVIDER_NAMES
    assert config.timeout == 15
    assert config.rate_limit == 1.0
    assert config.concurrency == 3
    assert config.results_dir("alice") == (tmp_path / "results" / "alice").resolve()


def test_json_config_and_cli_overrides(tmp_path: Path) -> None:
    path = tmp_path / "config" / "config.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps(
            {
                "output_dir": "out",
                "depth": "deep",
                "providers": ["mojeek", "invalid"],
                "timeout": 999,
                "rate_limit": 0.01,
                "concurrency": 99,
                "verify_tls": False,
                "max_hits": 5,
            }
        ),
        encoding="utf-8",
    )
    config = AppConfig.load(root=tmp_path)
    assert config.output_dir == (tmp_path / "out").resolve()
    assert config.depth == "deep"
    assert config.providers == ("mojeek",)
    assert config.timeout == 60
    assert config.rate_limit == 0.2
    assert config.concurrency == 8
    assert config.verify_tls is False
    assert config.max_hits == 5

    overridden = AppConfig.load(root=tmp_path, depth="quick", providers="bing", timeout=10)
    assert overridden.depth == "quick"
    assert overridden.providers == ("bing",)
    assert overridden.timeout == 10


def test_environment_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INSTATRACE_OUTPUT_DIR", "env-results")
    monkeypatch.setenv("INSTATRACE_DEPTH", "quick")
    monkeypatch.setenv("INSTATRACE_PROVIDERS", "duckduckgo,mojeek")
    monkeypatch.setenv("INSTATRACE_VERIFY_TLS", "false")
    config = AppConfig.load(root=tmp_path)
    assert config.output_dir == (tmp_path / "env-results").resolve()
    assert config.depth == "quick"
    assert config.providers == ("duckduckgo", "mojeek")
    assert config.verify_tls is False


def test_invalid_json_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "config" / "config.json"
    path.parent.mkdir()
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="Could not read configuration"):
        AppConfig.load(root=tmp_path)


def test_init_config_does_not_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "config" / "config.json"
    init_config(target)
    target.write_text('{"output_dir": "custom"}\n', encoding="utf-8")
    init_config(target)
    assert "custom" in target.read_text(encoding="utf-8")


def test_settings_never_contain_secrets(tmp_path: Path) -> None:
    config = AppConfig.load(root=tmp_path)
    rendered = json.dumps(config.as_dict()).lower()
    for word in ("api_key", "token", "password", "secret"):
        assert word not in rendered
