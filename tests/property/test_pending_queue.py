"""待确认队列属性测试

测试待确认队列的添加、查询、确认、拒绝和批量操作功能。

Validates: Requirements 20.2, 20.3, 20.4, 20.5, 20.6
"""

from __future__ import annotations

import tempfile
import uuid
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import services.dedup.stores.pending_queue as pending_queue_module
from core.db.pool_manager import remove_async_pool
from services.dedup.models.media import MediaFile
from services.dedup.models.pending import PendingItem
from services.dedup.stores.pending_queue import PendingQueue

# 本文件所有测试统一跑在 pytest-asyncio 提供的单一 event loop 上，
# 避免 asyncio.Lock/aiosqlite 连接跨 loop 使用导致的卡死/变慢。
pytestmark = pytest.mark.asyncio

# ============================================================================
# 测试辅助
# ============================================================================


async def cleanup_queue(queue: PendingQueue, db_path: str) -> None:
    """best-effort 资源清理。

    PendingQueue 通过全局 async pool 租用连接；property tests 会频繁生成新的 db_path。
    如果不归还连接并移除 pool，会导致连接池/文件句柄越堆越多，最终让测试变慢甚至卡住。
    """
    try:
        await queue.close()
    finally:
        try:
            await remove_async_pool(db_path, close=True)
        except Exception as exc:
            warnings.warn(f"cleanup_queue failed: {exc}", RuntimeWarning, stacklevel=2)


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


# 生成待确认条目
@st.composite
def pending_item_strategy(draw):
    new_file = draw(simple_media_file_strategy())
    existing_files = draw(st.lists(simple_media_file_strategy(), min_size=1, max_size=3))

    return PendingItem(
        item_id=draw(st.uuids().map(str)),
        new_file=new_file,
        existing_files=existing_files,
        match_type=draw(st.sampled_from(["sha1", "media_id", "similarity"])),
        similarity_score=draw(st.floats(min_value=0, max_value=1)),
        status="pending",
        created_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    )


# ============================================================================
# Property 46: 待确认队列完整性
# ============================================================================


class TestProperty46PendingQueueCompleteness:
    """Property 46: 待确认队列完整性

    Validates: Requirement 20.2
    """

    @given(item=pending_item_strategy())
    @settings(max_examples=50, deadline=None)
    async def test_add_and_get_roundtrip(self, item: PendingItem):
        """测试添加和获取待确认条目往返

        **Validates: Requirement 20.2**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加
                await queue.add(item)

                # 获取
                loaded = await queue.get(item.item_id)

                # 验证
                assert loaded is not None
                assert loaded.item_id == item.item_id
                assert loaded.new_file.file_id == item.new_file.file_id
                assert loaded.new_file.path == item.new_file.path
                assert loaded.match_type == item.match_type
                assert loaded.status == "pending"
                assert len(loaded.existing_files) == len(item.existing_files)
            finally:
                await cleanup_queue(queue, db_path)

    @given(items=st.lists(pending_item_strategy(), min_size=1, max_size=5))
    @settings(max_examples=30, deadline=None)
    async def test_list_pending_returns_all(self, items: List[PendingItem]):
        """测试列表返回所有待确认条目

        **Validates: Requirement 20.3**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加所有条目
                for item in items:
                    await queue.add(item)

                # 获取列表
                result, total = await queue.list_pending(page_size=100)

                # 验证
                assert total == len(items)
                assert len(result) == len(items)

                # 验证所有条目都在列表中
                item_ids = {item.item_id for item in items}
                result_ids = {r.item_id for r in result}
                assert item_ids == result_ids
            finally:
                await cleanup_queue(queue, db_path)

    async def test_get_nonexistent_returns_none(self):
        """测试获取不存在的条目返回 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                result = await queue.get("nonexistent-id")
                assert result is None
            finally:
                await cleanup_queue(queue, db_path)


# ============================================================================
# Property 47: 待确认操作结果正确性
# ============================================================================


class TestProperty47PendingOperationCorrectness:
    """Property 47: 待确认操作结果正确性

    Validates: Requirements 20.4, 20.5
    """

    @given(item=pending_item_strategy())
    @settings(max_examples=30, deadline=None)
    async def test_approve_changes_status(self, item: PendingItem):
        """测试确认操作更改状态

        **Validates: Requirement 20.4**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加
                await queue.add(item)

                # 确认
                result = await queue.approve(item.item_id, "keep_new")

                # 验证
                assert result is not None
                assert result.status == "approved"
                assert result.resolved_action == "keep_new"
                assert result.resolved_at != ""

                # 再次获取验证持久化
                loaded = await queue.get(item.item_id)
                assert loaded.status == "approved"
            finally:
                await cleanup_queue(queue, db_path)

    @given(item=pending_item_strategy())
    @settings(max_examples=30, deadline=None)
    async def test_reject_changes_status(self, item: PendingItem):
        """测试拒绝操作更改状态

        **Validates: Requirement 20.5**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加
                await queue.add(item)

                # 拒绝
                result = await queue.reject(item.item_id, add_to_whitelist=False)

                # 验证
                assert result is not None
                assert result.status == "rejected"
                assert result.resolved_action == "reject"
                assert result.resolved_at != ""

                # 再次获取验证持久化
                loaded = await queue.get(item.item_id)
                assert loaded.status == "rejected"
            finally:
                await cleanup_queue(queue, db_path)

    async def test_approve_nonexistent_returns_none(self):
        """测试确认不存在的条目返回 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                result = await queue.approve("nonexistent-id", "keep_new")
                assert result is None
            finally:
                await cleanup_queue(queue, db_path)

    async def test_reject_nonexistent_returns_none(self):
        """测试拒绝不存在的条目返回 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                result = await queue.reject("nonexistent-id")
                assert result is None
            finally:
                await cleanup_queue(queue, db_path)

    @given(item=pending_item_strategy())
    @settings(max_examples=20, deadline=None)
    async def test_cannot_approve_already_approved(self, item: PendingItem):
        """测试无法重复确认"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加并确认
                await queue.add(item)
                await queue.approve(item.item_id, "keep_new")

                # 再次确认应返回 None
                result = await queue.approve(item.item_id, "keep_old")
                assert result is None
            finally:
                await cleanup_queue(queue, db_path)


