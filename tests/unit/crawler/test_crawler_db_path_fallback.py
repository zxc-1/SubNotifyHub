"""Regression tests for CRAWLER_DB_PATH /data fallback on read-only dev hosts.

Background: container default `/data/crawler/crawler.db` is unwritable on
macOS dev hosts (and any host without the /data volume). The crawler config
should detect this and fall back to a writable directory, matching the
behaviour already implemented for `crawler_overrides.json`.
"""

from __future__ import annotations

import logging

import pytest

from core import data_paths as data_paths_mod
from core.data_paths import clear_data_path_cache
from core.logging.bizlog import get_biz_logger
from crawler.config import load_crawler_config
from services.crawler import admin_runtime_snapshot
from tests.unit.storage_fallback_support import DATA_ROOT, install_writability, set_repo_runtime


@pytest.fixture(autouse=True)
def _reset_data_path_cache():
    clear_data_path_cache()
    yield
    clear_data_path_cache()


def test_db_path_falls_back_when_default_data_unwritable(monkeypatch, tmp_path):
    """Default /data/crawler/crawler.db must fall back when /data is unwritable."""
    monkeypatch.delenv("CRAWLER_DB_PATH", raising=False)
    fallback_root = tmp_path / "fallback_root"
    fallback_root.mkdir()
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(fallback_root))
    # Force any /data probe to report unwritable so the test is deterministic
    # regardless of whether the host actually has /data (CI vs macOS dev).
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p: False)

    cfg = load_crawler_config()

    expected = fallback_root / "crawler/crawler.db"
    assert cfg.db_path == str(expected), f"db_path should fall back to {expected}, got {cfg.db_path!r}"


def test_db_path_keeps_explicit_path_outside_data(monkeypatch, tmp_path):
    """Explicit CRAWLER_DB_PATH outside /data must stay verbatim (fail-fast)."""
    explicit = tmp_path / "explicit" / "crawler.db"
    monkeypatch.setenv("CRAWLER_DB_PATH", str(explicit))
    # Even if the prober claims unwritable, paths outside the managed prefix
    # are not auto-rewritten.
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p: False)

    cfg = load_crawler_config()

    assert cfg.db_path == str(explicit)


def test_db_path_keeps_default_when_data_writable_outside_local_repo_runtime(monkeypatch):
    """When /data is writable and not in local repo runtime, keep the container default."""
    monkeypatch.delenv("CRAWLER_DB_PATH", raising=False)
    monkeypatch.setattr(data_paths_mod, "path_writable", lambda _p: True)
    monkeypatch.setattr(data_paths_mod, "running_from_project_repo", lambda: False)

    cfg = load_crawler_config()

    assert cfg.db_path == "/data/crawler/crawler.db"


@pytest.mark.parametrize("from_repo", [True, False], ids=["dev", "container"])
def test_repeated_path_fallback_does_not_mark_every_request_as_skipped(monkeypatch, tmp_path, caplog, from_repo):
    """开发机上「采集计划/列表」每次请求都会重新解析这三个回退路径；

    兜底告警最多出现一次（从仓库跑时不打，容器里登记表打一条），不能让之后每次请求的汇总都变成
    「⚠️ 完成（含跳过）」（2026-10-29 开发日志里约 720 条/小时）。
    """
    for name in ("CRAWLER_DB_PATH", "CRAWLER_OVERRIDES_FILE"):
        monkeypatch.delenv(name, raising=False)
    fallback_root = tmp_path / "fallback_root"
    fallback_root.mkdir()
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(fallback_root))
    set_repo_runtime(monkeypatch, from_repo=from_repo)
    install_writability(monkeypatch, blocked=(DATA_ROOT,))

    def _resolve_like_plan_list() -> None:
        admin_runtime_snapshot.overrides_store().read()
        load_crawler_config()

    _resolve_like_plan_list()  # 进程内第一次：容器里登记表照常告警
    caplog.set_level(logging.INFO)

    biz = get_biz_logger("tests.crawler.path_fallback")
    with biz.entry(domain="NSFW", action="采集计划/列表", group_title="path_fallback_repeat"):
        _resolve_like_plan_list()

    conclusions = [r for r in caplog.records if "path_fallback_repeat" in r.getMessage() and "完成" in r.getMessage()]
    assert len(conclusions) == 1
    record = conclusions[0]
    assert record.levelno == logging.INFO, f"重复的路径回退不应计入跳过：{record.getMessage()} kv={getattr(record, 'kv', None)}"
    assert "含跳过" not in record.getMessage()
