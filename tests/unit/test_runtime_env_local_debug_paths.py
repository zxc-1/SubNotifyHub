from __future__ import annotations

from pathlib import Path

import pytest

from core import runtime_env as runtime_env_mod
from core.data_paths import clear_data_path_cache
from core.runtime_env import (
    get_admin_init_password_path,
    get_admin_session_secret_path,
    get_env_path,
    get_poster_cache_dir,
    get_recent_store_path,
    get_ui_prefs_path,
)


@pytest.fixture(autouse=True)
def _reset_data_path_cache() -> None:
    clear_data_path_cache()
    yield
    clear_data_path_cache()


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


@pytest.fixture
def fallback_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "runtime-debug"
    root.mkdir()
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    return root


@pytest.fixture
def fake_local_repo_runtime(monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> None:
    monkeypatch.setattr(runtime_env_mod, "_project_repo_root", lambda: repo_root)
    monkeypatch.setattr(runtime_env_mod, "_running_from_project_repo", lambda: True)


def test_runtime_env_default_paths_use_debug_root_locally(
    fake_local_repo_runtime: None,
    fallback_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ENV_PATH", raising=False)
    monkeypatch.delenv("UI_PREFS_PATH", raising=False)
    monkeypatch.delenv("ADMIN_SESSION_SECRET_PATH", raising=False)
    monkeypatch.delenv("ADMIN_INIT_PASSWORD_PATH", raising=False)
    monkeypatch.delenv("POSTER_CACHE_DIR", raising=False)
    monkeypatch.delenv("RECENT_STORE_PATH", raising=False)

    assert get_env_path() == fallback_root / ".env"
    assert get_ui_prefs_path() == fallback_root / "ui_prefs.json"
    assert get_admin_session_secret_path() == fallback_root / ".admin_session_secret"
    assert get_admin_init_password_path() == fallback_root / ".admin_init_password"
    assert get_poster_cache_dir() == fallback_root / "poster_cache"
    assert get_recent_store_path() == fallback_root / "recent_entries.json"


def test_data_fallback_root_trims_env_value(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = tmp_path / "runtime-debug"
    monkeypatch.setenv("DATA_FALLBACK_ROOT", f"  {root}  ")

    assert runtime_env_mod.get_data_fallback_root() == root


def test_blank_data_fallback_root_uses_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_FALLBACK_ROOT", "  ")

    assert runtime_env_mod.get_data_fallback_root() == Path("/tmp/emby_notifier_data")


def test_runtime_env_blank_env_path_uses_default_container_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_env_mod, "_running_from_project_repo", lambda: False)
    monkeypatch.setattr(runtime_env_mod, "_path_writable", lambda _p: True)
    monkeypatch.setenv("ENV_PATH", "")

    assert get_env_path() == Path("/data/.env")


def test_runtime_env_keeps_container_defaults_outside_local_repo_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_env_mod, "_running_from_project_repo", lambda: False)
    monkeypatch.setattr(runtime_env_mod, "_path_writable", lambda _p: True)
    monkeypatch.delenv("ENV_PATH", raising=False)
    monkeypatch.delenv("UI_PREFS_PATH", raising=False)
    monkeypatch.delenv("ADMIN_SESSION_SECRET_PATH", raising=False)
    monkeypatch.delenv("ADMIN_INIT_PASSWORD_PATH", raising=False)
    monkeypatch.delenv("POSTER_CACHE_DIR", raising=False)
    monkeypatch.delenv("RECENT_STORE_PATH", raising=False)

    assert get_env_path() == Path("/data/.env")
    assert get_ui_prefs_path() == Path("/data/ui_prefs.json")
    assert get_admin_session_secret_path() == Path("/data/.admin_session_secret")
    assert get_admin_init_password_path() == Path("/data/.admin_init_password")
    assert get_poster_cache_dir() == Path("/data/poster_cache")
    assert get_recent_store_path() == Path("/data/recent_entries.json")


def test_runtime_env_treats_source_tree_without_git_metadata_as_container_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app_root = tmp_path / "app"
    app_root.mkdir()
    monkeypatch.chdir(app_root)
    monkeypatch.setattr(runtime_env_mod, "_project_repo_root", lambda: app_root)
    monkeypatch.setattr(runtime_env_mod, "_path_writable", lambda _p: True)
    monkeypatch.delenv("ENV_PATH", raising=False)

    assert get_env_path() == Path("/data/.env")
