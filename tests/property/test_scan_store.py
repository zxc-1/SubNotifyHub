"""扫描结果存储属性测试

测试扫描结果的持久化、加载、列表、删除和自动清理功能。

Validates: Requirements 19.1, 19.3, 19.6
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from services.dedup.models.media import DuplicateGroup, MediaFile
from services.dedup.models.scan import ScanOptions
from services.dedup.stores.scan_store import (
    ScanResult,
    ScanStore,
    ScanSummary,
)

# ============================================================================
# 测试辅助
# ============================================================================


def run_async(coro):
    """运行异步协程"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# 生成有效的任务 ID
valid_task_id = st.uuids().map(str)


# 生成有效的扫描选项
@st.composite
def scan_options_strategy(draw):
    return ScanOptions(
        target=draw(st.sampled_from(["115", "emby", "all"])),
        video_only=draw(st.booleans()),
        recursive=draw(st.booleans()),
        path_filter=draw(st.none() | st.text(min_size=1, max_size=50)),
        incremental=draw(st.booleans()),
    )


# 生成有效的扫描摘要
@st.composite
def scan_summary_strategy(draw):
    return ScanSummary(
        duplicate_groups=draw(st.integers(min_value=0, max_value=1000)),
        duplicate_files=draw(st.integers(min_value=0, max_value=5000)),
        reclaimable_size=draw(st.integers(min_value=0, max_value=10**12)),
        total_scanned=draw(st.integers(min_value=0, max_value=100000)),
        scan_duration_seconds=draw(st.floats(min_value=0, max_value=3600)),
    )


# 生成简单的媒体文件
@st.composite
def simple_media_file_strategy(draw):
    return MediaFile(
        file_id=draw(st.uuids().map(str)),
        path=f"/media/{draw(st.text(min_size=1, max_size=20, alphabet='abcdefghijklmnopqrstuvwxyz'))}.mkv",
        name=f"{draw(st.text(min_size=1, max_size=20, alphabet='abcdefghijklmnopqrstuvwxyz'))}.mkv",
        size=draw(st.integers(min_value=1000, max_value=10**10)),
        quality_score=draw(st.floats(min_value=0, max_value=100)),
    )


# 生成简单的重复组
@st.composite
def simple_duplicate_group_strategy(draw):
    files = draw(st.lists(simple_media_file_strategy(), min_size=2, max_size=5))
    total_size = sum(f.size for f in files)
    return DuplicateGroup(
        group_id=draw(st.uuids().map(str)),
        media_title=f"Movie {draw(st.integers(min_value=1, max_value=1000))}",
        media_id=f"tmdb-{draw(st.integers(min_value=1, max_value=100000))}",
        media_type=draw(st.sampled_from(["movie", "tv", "adult"])),
        match_type=draw(st.sampled_from(["sha1", "media_id", "similar"])),
        file_count=len(files),
        total_size=total_size,
        reclaimable_size=total_size - min(f.size for f in files),
        files=files,
        recommended_file_id=files[0].file_id if files else "",
    )


# 生成扫描结果
@st.composite
def scan_result_strategy(draw):
    groups = draw(st.lists(simple_duplicate_group_strategy(), min_size=0, max_size=5))
    summary = ScanSummary(
        duplicate_groups=len(groups),
        duplicate_files=sum(g.file_count for g in groups),
        reclaimable_size=sum(g.reclaimable_size for g in groups),
        total_scanned=draw(st.integers(min_value=100, max_value=10000)),
        scan_duration_seconds=draw(st.floats(min_value=0.1, max_value=300)),
    )
    return ScanResult(
        task_id=draw(valid_task_id),
        scan_time=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        options=draw(scan_options_strategy()),
        summary=summary,
        groups=groups,
        status=draw(st.sampled_from(["completed", "failed", "cancelled"])),
        error_message=draw(st.text(max_size=100)) if draw(st.booleans()) else "",
    )


# ============================================================================
# Property 44: 扫描结果持久化 Round-Trip
# ============================================================================


