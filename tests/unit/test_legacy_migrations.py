from __future__ import annotations

from pathlib import Path

import pytest

from core.legacy_migrations import migrate_env_local_to_env
from core.storage.fs import load_env_file


def test_migrate_env_local_path_trims_env_value(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    legacy_path = tmp_path / ".env.local"
    legacy_path.write_text("LEGACY_KEY=legacy-value\n", encoding="utf-8")
    monkeypatch.setenv("ENV_PATH", str(env_path))
    monkeypatch.setenv("ENV_LOCAL_PATH", f"  {legacy_path}  ")

    migrate_env_local_to_env()

    assert load_env_file(env_path)["LEGACY_KEY"] == "legacy-value"
