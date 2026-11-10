"""容器里配置在 /data 下的存储写不了时，运行时静默改写到 DATA_FALLBACK_ROOT（默认在容器 /tmp，重建即丢）。

以前只有启动自检那 9 项会报；爬虫库、去重、秒传、Blob、凭据密钥等按需解析的存储兜底了谁也不知道。
现在两个兜底解析器每次真实兜底都登记，/health、/readyz、启动日志、validate-config 读同一份登记。
从仓库跑时的强制本地兜底是有意的，不登记。
"""

from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.health import _build_health_runtime_data
from core import data_paths as data_paths_mod
from core.data_paths import data_fallback_health_warnings, reset_data_fallback_state, resolve_file_with_data_fallback
from core.runtime_delivery_contract import evaluate_runtime_delivery_contract
from core.runtime_env import get_admin_init_password_path
from settings.runtime import reload_settings
from tests.unit.storage_fallback_support import DATA_ROOT, install_writability, set_repo_runtime
from tools import cli as cli_mod

_REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _reset_state():
    reset_data_fallback_state()
    yield
    reset_data_fallback_state()


@pytest.fixture
def fallback_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "debug-data"
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(root))
    monkeypatch.delenv("ADMIN_INIT_PASSWORD_PATH", raising=False)
    return root


def _resolve_crawler_db() -> Path:
    return resolve_file_with_data_fallback("/data/crawler/crawler.db", fallback_name="crawler/crawler.db")[0]


# 两个兜底解析器各挑一个启动自检不查的存储：爬虫库（core.data_paths）、管理员初始密码（core.runtime_env）。
_RESOLVERS = {
    "data_paths": (_resolve_crawler_db, "/data/crawler/crawler.db", "crawler/crawler.db"),
    "runtime_env": (get_admin_init_password_path, "/data/.admin_init_password", ".admin_init_password"),
}


def _health_warnings() -> list[str]:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    return list(_build_health_runtime_data(request)["warnings"])


def _fallback_log_records(caplog: pytest.LogCaptureFixture, fallback: Path) -> list[logging.LogRecord]:
    def kv(record: logging.LogRecord) -> dict:
        return getattr(record, "kv", None) or {}

    return [r for r in caplog.records if r.levelno == logging.WARNING and kv(r).get("兜底路径") == str(fallback)]


@pytest.mark.parametrize("resolver", list(_RESOLVERS), ids=list(_RESOLVERS))
def test_container_fallback_of_any_store_shows_in_health(fallback_root: Path, monkeypatch: pytest.MonkeyPatch, resolver: str) -> None:
    """不在启动自检名单里的存储兜底了，/health 也要报配置路径和实际写入路径。"""
    resolve, configured, name = _RESOLVERS[resolver]
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))

    assert resolve() == fallback_root / name
    assert f"storage_data_fallback: {configured} -> {fallback_root / name}" in _health_warnings()


@pytest.mark.parametrize("resolver", list(_RESOLVERS), ids=list(_RESOLVERS))
def test_dev_forced_fallback_is_not_reported(fallback_root: Path, monkeypatch: pytest.MonkeyPatch, resolver: str) -> None:
    """从仓库跑时 /data 路径一律改写到兜底目录，这是有意的，不算兜底告警。"""
    resolve, _configured, name = _RESOLVERS[resolver]
    set_repo_runtime(monkeypatch, from_repo=True)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))

    assert resolve() == fallback_root / name
    assert data_fallback_health_warnings() == []


@pytest.mark.parametrize("resolver", list(_RESOLVERS), ids=list(_RESOLVERS))
def test_writable_data_path_is_not_reported(fallback_root: Path, monkeypatch: pytest.MonkeyPatch, resolver: str) -> None:
    resolve, configured, _name = _RESOLVERS[resolver]
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(fallback_root,), writable=(DATA_ROOT,))

    assert resolve() == Path(configured)
    assert data_fallback_health_warnings() == []