class TestProperty44ScanResultPersistence:
    """Property 44: 扫描结果持久化 Round-Trip

    Validates: Requirements 19.1, 19.3
    """

    @given(result=scan_result_strategy())
    @settings(max_examples=50, deadline=None)
    def test_save_and_load_roundtrip(self, result: ScanResult):
        """测试保存和加载扫描结果往返

        **Validates: Requirements 19.1, 19.3**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                # 保存
                run_async(store.save(result))

                # 加载
                loaded = run_async(store.load(result.task_id))

                # 验证基本字段
                assert loaded is not None
                assert loaded.task_id == result.task_id
                assert loaded.scan_time == result.scan_time
                assert loaded.status == result.status
                assert loaded.error_message == result.error_message

                # 验证选项
                assert loaded.options.target == result.options.target
                assert loaded.options.video_only == result.options.video_only
                assert loaded.options.recursive == result.options.recursive
                assert loaded.options.incremental == result.options.incremental

                # 验证摘要
                assert loaded.summary.duplicate_groups == result.summary.duplicate_groups
                assert loaded.summary.duplicate_files == result.summary.duplicate_files
                assert loaded.summary.reclaimable_size == result.summary.reclaimable_size
                assert loaded.summary.total_scanned == result.summary.total_scanned

                # 验证重复组数量
                assert len(loaded.groups) == len(result.groups)

                # 验证每个重复组
                for orig, load in zip(result.groups, loaded.groups, strict=False):
                    assert load.group_id == orig.group_id
                    assert load.media_title == orig.media_title
                    assert load.media_id == orig.media_id
                    assert load.file_count == orig.file_count
                    assert len(load.files) == len(orig.files)
            finally:
                store.close()

    @given(result=scan_result_strategy())
    @settings(max_examples=30, deadline=None)
    def test_summary_serialization_roundtrip(self, result: ScanResult):
        """测试摘要序列化往返

        **Validates: Requirement 19.5**
        """
        summary = result.summary

        # 序列化
        data = summary.to_dict()

        # 反序列化
        restored = ScanSummary.from_dict(data)

        # 验证
        assert restored.duplicate_groups == summary.duplicate_groups
        assert restored.duplicate_files == summary.duplicate_files
        assert restored.reclaimable_size == summary.reclaimable_size
        assert restored.total_scanned == summary.total_scanned
        assert abs(restored.scan_duration_seconds - summary.scan_duration_seconds) < 0.001

    def test_load_nonexistent_returns_none(self):
        """测试加载不存在的记录返回 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                loaded = run_async(store.load("nonexistent-task-id"))
                assert loaded is None
            finally:
                store.close()

    @given(result=scan_result_strategy())
    @settings(max_examples=20, deadline=None)
    def test_update_existing_result(self, result: ScanResult):
        """测试更新已存在的扫描结果"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                # 第一次保存
                run_async(store.save(result))

                # 修改并再次保存
                result.status = "completed"
                result.summary.duplicate_groups = 999
                run_async(store.save(result))

                # 加载验证
                loaded = run_async(store.load(result.task_id))
                assert loaded is not None
                assert loaded.status == "completed"
                assert loaded.summary.duplicate_groups == 999
            finally:
                store.close()


# ============================================================================
# Property 45: 历史记录自动清理
# ============================================================================


class TestProperty45HistoryAutoCleanup:
    """Property 45: 历史记录自动清理

    Validates: Requirement 19.6
    """

    def test_cleanup_old_records(self):
        """测试清理旧记录

        **Validates: Requirement 19.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path, retention_days=30)

            try:
                # 创建旧记录（31 天前）
                old_result = ScanResult(
                    task_id=str(uuid.uuid4()),
                    scan_time=(datetime.now() - timedelta(days=31)).isoformat(),
                    options=ScanOptions(),
                    summary=ScanSummary(duplicate_groups=5),
                    groups=[],
                    status="completed",
                )
                run_async(store.save(old_result))

                # 创建新记录（今天）
                new_result = ScanResult(
                    task_id=str(uuid.uuid4()),
                    scan_time=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                    options=ScanOptions(),
                    summary=ScanSummary(duplicate_groups=10),
                    groups=[],
                    status="completed",
                )
                run_async(store.save(new_result))

                # 清理 30 天前的记录
                deleted = run_async(store.cleanup_old_records(30))

                # 验证旧记录被删除
                assert deleted == 1
                assert run_async(store.load(old_result.task_id)) is None

                # 验证新记录保留
                assert run_async(store.load(new_result.task_id)) is not None
            finally:
                store.close()

    def test_cleanup_with_custom_retention(self):
        """测试自定义保留天数清理

        **Validates: Requirement 19.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path, retention_days=90)

            try:
                # 创建 60 天前的记录
                result_60d = ScanResult(
                    task_id=str(uuid.uuid4()),
                    scan_time=(datetime.now() - timedelta(days=60)).isoformat(),
                    options=ScanOptions(),
                    summary=ScanSummary(),
                    groups=[],
                    status="completed",
                )
                run_async(store.save(result_60d))

                # 使用默认 90 天清理，不应删除
                deleted = run_async(store.cleanup_old_records())
                assert deleted == 0
                assert run_async(store.load(result_60d.task_id)) is not None

                # 使用 30 天清理，应该删除
                deleted = run_async(store.cleanup_old_records(30))
                assert deleted == 1
                assert run_async(store.load(result_60d.task_id)) is None
            finally:
                store.close()

    def test_cleanup_empty_database(self):
        """测试清理空数据库"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                deleted = run_async(store.cleanup_old_records())
                assert deleted == 0
            finally:
                store.close()


# ============================================================================
# 额外测试：列表和删除操作
# ============================================================================


