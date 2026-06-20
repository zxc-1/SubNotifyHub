from __future__ import annotations

from settings.env_sources import has_override, invalidate_dotenv_cache


def test_has_override_reloads_dotenv_when_env_path_changes(tmp_path, monkeypatch):
    first_env = tmp_path / "first.env"
    second_env = tmp_path / "second.env"
    first_env.write_text("", encoding="utf-8")
    second_env.write_text("TIMEOUT_HTTP_DEFAULT=33\n", encoding="utf-8")

    monkeypatch.delenv("TIMEOUT_HTTP_DEFAULT", raising=False)
    monkeypatch.setenv("ENV_PATH", str(first_env))
    invalidate_dotenv_cache()

    try:
        assert has_override("TIMEOUT_HTTP_DEFAULT") is False

        monkeypatch.setenv("ENV_PATH", str(second_env))

        assert has_override("TIMEOUT_HTTP_DEFAULT") is True
    finally:
        invalidate_dotenv_cache()