def test_readyz_counts_fallback_as_fail_open_when_bootstrap_failed(fallback_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """/readyz 与其他 storage_* 一样：启动失败时把兜底列进 fail_open_active。"""
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    app = SimpleNamespace(state=SimpleNamespace(startup_report={"failed_critical": "x"}), routes=[])

    before = evaluate_runtime_delivery_contract(app).readyz.data["reasons"]
    _resolve_crawler_db()
    after = evaluate_runtime_delivery_contract(app).readyz.data["reasons"]

    assert "fail_open_active" not in before
    assert after == [*before, "fail_open_active"]


@pytest.mark.parametrize("resolver", list(_RESOLVERS), ids=list(_RESOLVERS))
def test_fallback_is_logged_once(fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, resolver: str) -> None:
    """看 docker logs 也能发现：每个兜底只打一条告警，反复解析、反复探活都不重复打。"""
    resolve, configured, name = _RESOLVERS[resolver]
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    caplog.set_level(logging.INFO)

    for _ in range(3):
        resolve()
        data_fallback_health_warnings()

    records = _fallback_log_records(caplog, fallback_root / name)
    assert len(records) == 1
    assert records[0].kv["配置路径"] == configured


def test_lazy_store_fallback_is_logged_when_resolved(fallback_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """按需解析的存储兜底时当场就打日志，不用等下一次探活。"""
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    caplog.set_level(logging.INFO)

    _resolve_crawler_db()

    assert len(_fallback_log_records(caplog, fallback_root / "crawler" / "crawler.db")) == 1


def _validate_config_lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    cli_mod.cmd_validate_config(argparse.Namespace())
    return capsys.readouterr().out.splitlines()


def test_validate_config_lists_every_recorded_fallback(
    tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """validate-config 的兜底 FAIL 列出登记表里全部兜底（含自检名单外的），不是只看那 9 项。"""
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))
    monkeypatch.setattr(cli_mod, "MANAGED_DATA_ROOT", tmp_path / "no-such-data-root")
    reload_settings()
    _resolve_crawler_db()

    lines = [line for line in _validate_config_lines(capsys) if "storage:data_fallback" in line]

    assert len(lines) == 1
    assert lines[0].startswith("[FAIL] storage:data_fallback - ")
    assert f"/data/crawler/crawler.db -> {fallback_root / 'crawler' / 'crawler.db'}" in lines[0]


def test_validate_config_probes_existing_store_dirs_under_data(
    tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """/data 下的存储子目录单独只读挂载时，按需解析的存储还没用到也要能在 validate-config 里查出来。"""
    data_root = tmp_path / "data"
    for name in ("crawler", "dedup"):
        (data_root / name).mkdir(parents=True)
    set_repo_runtime(monkeypatch, from_repo=False)
    install_writability(monkeypatch, blocked=(DATA_ROOT, data_root / "crawler"))
    monkeypatch.setattr(cli_mod, "MANAGED_DATA_ROOT", data_root)
    reload_settings()

    lines = _validate_config_lines(capsys)

    assert f"[FAIL] writable:data_subdir:crawler - {data_root / 'crawler'}" in lines
    assert f"[OK] writable:data_subdir:dedup - {data_root / 'dedup'}" in lines
    assert [line for line in lines if "data_subdir:netdisk_rapid" in line] == []
    assert not (data_root / "netdisk_rapid").exists()


def test_validate_config_skips_store_dir_probe_when_running_from_repo(
    tmp_path: Path, fallback_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_root = tmp_path / "data"
    (data_root / "crawler").mkdir(parents=True)
    set_repo_runtime(monkeypatch, from_repo=True)
    install_writability(monkeypatch, blocked=(DATA_ROOT, data_root / "crawler"))
    monkeypatch.setattr(cli_mod, "MANAGED_DATA_ROOT", data_root)
    reload_settings()

    assert [line for line in _validate_config_lines(capsys) if "data_subdir" in line] == []


# 运行时代码的顶层包（tests / scripts 以外）；新增顶层包时补进来。
_SOURCE_ROOTS = (
    "admin",
    "api",
    "application",
    "apps",
    "bootstrap",
    "core",
    "crawler",
    "domain",
    "douban_hotlist",
    "forward_bridge",
    "integrations",
    "notifier",
    "ports",
    "rex_bridge",
    "services",
    "settings",
    "tg_bot",
    "tools",
    "web_access",
)
_DATA_SUBDIR_LITERAL = re.compile(r"[\"']/data/([A-Za-z0-9_\-]+)(?:/|[\"'])")


def _runtime_sources() -> list[Path]:
    files = sorted(_REPO_ROOT.glob("*.py"))
    for root in _SOURCE_ROOTS:
        files.extend(sorted((_REPO_ROOT / root).rglob("*.py")))
    return files


def test_cli_store_dir_probe_covers_every_data_subdir_used_in_code() -> None:
    """代码里每个 /data/<子目录> 默认路径都要在 validate-config 的子目录探测名单里，新增存储时别漏。"""
    used: set[str] = set()
    for path in _runtime_sources():
        used.update(_DATA_SUBDIR_LITERAL.findall(path.read_text(encoding="utf-8")))

    assert {"crawler", "dedup", "netdisk_rapid", "blob_store", "deadletter"} <= used
    assert used - set(cli_mod.MANAGED_DATA_SUBDIRS) == set()


def test_data_paths_has_no_legacy_label_helper() -> None:
    """旧的 data_fallback_labels 只认 9 项，删掉以免再有人拿它判断兜底。"""
    assert not hasattr(data_paths_mod, "data_fallback_labels")
