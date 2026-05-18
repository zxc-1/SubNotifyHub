"""Regression tests for CRAWLER_DB_PATH /data fallback on read-only dev hosts.

Background: container default `/data/crawler/crawler.db` is unwritable on
macOS dev hosts (and any host without the /data volume). The crawler config
should detect this and fall back to a writable directory, matching the
behaviour already implemented for `crawler_overrides.json`.
"""

from __future__ import annotations

import pytest

from core import data_paths as data_paths_mod
from core.data_paths import clear_data_path_cache
from crawler.config import load_crawler_config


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
