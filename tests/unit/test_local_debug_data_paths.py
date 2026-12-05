from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from bootstrap import bootstrap_preflight as preflight_mod
from bootstrap.bootstrap_preflight import run_preflight_checks
from core import data_paths as data_paths_mod
from core.data_paths import clear_data_path_cache, resolve_file_with_data_fallback
from core.exceptions.base import ConfigurationError
from services.dedup.stores.config_store import get_default_config_path
from services.dedup.stores.monitor_log_store import MonitorLogStore
from services.dedup.stores.operation_log import OperationLogStore
from services.dedup.stores.scan_store import ScanStore
from services.dedup.stores.template_store import TemplateStore


@pytest.fixture(autouse=True)
def _reset_data_path_cache():
    clear_data_path_cache()
    yield
    clear_data_path_cache()


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


@pytest.fixture
def fallback_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "debug-data"
    root.mkdir()
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    return root


@pytest.fixture
def fake_local_repo_runtime(monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> None:
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p, is_dir=False: True)
    monkeypatch.setattr(data_paths_mod, "project_repo_root", lambda: repo_root)
    monkeypatch.setattr(data_paths_mod, "running_from_project_repo", lambda: True)


@pytest.fixture
def fake_repo_checkout_for_preflight(monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> None:
    # bootstrap_preflight 按名字导入了这两个函数，只替换 core.data_paths 上的够不着它；
    # 那样结果取决于当前目录有没有 .git，git archive 导出的副本里没有，拒绝的用例就会失败
    for module in (data_paths_mod, preflight_mod):
        monkeypatch.setattr(module, "project_repo_root", lambda: repo_root)
        monkeypatch.setattr(module, "running_from_project_repo", lambda: True)


def test_relative_data_path_falls_back_to_debug_root_in_local_repo_runtime(
    fake_local_repo_runtime: None,
    fallback_root: Path,
) -> None:
    resolved, used_fallback = resolve_file_with_data_fallback("data/dedup/operations.db", fallback_name="dedup/operations.db")

    assert used_fallback is True
    assert resolved == fallback_root / "dedup/operations.db"


def test_absolute_container_data_path_falls_back_to_debug_root_in_local_repo_runtime(
    fake_local_repo_runtime: None,
    fallback_root: Path,
) -> None:
    resolved, used_fallback = resolve_file_with_data_fallback("/data/crawler/crawler.db", fallback_name="crawler/crawler.db")

    assert used_fallback is True
    assert resolved == fallback_root / "crawler/crawler.db"


def test_explicit_path_outside_managed_data_kept_verbatim_in_local_repo_runtime(
    fake_local_repo_runtime: None,
    tmp_path: Path,
) -> None:
    explicit = tmp_path / "custom" / "ops.db"
    resolved, used_fallback = resolve_file_with_data_fallback(str(explicit), fallback_name="dedup/operations.db")

    assert used_fallback is False
    assert resolved == explicit


def test_dedup_store_defaults_resolve_under_debug_root(
    fake_local_repo_runtime: None,
    fallback_root: Path,
) -> None:
    op_store = OperationLogStore()
    scan_store = ScanStore()
    monitor_store = MonitorLogStore()
    template_store = TemplateStore()

    assert Path(op_store._db_path) == fallback_root / "dedup/operations.db"
    assert Path(scan_store._db_path) == fallback_root / "dedup/scan_history.db"
    assert Path(monitor_store._db_path) == fallback_root / "dedup/monitor.db"
    assert template_store._storage_path == fallback_root / "dedup/templates.json"


def test_config_store_default_path_resolves_under_debug_root(
    fake_local_repo_runtime: None,
    fallback_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEDUP_DATA_DIR", raising=False)

    assert get_default_config_path() == fallback_root / "dedup/config.json"


def test_preflight_rejects_repo_data_paths_when_local_runtime(
    monkeypatch: pytest.MonkeyPatch,
    repo_root: Path,
    fake_repo_checkout_for_preflight: None,
) -> None:
    monkeypatch.delenv("SUBNOTIFY_ALLOW_FORMAL_DATA_WRITE", raising=False)

    app = SimpleNamespace(state=SimpleNamespace())
    settings = SimpleNamespace(
        CONFIG_SCHEMA_VERSION=1,
        CONFIG_STRICT=True,
        APP_ROLE="all",
        ADMIN_PASSWORD_FILE=str(repo_root / "data" / "emby_notifier_admin.json"),
        NOTIFIER_DEADLETTER_DIR=str(repo_root / "data" / "deadletter"),
        TG_BOT_DB_PATH=str(repo_root / "data" / "tg_bot.db"),
        TG_BOT_POLL_OFFSET_PATH=str(repo_root / "data" / "tg_bot_offset.json"),
    )
    poster_cache_dir = repo_root / "data" / "poster_cache"
    recent_store_path = repo_root / "data" / "recent_entries.json"

    monkeypatch.setenv("ENV_PATH", str(repo_root / "data" / ".env"))
    monkeypatch.setenv("UI_PREFS_PATH", str(repo_root / "data" / "ui_prefs.json"))
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(repo_root / "data" / ".admin_session_secret"))

    with pytest.raises(ConfigurationError, match="repo/data"):
        run_preflight_checks(
            app=app,
            settings=settings,
            poster_cache_dir=poster_cache_dir,
            recent_store_path=recent_store_path,
        )


def test_preflight_allows_repo_data_paths_when_explicitly_opted_in(
    monkeypatch: pytest.MonkeyPatch,
    repo_root: Path,
    fake_repo_checkout_for_preflight: None,
) -> None:
    monkeypatch.setenv("SUBNOTIFY_ALLOW_FORMAL_DATA_WRITE", "1")
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p, is_dir=False: True)
    # 预检按名字导入了 path_writable，只替换 core.data_paths 那份的话，真实检查会在仓库里建出 data/deadletter 和 data/poster_cache
    checked: list[tuple[Path, bool]] = []
    monkeypatch.setattr(preflight_mod, "path_writable", lambda p, is_dir=False: checked.append((Path(p), is_dir)) or True)

    app = SimpleNamespace(state=SimpleNamespace())
    settings = SimpleNamespace(
        CONFIG_SCHEMA_VERSION=1,
        CONFIG_STRICT=True,
        APP_ROLE="all",
        ADMIN_PASSWORD_FILE=str(repo_root / "data" / "emby_notifier_admin.json"),
        NOTIFIER_DEADLETTER_DIR=str(repo_root / "data" / "deadletter"),
        TG_BOT_DB_PATH=str(repo_root / "data" / "tg_bot.db"),
        TG_BOT_POLL_OFFSET_PATH=str(repo_root / "data" / "tg_bot_offset.json"),
    )
    poster_cache_dir = repo_root / "data" / "poster_cache"
    recent_store_path = repo_root / "data" / "recent_entries.json"

    monkeypatch.setenv("ENV_PATH", str(repo_root / "data" / ".env"))
    monkeypatch.setenv("UI_PREFS_PATH", str(repo_root / "data" / "ui_prefs.json"))
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(repo_root / "data" / ".admin_session_secret"))

    preflight, warnings = run_preflight_checks(
        app=app,
        settings=settings,
        poster_cache_dir=poster_cache_dir,
        recent_store_path=recent_store_path,
    )

    assert isinstance(preflight, dict)
    assert isinstance(warnings, list)
    assert (repo_root / "data" / "deadletter", True) in checked
    assert (poster_cache_dir, True) in checked


def test_source_tree_without_git_metadata_keeps_container_data_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app_root = tmp_path / "app"
    app_root.mkdir()
    monkeypatch.chdir(app_root)
    monkeypatch.setattr(data_paths_mod, "project_repo_root", lambda: app_root)
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p, is_dir=False: True)

    resolved, used_fallback = resolve_file_with_data_fallback("/data/tg_bot.db", fallback_name="tg_bot.db")

    assert used_fallback is False
    assert resolved == Path("/data/tg_bot.db")
