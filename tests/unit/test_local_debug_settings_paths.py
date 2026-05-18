from __future__ import annotations

from pathlib import Path

import pytest

from core import data_paths as data_paths_mod
from core.data_paths import clear_data_path_cache
from settings.runtime import get_settings, reload_settings, set_settings


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_data_path_cache()
    set_settings(None)
    yield
    set_settings(None)
    clear_data_path_cache()


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


@pytest.fixture
def fallback_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "settings-debug"
    root.mkdir()
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    return root


@pytest.fixture
def fake_local_repo_runtime(monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> None:
    monkeypatch.setattr(data_paths_mod, "project_repo_root", lambda: repo_root)
    monkeypatch.setattr(data_paths_mod, "running_from_project_repo", lambda: True)
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p, is_dir=False: True)


def test_settings_tg_poll_offset_path_uses_debug_root_locally(
    fake_local_repo_runtime: None,
    fallback_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ADMIN_PASSWORD_FILE", raising=False)
    monkeypatch.delenv("TG_BOT_POLL_OFFSET_PATH", raising=False)
    monkeypatch.delenv("TG_BOT_DB_PATH", raising=False)
    set_settings(None)
    reload_settings()

    settings = get_settings()

    assert settings.TG_BOT_POLL_OFFSET_PATH == str(fallback_root / "tg_bot_offset.json")
    assert settings.TG_BOT_DB_PATH == str(fallback_root / "tg_bot.db")
    assert settings.ADMIN_PASSWORD_FILE == str(fallback_root / "emby_notifier_admin.json")
