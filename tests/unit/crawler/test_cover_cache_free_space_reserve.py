"""封面 / 预览缓存的磁盘剩余空间下限。

缓存放在 /data 卷，和 crawler 库、NSFW 导入共用一块盘（生产 18G 的盘剩 12G）。预览图按原图大小缓存，
和封面共用 2 万个文件 / 20 GB 的上限；只看这两个上限，缓存能把盘写满，数据库跟着写不进去。
剩余空间低于 COVER_CACHE_MIN_FREE_GB（默认 5 GB）时按最久没用的先删，删到腾回下限；刚写、刚读的文件不删。
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path

import pytest

from core.logging import bizlog
from crawler import cover_cache

MiB = 1024**2
GiB = 1024**3


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "cover_cache"
    monkeypatch.setenv("COVER_CACHE_DIR", str(root))
    for name in ("COVER_CACHE_MIN_FREE_GB", "COVER_CACHE_MAX_FILES", "COVER_CACHE_MAX_GB"):
        monkeypatch.delenv(name, raising=False)
    # 告警按 reason 节流 30 秒，节流表是进程级的；不清的话前面的用例打过，这里就看不到。
    monkeypatch.setattr(bizlog, "_throttle_map", {})
    return root


def _cached_file(root: Path, rel: str, *, size: int, age_sec: float) -> Path:
    """稀疏文件：不真占盘。atime / mtime 都设成 age_sec 秒前（缓存按访问时间淘汰）。"""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        fh.truncate(size)
    ts = time.time() - age_sec
    os.utime(path, (ts, ts))
    return path


def _fake_free(monkeypatch: pytest.MonkeyPatch, free_bytes: int) -> list[str]:
    """磁盘剩余空间是环境事实，换成假的；返回被查询过的路径。"""
    seen: list[str] = []

    def fake(path):
        seen.append(str(path))
        return shutil._ntuple_diskusage(total=100 * GiB, used=100 * GiB - free_bytes, free=free_bytes)

    monkeypatch.setattr(shutil, "disk_usage", fake)
    return seen


def _low_space_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno == logging.WARNING and "删除文件数" in (getattr(r, "kv", None) or {})]


@pytest.mark.parametrize(
    ("shortfall", "deleted"),
    [(1 * MiB, 1), (3 * MiB, 2), (4 * MiB, 2)],
    ids=["one-file-enough", "needs-two", "exactly-two"],
)
def test_low_free_space_evicts_least_recently_used_until_reserve(
    cache_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, shortfall: int, deleted: int
) -> None:
    """比下限少多少就从最久没用的删起多少，封面和预览图一起算，删够就停；失败记录不是缓存，不删。"""
    monkeypatch.setenv("COVER_CACHE_MIN_FREE_GB", "1")
    by_age = [
        _cached_file(cache_root, "covers/c5/360x540/a.webp", size=2 * MiB, age_sec=3 * 3600),
        _cached_file(cache_root, "previews/ab/cd/abcd.img", size=2 * MiB, age_sec=2 * 3600),
        _cached_file(cache_root, "covers/c5/360x540/b.webp", size=2 * MiB, age_sec=3600),
    ]
    failures = _cached_file(cache_root, "failures.json", size=10, age_sec=4 * 3600)
    seen = _fake_free(monkeypatch, GiB - shortfall)

    with caplog.at_level(logging.WARNING):
        cover_cache.ensure_cache_limits()

    assert [p.exists() for p in by_age] == [False] * deleted + [True] * (len(by_age) - deleted)
    assert failures.exists()
    # 查的是缓存目录所在的盘，不是当前目录或根目录。
    assert seen and all(Path(p) == cache_root for p in seen)
    warnings = _low_space_warnings(caplog)
    assert len(warnings) == 1
    assert str(warnings[0].kv["删除文件数"]) == str(deleted)


def test_low_free_space_with_only_fresh_files_deletes_nothing_and_stays_quiet(
    cache_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """缓存里全是刚用过的文件：什么都不删，也不打「已删除」的告警（盘满不是缓存造成的）。"""
    monkeypatch.setenv("COVER_CACHE_MIN_FREE_GB", "1")
    fresh = [_cached_file(cache_root, f"covers/c5/360x540/{n}.webp", size=MiB, age_sec=5) for n in "ab"]
    _fake_free(monkeypatch, 0)

    with caplog.at_level(logging.WARNING):
        cover_cache.ensure_cache_limits()

    assert all(p.exists() for p in fresh)
    assert _low_space_warnings(caplog) == []


def test_free_space_eviction_is_not_double_counted_by_size_cap(cache_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """腾空间删掉的文件要从总大小里扣掉：扣掉后已在体积上限内，体积上限不再多删。"""
    monkeypatch.setenv("COVER_CACHE_MIN_FREE_GB", "1")
    monkeypatch.setenv("COVER_CACHE_MAX_GB", "0.1")  # 102.4 MiB
    a = _cached_file(cache_root, "covers/c5/360x540/a.webp", size=2 * MiB, age_sec=3 * 3600)
    b = _cached_file(cache_root, "covers/c5/360x540/b.webp", size=1 * MiB, age_sec=2 * 3600)
    c = _cached_file(cache_root, "previews/ab/cd/abcd.img", size=100 * MiB, age_sec=3600)
    _fake_free(monkeypatch, GiB - MiB)

    cover_cache.ensure_cache_limits()

    assert (a.exists(), b.exists(), c.exists()) == (False, True, True)


def test_recently_used_files_survive_low_free_space(cache_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """刚写进缓存、正要返回给浏览器的封面和刚读过的预览不删，删不够就停在那里，不让本次请求 404。"""
    monkeypatch.setenv("COVER_CACHE_MIN_FREE_GB", "1")
    stale = _cached_file(cache_root, "covers/c5/360x540/old.webp", size=MiB, age_sec=3600)
    just_written = _cached_file(cache_root, "covers/c5/360x540/new.webp", size=MiB, age_sec=0)
    just_read = _cached_file(cache_root, "previews/ab/cd/abcd.img", size=MiB, age_sec=30)
    _fake_free(monkeypatch, 0)

    with caplog.at_level(logging.WARNING):
        cover_cache.ensure_cache_limits()

    assert not stale.exists()
    assert just_written.exists() and just_read.exists()
    assert len(_low_space_warnings(caplog)) == 1


def test_free_space_at_reserve_keeps_cache(cache_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setenv("COVER_CACHE_MIN_FREE_GB", "1")
    old = _cached_file(cache_root, "covers/c5/360x540/a.webp", size=MiB, age_sec=3600)
    _fake_free(monkeypatch, GiB)

    with caplog.at_level(logging.WARNING):
        cover_cache.ensure_cache_limits()

    assert old.exists()
    assert _low_space_warnings(caplog) == []


@pytest.mark.parametrize("raw", ["0", "-3"])
def test_zero_reserve_disables_free_space_guard(cache_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, raw: str) -> None:
    """设成 0（负数按 0 算）就关掉这道下限：不删，也不去查磁盘。"""
    monkeypatch.setenv("COVER_CACHE_MIN_FREE_GB", raw)
    old = _cached_file(cache_root, "covers/c5/360x540/a.webp", size=MiB, age_sec=3600)
    seen = _fake_free(monkeypatch, 0)

    with caplog.at_level(logging.WARNING):
        cover_cache.ensure_cache_limits()

    assert old.exists()
    assert seen == []
    assert _low_space_warnings(caplog) == []


def test_disk_usage_error_keeps_count_and_size_caps(cache_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """查不到剩余空间时不报错，文件数 / 体积上限照常淘汰。"""
    monkeypatch.setenv("COVER_CACHE_MAX_FILES", "2")
    oldest = _cached_file(cache_root, "covers/c5/360x540/a.webp", size=10, age_sec=3 * 3600)
    middle = _cached_file(cache_root, "covers/c5/360x540/b.webp", size=10, age_sec=2 * 3600)
    newest = _cached_file(cache_root, "covers/c5/360x540/c.webp", size=10, age_sec=3600)

    def broken(_path):
        raise OSError("statvfs failed")

    monkeypatch.setattr(shutil, "disk_usage", broken)
    cover_cache.ensure_cache_limits()

    assert (oldest.exists(), middle.exists(), newest.exists()) == (False, True, True)


@pytest.mark.parametrize(("free_bytes", "kept"), [(5 * GiB - MiB, False), (5 * GiB, True)], ids=["below", "at"])
def test_default_reserve_is_5_gb(cache_root: Path, monkeypatch: pytest.MonkeyPatch, free_bytes: int, kept: bool) -> None:
    """默认下限 5 GB：留够一次 NSFW 导入要的空间（源文件 + public.db + WAL + 64 MB，生产 public.db 约 0.5 GB）。"""
    old = _cached_file(cache_root, "covers/c5/360x540/a.webp", size=MiB, age_sec=3600)
    _fake_free(monkeypatch, free_bytes)

    cover_cache.ensure_cache_limits()

    assert old.exists() is kept
