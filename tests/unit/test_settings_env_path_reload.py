from __future__ import annotations

from settings.all import Settings
from settings.runtime import get_settings, reload_settings, set_settings


def test_direct_settings_reads_dotenv_from_current_env_path(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("LOG_LEVEL=DEBUG\n", encoding="utf-8")

    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.setenv("ENV_PATH", str(env_path))

    assert Settings().LOG_LEVEL == "DEBUG"


def test_reload_settings_reads_dotenv_from_current_env_path(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("LOG_LEVEL=DEBUG\n", encoding="utf-8")

    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.setenv("ENV_PATH", str(env_path))

    set_settings(None)
    try:
        reload_settings()
        assert get_settings().LOG_LEVEL == "DEBUG"
    finally:
        set_settings(None)
