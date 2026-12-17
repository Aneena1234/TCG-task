"""Automatic .env loading is opt-out via real env vars and never logged."""

from __future__ import annotations

from pathlib import Path

from common import config
from common.config import Settings


def test_dotenv_loads_values_but_never_overrides_real_environment(
    tmp_path: Path, monkeypatch
) -> None:
    env_file = tmp_path / "fake.env"
    env_file.write_text(
        "GEMINI_API_KEY=from-dotenv\nLOG_LEVEL=DEBUG\n# comment\nQUOTED='hello'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DOTENV_PATH", str(env_file))
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setattr(config, "_DOTENV_LOADED", set())

    settings = Settings.from_env()

    assert settings.gemini_api_key == "from-dotenv"
    assert settings.log_level == "WARNING"
    assert "hello" not in str(settings)  # no secret/value dumping in config either


def test_missing_dotenv_is_a_noop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOTENV_PATH", str(tmp_path / "does-not-exist"))
    monkeypatch.setattr(config, "_DOTENV_LOADED", set())

    settings = Settings.from_env()

    assert settings.languages == ("en",)
