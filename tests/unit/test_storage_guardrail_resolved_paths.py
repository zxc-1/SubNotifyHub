"""存储自检要查运行时真正写的路径。

ui_prefs 运行时写 get_ui_prefs_path()：从仓库跑时兜底到 DATA_FALLBACK_ROOT，容器里 /data 不可写时也兜底。
启动自检和 validate-config 以前直接查 UI_PREFS_PATH 原值（默认 /data/ui_prefs.json），
开发环境的 /health 因此一直报 storage_not_writable: ui_prefs；validate-config 的 admin_session_secret 同理。

改查真实路径后，容器里 /data 不可写时各项都兜底写进 DATA_FALLBACK_ROOT（默认在容器 /tmp，重建即丢），
逐项可写检查全都通过，所以兜底另由登记表报 storage_data_fallback（/health 实时读，见
test_storage_data_fallback_registry.py）；从仓库跑时兜底是有意的，不报。
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from bootstrap import bootstrap_preflight as preflight_mod
from core.data_paths import clear_data_path_cache, data_fallback_health_warnings, reset_data_fallback_state
from settings.runtime import reload_settings
from tests.unit.storage_fallback_support import DATA_ROOT as _DATA_ROOT
from tests.unit.storage_fallback_support import install_writability as _install_writability
from tests.unit.storage_fallback_support import set_repo_runtime as _set_repo_runtime
from tools import cli as cli_mod


@pytest.fixture(autouse=True)
def _reset_data_path_cache():
    reset_data_fallback_state()
    yield
    reset_data_fallback_state()


@pytest.fixture
def fallback_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "debug-data"
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    monkeypatch.delenv("UI_PREFS_PATH", raising=False)
    monkeypatch.setattr(cli_mod, "MANAGED_DATA_ROOT", tmp_path / "no-such-data-root", raising=False)
    return root


def _storage_findings(tmp_path: Path) -> tuple[list[str], list[dict]]:
    """跑一遍启动自检，返回全部 storage_* 告警和 storage_issues（除 ui_prefs 外的路径都在 tmp_path 里且可写）。"""
    settings = SimpleNamespace(
        CONFIG_SCHEMA_VERSION=1,
        CONFIG_STRICT=True,
        APP_ROLE="all",
        ADMIN_PASSWORD_FILE=str(tmp_path / "admin.json"),
        NOTIFIER_DEADLETTER_DIR=str(tmp_path / "deadletter"),
        TG_BOT_DB_PATH=str(tmp_path / "tg_bot.db"),
        TG_BOT_POLL_OFFSET_PATH=str(tmp_path / "tg_bot_offset.json"),
    )
    preflight, warnings = preflight_mod.run_preflight_checks(
        app=SimpleNamespace(state=SimpleNamespace()),
        settings=settings,
        poster_cache_dir=tmp_path / "poster_cache",
        recent_store_path=tmp_path / "recent_entries.json",
    )
    return [w for w in warnings if w.startswith("storage_")], list(preflight["storage_issues"])


def test_dev_preflight_checks_fallback_ui_prefs_path_not_raw_data_path(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """开发环境：/data 不可写、兜底目录可写，运行时写兜底目录，自检不该报 ui_prefs；从仓库跑时兜底是有意的，也不报兜底。"""
    _set_repo_runtime(monkeypatch, from_repo=True)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT,))

    warnings, issues = _storage_findings(tmp_path)

    assert warnings == []
    assert issues == []


def test_dev_preflight_reports_unwritable_fallback_ui_prefs_path(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """兜底目录也不可写时照样要报，报的是运行时真正写的路径。"""
    _set_repo_runtime(monkeypatch, from_repo=True)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT, fallback_root))

    warnings, issues = _storage_findings(tmp_path)

    expected = fallback_root / "ui_prefs.json"
    assert warnings == [f"storage_not_writable: ui_prefs -> {expected}"]
    assert issues == [{"label": "ui_prefs", "path": str(expected), "writable": False}]


def test_container_preflight_reports_data_fallback_when_data_unwritable(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """容器里 /data 不可写：运行时兜底写进 DATA_FALLBACK_ROOT，逐项可写检查通过，但要另报兜底（重建容器会丢）。

    兜底由登记表报（/health 实时读），启动自检不再自己拼一份，免得 /health 里同一项报两遍。
    """
    _set_repo_runtime(monkeypatch, from_repo=False)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT,))

    warnings, issues = _storage_findings(tmp_path)

    assert warnings == []
    assert issues == []
    assert data_fallback_health_warnings() == [f"storage_data_fallback: /data/ui_prefs.json -> {fallback_root / 'ui_prefs.json'}"]


def test_container_preflight_reports_both_when_fallback_also_unwritable(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """兜底目录也写不了时两件事都报：落在兜底目录，且兜底目录不可写。"""
    _set_repo_runtime(monkeypatch, from_repo=False)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT, fallback_root))

    warnings, issues = _storage_findings(tmp_path)

    expected = fallback_root / "ui_prefs.json"
    assert warnings == [f"storage_not_writable: ui_prefs -> {expected}"]
    assert issues == [{"label": "ui_prefs", "path": str(expected), "writable": False}]
    assert data_fallback_health_warnings() == [f"storage_data_fallback: /data/ui_prefs.json -> {expected}"]


def test_container_preflight_checks_data_path_when_data_writable(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """/data 可写时运行时写 /data，兜底目录坏了不相干，什么都不该报。"""
    _set_repo_runtime(monkeypatch, from_repo=False)
    _install_writability(monkeypatch, blocked=(fallback_root,), writable=(_DATA_ROOT,))

    warnings, issues = _storage_findings(tmp_path)

    assert warnings == []
    assert issues == []
    assert data_fallback_health_warnings() == []


@pytest.mark.parametrize("from_repo", [False, True], ids=["container", "dev"])
def test_preflight_logs_data_fallback_only_in_container(
    tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, from_repo: bool
) -> None:
    """容器落到兜底目录时启动日志要有一条告警（看 docker logs 也能发现）；从仓库跑时兜底是有意的，不打。"""
    _set_repo_runtime(monkeypatch, from_repo=from_repo)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT,))
    caplog.set_level(logging.INFO)

    _storage_findings(tmp_path)

    expected = str(fallback_root / "ui_prefs.json")
    records = [r for r in caplog.records if r.levelno == logging.WARNING and (getattr(r, "kv", None) or {}).get("兜底路径") == expected]
    if from_repo:
        assert records == []
    else:
        assert len(records) == 1
        assert records[0].kv["配置路径"] == "/data/ui_prefs.json"


@pytest.mark.parametrize("fallback_writable", [True, False], ids=["fallback-writable", "fallback-unwritable"])
def test_validate_config_checks_resolved_ui_prefs_and_session_secret_paths(
    tmp_path: Path,
    fallback_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fallback_writable: bool,
) -> None:
    """validate-config 也查运行时真正写的路径（开发环境就是兜底目录）。"""
    monkeypatch.delenv("ADMIN_SESSION_SECRET_PATH", raising=False)
    _set_repo_runtime(monkeypatch, from_repo=True)
    blocked = (_DATA_ROOT,) if fallback_writable else (_DATA_ROOT, fallback_root)
    _install_writability(monkeypatch, blocked=blocked)
    clear_data_path_cache()
    reload_settings()

    cli_mod.cmd_validate_config(argparse.Namespace())
    lines = capsys.readouterr().out.splitlines()

    status = "OK" if fallback_writable else "FAIL"
    assert f"[{status}] writable:ui_prefs - {fallback_root / 'ui_prefs.json'}" in lines
    assert f"[{status}] writable:admin_session_secret - {fallback_root / '.admin_session_secret'}" in lines
    assert [line for line in lines if "storage:data_fallback" in line] == []


def test_validate_config_fails_when_container_storage_falls_back(
    tmp_path: Path,
    fallback_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """容器里 /data 不可写：各项兜底后逐项可写检查都过，但 validate-config 要单独 FAIL，说明数据没落在 /data。"""
    for name in ("ADMIN_SESSION_SECRET_PATH", "ADMIN_PASSWORD_FILE", "NOTIFIER_DEADLETTER_DIR", "TG_BOT_DB_PATH", "TG_BOT_POLL_OFFSET_PATH"):
        monkeypatch.delenv(name, raising=False)
    _set_repo_runtime(monkeypatch, from_repo=False)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT,))
    clear_data_path_cache()
    reload_settings()

    cli_mod.cmd_validate_config(argparse.Namespace())
    lines = capsys.readouterr().out.splitlines()

    assert f"[OK] writable:ui_prefs - {fallback_root / 'ui_prefs.json'}" in lines
    fallback_lines = [line for line in lines if "storage:data_fallback" in line]
    assert len(fallback_lines) == 1
    assert fallback_lines[0].startswith("[FAIL] storage:data_fallback - ")
    expected_pairs = {
        "/data/.admin_session_secret": fallback_root / ".admin_session_secret",
        "/data/emby_notifier_admin.json": fallback_root / "emby_notifier_admin.json",
        "/data/deadletter": fallback_root / "deadletter",
        "/data/tg_bot.db": fallback_root / "tg_bot.db",
        "/data/tg_bot_offset.json": fallback_root / "tg_bot_offset.json",
        "/data/ui_prefs.json": fallback_root / "ui_prefs.json",
    }
    for configured, fallback in expected_pairs.items():
        assert f"{configured} -> {fallback}" in fallback_lines[0]