class TestScanStoreListAndDelete:
    """测试列表和删除操作"""

    def test_list_history_pagination(self):
        """测试历史记录分页"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                # 创建 5 条记录
                for i in range(5):
                    result = ScanResult(
                        task_id=str(uuid.uuid4()),
                        scan_time=(datetime.now() - timedelta(hours=i)).isoformat(),
                        options=ScanOptions(),
                        summary=ScanSummary(duplicate_groups=i),
                        groups=[],
                        status="completed",
                    )
                    run_async(store.save(result))

                # 第一页
                entries, total = run_async(store.list_history(page=1, page_size=2))
                assert total == 5
                assert len(entries) == 2

                # 第二页
                entries, total = run_async(store.list_history(page=2, page_size=2))
                assert total == 5
                assert len(entries) == 2

                # 第三页
                entries, total = run_async(store.list_history(page=3, page_size=2))
                assert total == 5
                assert len(entries) == 1
            finally:
                store.close()

    def test_list_history_filter_by_status(self):
        """测试按状态筛选历史记录"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                # 创建不同状态的记录
                for status in ["completed", "completed", "failed", "cancelled"]:
                    result = ScanResult(
                        task_id=str(uuid.uuid4()),
                        scan_time=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                        options=ScanOptions(),
                        summary=ScanSummary(),
                        groups=[],
                        status=status,
                    )
                    run_async(store.save(result))

                # 筛选 completed
                entries, total = run_async(store.list_history(status="completed"))
                assert total == 2
                assert all(e.status == "completed" for e in entries)

                # 筛选 failed
                entries, total = run_async(store.list_history(status="failed"))
                assert total == 1
            finally:
                store.close()

    def test_list_history_orders_iso_offsets_by_utc_instant(self):
        """历史列表应按真实 UTC instant 倒序，而不是按 ISO 字符串字面排序"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                older = ScanResult(
                    task_id="older-positive-offset",
                    scan_time="2026-05-17T13:30:00+14:00",
                    options=ScanOptions(),
                    summary=ScanSummary(),
                    groups=[],
                    status="completed",
                )
                newer = ScanResult(
                    task_id="newer-negative-offset",
                    scan_time="2026-05-16T23:30:00-01:00",
                    options=ScanOptions(),
                    summary=ScanSummary(),
                    groups=[],
                    status="completed",
                )
                run_async(store.save(older))
                run_async(store.save(newer))

                entries, total = run_async(store.list_history(page=1, page_size=2))

                assert total == 2
                assert [entry.task_id for entry in entries] == [
                    "newer-negative-offset",
                    "older-positive-offset",
                ]
            finally:
                store.close()

    def test_delete_record(self):
        """测试删除记录"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                # 创建记录
                result = ScanResult(
                    task_id=str(uuid.uuid4()),
                    scan_time=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                    options=ScanOptions(),
                    summary=ScanSummary(),
                    groups=[],
                    status="completed",
                )
                run_async(store.save(result))

                # 验证存在
                assert run_async(store.exists(result.task_id))

                # 删除
                deleted = run_async(store.delete(result.task_id))
                assert deleted is True

                # 验证不存在
                assert not run_async(store.exists(result.task_id))

                # 再次删除返回 False
                deleted = run_async(store.delete(result.task_id))
                assert deleted is False
            finally:
                store.close()

    def test_get_stats(self):
        """测试获取统计信息"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "scan_history.db")
            store = ScanStore(db_path)

            try:
                # 创建记录
                for i, status in enumerate(["completed", "completed", "failed"]):
                    result = ScanResult(
                        task_id=str(uuid.uuid4()),
                        scan_time=(datetime.now() - timedelta(hours=i)).isoformat(),
                        options=ScanOptions(),
                        summary=ScanSummary(reclaimable_size=1000 * (i + 1)),
                        groups=[],
                        status=status,
                    )
                    run_async(store.save(result))

                # 获取统计
                stats = run_async(store.get_stats())

                assert stats["total"] == 3
                assert stats["by_status"]["completed"] == 2
                assert stats["by_status"]["failed"] == 1
                assert stats["latest"] is not None
                assert stats["total_reclaimable_size"] == 3000  # 1000 + 2000
            finally:
                store.close()

    def test_history_entry_conversion(self):
        """测试 ScanResult 转换为 ScanHistoryEntry"""
        result = ScanResult(
            task_id="test-task-id",
            scan_time=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            options=ScanOptions(target="115", video_only=True),
            summary=ScanSummary(duplicate_groups=10, duplicate_files=25),
            groups=[],
            status="completed",
            error_message="",
        )

        entry = result.to_history_entry()

        assert entry.task_id == result.task_id
        assert entry.scan_time == result.scan_time
        assert entry.options.target == result.options.target
        assert entry.summary.duplicate_groups == result.summary.duplicate_groups
        assert entry.status == result.status
