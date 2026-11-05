"""存储自检要查运行时真正写的路径。

ui_prefs 运行时写 get_ui_prefs_path()：从仓库跑时兜底到 DATA_FALLBACK_ROOT，容器里 /data 不可写时也兜底。
启动自检和 validate-config 以前直接查 UI_PREFS_PATH 原值（默认 /data/ui_prefs.json），
开发环境的 /health 因此一直报 storage_not_writable: ui_prefs；validate-config 的 admin_session_secret 同理。

改查真实路径后，容器里 /data 不可写时各项都兜底写进 DATA_FALLBACK_ROOT（默认在容器 /tmp，重建即丢），
逐项可写检查全都通过，所以另报 storage_data_fallback；从仓库跑时兜底是有意的，不报。
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from bootstrap import bootstrap_preflight as preflight_mod
from core import data_paths as data_paths_mod
from core import preflight_helpers
from core import runtime_env as runtime_env_mod
from core.data_paths import clear_data_path_cache
from settings.runtime import reload_settings
from tools import cli as cli_mod

_DATA_ROOT = Path("/data")


@pytest.fixture(autouse=True)
def _reset_data_path_cache():
    clear_data_path_cache()
    yield
    clear_data_path_cache()


@pytest.fixture
def fallback_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "debug-data"
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    monkeypatch.delenv("UI_PREFS_PATH", raising=False)
    return root


def _under(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path.is_relative_to(root) for root in roots)


def _install_writability(monkeypatch: pytest.MonkeyPatch, *, blocked: tuple[Path, ...], writable: tuple[Path, ...] = ()) -> None:
    """写权限探测换成假的：blocked 下不可写，writable 下可写，其余（都在 tmp_path 里）走真实探测，真实 /data 碰不到。"""

    def fake(path: Path, *, is_dir: bool = False) -> bool:
        target = Path(path) if is_dir else Path(path).parent
        if _under(target, blocked):
            return False
        if _under(target, writable):
            return True
        return preflight_helpers.path_writable(Path(path), is_dir=is_dir)

    for module in (preflight_mod, cli_mod, data_paths_mod):
        monkeypatch.setattr(module, "path_writable", fake)
    monkeypatch.setattr(runtime_env_mod, "_path_writable", fake)


def _set_repo_runtime(monkeypatch: pytest.MonkeyPatch, *, from_repo: bool) -> None:
    """from_repo=True 模拟从仓库跑（开发环境），False 模拟容器。"""
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setattr(runtime_env_mod, "_running_from_project_repo", lambda: from_repo)
    monkeypatch.setattr(runtime_env_mod, "_project_repo_root", lambda: repo_root)
    for module in (data_paths_mod, preflight_mod):
        monkeypatch.setattr(module, "running_from_project_repo", lambda: from_repo)
        monkeypatch.setattr(module, "project_repo_root", lambda: repo_root)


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
    """容器里 /data 不可写：运行时兜底写进 DATA_FALLBACK_ROOT，逐项可写检查通过，但要另报兜底（重建容器会丢）。"""
    _set_repo_runtime(monkeypatch, from_repo=False)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT,))

    warnings, issues = _storage_findings(tmp_path)

    assert warnings == [f"storage_data_fallback: ui_prefs -> {fallback_root / 'ui_prefs.json'}"]
    assert issues == []


def test_container_preflight_reports_both_when_fallback_also_unwritable(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """兜底目录也写不了时两件事都报：落在兜底目录，且兜底目录不可写。"""
    _set_repo_runtime(monkeypatch, from_repo=False)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT, fallback_root))

    warnings, issues = _storage_findings(tmp_path)

    expected = fallback_root / "ui_prefs.json"
    assert warnings == [f"storage_not_writable: ui_prefs -> {expected}", f"storage_data_fallback: ui_prefs -> {expected}"]
    assert issues == [{"label": "ui_prefs", "path": str(expected), "writable": False}]


def test_container_preflight_checks_data_path_when_data_writable(tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """/data 可写时运行时写 /data，兜底目录坏了不相干，什么都不该报。"""
    _set_repo_runtime(monkeypatch, from_repo=False)
    _install_writability(monkeypatch, blocked=(fallback_root,), writable=(_DATA_ROOT,))

    warnings, issues = _storage_findings(tmp_path)

    assert warnings == []
    assert issues == []


@pytest.mark.parametrize("from_repo", [False, True], ids=["container", "dev"])
def test_preflight_logs_data_fallback_only_in_container(
    tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, from_repo: bool
) -> None:
    """容器落到兜底目录时启动日志要有一条告警（看 docker logs 也能发现）；从仓库跑时兜底是有意的，不打。"""
    _set_repo_runtime(monkeypatch, from_repo=from_repo)
    _install_writability(monkeypatch, blocked=(_DATA_ROOT,))
    caplog.set_level(logging.INFO)

    _storage_findings(tmp_path)

    records = [r for r in caplog.records if r.levelno == logging.WARNING and str(fallback_root) in str((getattr(r, "kv", None) or {}).get("兜底目录", ""))]
    if from_repo:
        assert records == []
    else:
        assert len(records) == 1
        assert records[0].kv["兜底的存储项"] == "ui_prefs"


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
    labels = "admin_password_file, admin_session_secret, deadletter_dir, tg_bot_db, tg_bot_poll_offset, ui_prefs"
    assert len(fallback_lines) == 1
    assert fallback_lines[0].startswith(f"[FAIL] storage:data_fallback - {labels} -> {fallback_root}")
