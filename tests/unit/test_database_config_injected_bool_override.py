from __future__ import annotations

import core.runtime_env as runtime_env
from settings.all import Settings
from settings.database import DBConfig, get_db_config
from settings.runtime import bind_settings, reset_settings, set_settings


def test_injected_settings_take_precedence_over_process_env_raw_int_value(monkeypatch):
    monkeypatch.setenv("DB_BUSY_TIMEOUT", "12345")

    token = bind_settings(Settings(DB_BUSY_TIMEOUT=6789))
    try:
        assert get_db_config(DBConfig.BUSY_TIMEOUT) == 6789
    finally:
        reset_settings(token)


def test_global_settings_take_precedence_over_process_env_raw_int_value(monkeypatch):
    monkeypatch.setenv("DB_BUSY_TIMEOUT", "12345")

    try:
        set_settings(Settings(_env_file=None, DB_BUSY_TIMEOUT=6789))  # type: ignore[call-arg]

        assert get_db_config(DBConfig.BUSY_TIMEOUT) == 6789
    finally:
        set_settings(None)


def test_injected_settings_take_precedence_over_dotenv_raw_bool_value(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("DB_WAL_MODE=false\n", encoding="utf-8")
    monkeypatch.setattr(runtime_env, "get_env_path", lambda: env_path)

    token = bind_settings(Settings(DB_WAL_MODE=True))
    try:
        assert get_db_config(DBConfig.WAL_MODE) is True
    finally:
        reset_settings(token)