# ============================================================================
# Property 48: 批量操作原子性
# ============================================================================


class TestProperty48BatchOperationAtomicity:
    """Property 48: 批量操作原子性

    Validates: Requirement 20.6
    """

    @given(items=st.lists(pending_item_strategy(), min_size=2, max_size=5))
    @settings(max_examples=30, deadline=None)
    async def test_batch_approve_all_success(self, items: List[PendingItem]):
        """测试批量确认全部成功

        **Validates: Requirement 20.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加所有条目
                for item in items:
                    await queue.add(item)

                # 批量确认
                item_ids = [item.item_id for item in items]
                result = await queue.batch_approve(item_ids, "keep_new")

                # 验证结果
                assert result["total"] == len(items)
                assert result["success_count"] == len(items)
                assert result["failed_count"] == 0
                assert result["failed_ids"] == []

                # 验证所有条目状态
                for item in items:
                    loaded = await queue.get(item.item_id)
                    assert loaded.status == "approved"
            finally:
                await cleanup_queue(queue, db_path)

    @given(items=st.lists(pending_item_strategy(), min_size=2, max_size=5))
    @settings(max_examples=30, deadline=None)
    async def test_batch_reject_all_success(self, items: List[PendingItem]):
        """测试批量拒绝全部成功

        **Validates: Requirement 20.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加所有条目
                for item in items:
                    await queue.add(item)

                # 批量拒绝
                item_ids = [item.item_id for item in items]
                result = await queue.batch_reject(item_ids)

                # 验证结果
                assert result["total"] == len(items)
                assert result["success_count"] == len(items)
                assert result["failed_count"] == 0

                # 验证所有条目状态
                for item in items:
                    loaded = await queue.get(item.item_id)
                    assert loaded.status == "rejected"
            finally:
                await cleanup_queue(queue, db_path)

    async def test_batch_approve_partial_failure(self):
        """测试批量确认部分失败"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加一个条目
                item = PendingItem(
                    item_id=str(uuid.uuid4()),
                    new_file=MediaFile(
                        file_id="f1",
                        path="/test.mkv",
                        name="test.mkv",
                        size=1000,
                    ),
                    existing_files=[],
                )
                await queue.add(item)

                # 批量确认（包含不存在的 ID）
                item_ids = [item.item_id, "nonexistent-id"]
                result = await queue.batch_approve(item_ids, "keep_new")

                # 验证结果
                assert result["total"] == 2
                assert result["success_count"] == 1
                assert result["failed_count"] == 1
                assert "nonexistent-id" in result["failed_ids"]
            finally:
                await cleanup_queue(queue, db_path)


# ============================================================================
# 额外测试：统计和清理
# ============================================================================


class TestPendingQueueStatsAndCleanup:
    """测试统计和清理功能"""

    async def test_get_stats(self):
        """测试获取统计信息"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加不同状态的条目
                for i in range(3):
                    item = PendingItem(
                        item_id=str(uuid.uuid4()),
                        new_file=MediaFile(
                            file_id=f"f{i}",
                            path=f"/test{i}.mkv",
                            name=f"test{i}.mkv",
                            size=1000,
                        ),
                        existing_files=[],
                        match_type="sha1" if i == 0 else "media_id",
                    )
                    await queue.add(item)

                # 确认一个
                items, _ = await queue.list_pending()
                await queue.approve(items[0].item_id, "keep_new")

                # 获取统计
                stats = await queue.get_stats()

                assert stats["total"] == 3
                assert stats["pending"] == 2
                assert stats["approved"] == 1
                assert stats["rejected"] == 0
            finally:
                await cleanup_queue(queue, db_path)

    async def test_delete_item(self):
        """测试删除条目"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加条目
                item = PendingItem(
                    item_id=str(uuid.uuid4()),
                    new_file=MediaFile(
                        file_id="f1",
                        path="/test.mkv",
                        name="test.mkv",
                        size=1000,
                    ),
                    existing_files=[],
                )
                await queue.add(item)

                # 验证存在
                assert await queue.exists(item.item_id)

                # 删除
                deleted = await queue.delete(item.item_id)
                assert deleted is True

                # 验证不存在
                assert not await queue.exists(item.item_id)

                # 再次删除返回 False
                deleted = await queue.delete(item.item_id)
                assert deleted is False
            finally:
                await cleanup_queue(queue, db_path)

    async def test_list_pagination(self):
        """测试分页"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                # 添加 5 个条目
                for i in range(5):
                    item = PendingItem(
                        item_id=str(uuid.uuid4()),
                        new_file=MediaFile(
                            file_id=f"f{i}",
                            path=f"/test{i}.mkv",
                            name=f"test{i}.mkv",
                            size=1000,
                        ),
                        existing_files=[],
                    )
                    await queue.add(item)

                # 第一页
                items, total = await queue.list_pending(page=1, page_size=2)
                assert total == 5
                assert len(items) == 2

                # 第二页
                items, total = await queue.list_pending(page=2, page_size=2)
                assert total == 5
                assert len(items) == 2

                # 第三页
                items, total = await queue.list_pending(page=3, page_size=2)
                assert total == 5
                assert len(items) == 1
            finally:
                await cleanup_queue(queue, db_path)

    async def test_list_pending_orders_by_normalized_utc_not_lexicographic_string(self):
        """待确认列表应按归一化 UTC created_at 倒序，而不是 ISO 字符串字典序。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                older_local = PendingItem(
                    item_id="older-local-plus8",
                    new_file=MediaFile(
                        file_id="f1",
                        path="/older.mkv",
                        name="older.mkv",
                        size=1000,
                    ),
                    existing_files=[],
                    created_at="2026-01-01T00:30:00+08:00",
                )
                newer_utc = PendingItem(
                    item_id="newer-utc",
                    new_file=MediaFile(
                        file_id="f2",
                        path="/newer.mkv",
                        name="newer.mkv",
                        size=1000,
                    ),
                    existing_files=[],
                    created_at="2025-12-31T17:00:00+00:00",
                )
                await queue.add(older_local)
                await queue.add(newer_utc)

                items, total = await queue.list_pending(page=1, page_size=20)

                assert total == 2
                assert [item.item_id for item in items] == ["newer-utc", "older-local-plus8"]
            finally:
                await cleanup_queue(queue, db_path)

    async def test_cleanup_resolved_uses_normalized_utc_cutoff(self, monkeypatch: pytest.MonkeyPatch):
        """已处理条目清理应按归一化 UTC resolved_at 比较，而不是 ISO 字符串字典序。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)

            try:
                older_local = PendingItem(
                    item_id="older-local-plus8",
                    new_file=MediaFile(
                        file_id="f1",
                        path="/older.mkv",
                        name="older.mkv",
                        size=1000,
                    ),
                    existing_files=[],
                    status="approved",
                    resolved_at="2026-01-01T00:30:00+08:00",
                )
                newer_utc = PendingItem(
                    item_id="newer-utc",
                    new_file=MediaFile(
                        file_id="f2",
                        path="/newer.mkv",
                        name="newer.mkv",
                        size=1000,
                    ),
                    existing_files=[],
                    status="approved",
                    resolved_at="2025-12-31T17:00:00+00:00",
                )
                await queue.add(older_local)
                await queue.add(newer_utc)

                class FixedDateTime(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        current = datetime(2025, 12, 31, 16, 45, tzinfo=timezone.utc)
                        return current if tz is not None else current.replace(tzinfo=None)

                monkeypatch.setattr(pending_queue_module, "datetime", FixedDateTime)

                deleted = await queue.cleanup_resolved(days=0)

                assert deleted == 1
                assert await queue.exists("older-local-plus8") is False
                assert await queue.exists("newer-utc") is True
            finally:
                await cleanup_queue(queue, db_path)
