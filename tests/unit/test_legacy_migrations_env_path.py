from __future__ import annotations


def test_blank_env_local_path_uses_default_legacy_path(tmp_path, monkeypatch) -> None:
    from core.legacy_migrations import migrate_env_local_to_env
    from core.storage.fs import load_env_file

    env_path = tmp_path / ".env"
    legacy_path = tmp_path / ".env.local"
    legacy_path.write_text("A=1\n", encoding="utf-8")

    monkeypatch.setenv("ENV_LOCAL_PATH", "  ")
    monkeypatch.setattr("core.legacy_migrations.get_env_path", lambda: env_path)

    migrate_env_local_to_env()

    assert load_env_file(env_path)["A"] == "1"
