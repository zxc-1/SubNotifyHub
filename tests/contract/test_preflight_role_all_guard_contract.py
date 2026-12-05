from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from bootstrap import bootstrap_preflight as preflight_mod
from bootstrap.bootstrap_preflight import run_preflight_checks
from core import data_paths as data_paths_mod
from core.exceptions.base import ConfigurationError


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _make_settings(repo_root: Path, role: str) -> SimpleNamespace:
    return SimpleNamespace(
        CONFIG_SCHEMA_VERSION=1,
        CONFIG_STRICT=True,
        APP_ROLE=role,
        ADMIN_PASSWORD_FILE=str(repo_root / "data" / "emby_notifier_admin.json"),
        NOTIFIER_DEADLETTER_DIR=str(repo_root / "data" / "deadletter"),
        TG_BOT_DB_PATH=str(repo_root / "data" / "tg_bot.db"),
        TG_BOT_POLL_OFFSET_PATH=str(repo_root / "data" / "tg_bot_offset.json"),
    )


def _run(monkeypatch: pytest.MonkeyPatch, repo_root: Path, role: str, checked: list[tuple[Path, bool]] | None = None):
    # Opt into repo/data writes so this test isolates the role guard, not the repo/data guard.
    monkeypatch.setenv("SUBNOTIFY_ALLOW_FORMAL_DATA_WRITE", "1")
    monkeypatch.setattr(data_paths_mod, "project_repo_root", lambda: repo_root)
    monkeypatch.setattr(data_paths_mod, "running_from_project_repo", lambda: True)
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p, is_dir=False: True)
    # Preflight imports path_writable by name; replacing only the core.data_paths copy lets the real check
    # create data/deadletter and data/poster_cache inside the checkout.
    seen = [] if checked is None else checked
    monkeypatch.setattr(preflight_mod, "path_writable", lambda p, is_dir=False: seen.append((Path(p), is_dir)) or True)
    monkeypatch.setenv("ENV_PATH", str(repo_root / "data" / ".env"))
    monkeypatch.setenv("UI_PREFS_PATH", str(repo_root / "data" / "ui_prefs.json"))
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(repo_root / "data" / ".admin_session_secret"))

    app = SimpleNamespace(state=SimpleNamespace())
    return run_preflight_checks(
        app=app,
        settings=_make_settings(repo_root, role),
        poster_cache_dir=repo_root / "data" / "poster_cache",
        recent_store_path=repo_root / "data" / "recent_entries.json",
    )


@pytest.mark.parametrize("role", ["api", "worker", "API", "Worker", " worker "])
def test_preflight_rejects_non_all_role(monkeypatch: pytest.MonkeyPatch, repo_root: Path, role: str) -> None:
    with pytest.raises(ConfigurationError, match="APP_ROLE"):
        _run(monkeypatch, repo_root, role)


def test_preflight_allows_all_role(monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> None:
    checked: list[tuple[Path, bool]] = []
    preflight, warnings = _run(monkeypatch, repo_root, "all", checked)
    assert isinstance(preflight, dict)
    assert isinstance(warnings, list)
    assert (repo_root / "data" / "deadletter", True) in checked
    assert (repo_root / "data" / "poster_cache", True) in checked


def test_preflight_role_guard_has_no_bypass_env(monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> None:
    # There must be no escape hatch: even a plausible bypass env cannot enable a non-all role.
    monkeypatch.setenv("ALLOW_SPLIT_ROLE", "1")
    monkeypatch.setenv("ALLOW_ROLE_SPLIT", "1")
    with pytest.raises(ConfigurationError, match="APP_ROLE"):
        _run(monkeypatch, repo_root, "worker")
