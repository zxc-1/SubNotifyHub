"""待确认队列属性测试

测试待确认队列的添加、查询、确认、拒绝和批量操作功能。

Validates: Requirements 20.2, 20.3, 20.4, 20.5, 20.6
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import pytest
from hypothesis import given, settings, strategies as st

from services.dedup.stores.pending_queue import (
    PendingQueue,
    PendingQueueError,
    reset_pending_queue,
)
from services.dedup.models.pending import PendingItem
from services.dedup.models.media import MediaFile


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
    def test_add_and_get_roundtrip(self, item: PendingItem):
        """测试添加和获取待确认条目往返
        
        **Validates: Requirement 20.2**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                # 添加
                run_async(queue.add(item))
                
                # 获取
                loaded = run_async(queue.get(item.item_id))
                
                # 验证
                assert loaded is not None
                assert loaded.item_id == item.item_id
                assert loaded.new_file.file_id == item.new_file.file_id
                assert loaded.new_file.path == item.new_file.path
                assert loaded.match_type == item.match_type
                assert loaded.status == "pending"
                assert len(loaded.existing_files) == len(item.existing_files)
            finally:
                queue.close()
    
    @given(items=st.lists(pending_item_strategy(), min_size=1, max_size=5))
    @settings(max_examples=30, deadline=None)
    def test_list_pending_returns_all(self, items: List[PendingItem]):
        """测试列表返回所有待确认条目
        
        **Validates: Requirement 20.3**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                # 添加所有条目
                for item in items:
                    run_async(queue.add(item))
                
                # 获取列表
                result, total = run_async(queue.list_pending(page_size=100))
                
                # 验证
                assert total == len(items)
                assert len(result) == len(items)
                
                # 验证所有条目都在列表中
                item_ids = {item.item_id for item in items}
                result_ids = {r.item_id for r in result}
                assert item_ids == result_ids
            finally:
                queue.close()
    
    def test_get_nonexistent_returns_none(self):
        """测试获取不存在的条目返回 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                result = run_async(queue.get("nonexistent-id"))
                assert result is None
            finally:
                queue.close()


# ============================================================================
# Property 47: 待确认操作结果正确性
# ============================================================================

class TestProperty47PendingOperationCorrectness:
    """Property 47: 待确认操作结果正确性
    
    Validates: Requirements 20.4, 20.5
    """
    
    @given(item=pending_item_strategy())
    @settings(max_examples=30, deadline=None)
    def test_approve_changes_status(self, item: PendingItem):
        """测试确认操作更改状态
        
        **Validates: Requirement 20.4**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                # 添加
                run_async(queue.add(item))
                
                # 确认
                result = run_async(queue.approve(item.item_id, "keep_new"))
                
                # 验证
                assert result is not None
                assert result.status == "approved"
                assert result.resolved_action == "keep_new"
                assert result.resolved_at != ""
                
                # 再次获取验证持久化
                loaded = run_async(queue.get(item.item_id))
                assert loaded.status == "approved"
            finally:
                queue.close()
    
    @given(item=pending_item_strategy())
    @settings(max_examples=30, deadline=None)
    def test_reject_changes_status(self, item: PendingItem):
        """测试拒绝操作更改状态
        
        **Validates: Requirement 20.5**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                # 添加
                run_async(queue.add(item))
                
                # 拒绝
                result = run_async(queue.reject(item.item_id, add_to_whitelist=False))
                
                # 验证
                assert result is not None
                assert result.status == "rejected"
                assert result.resolved_action == "reject"
                assert result.resolved_at != ""
                
                # 再次获取验证持久化
                loaded = run_async(queue.get(item.item_id))
                assert loaded.status == "rejected"
            finally:
                queue.close()
    
    def test_approve_nonexistent_returns_none(self):
        """测试确认不存在的条目返回 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                result = run_async(queue.approve("nonexistent-id", "keep_new"))
                assert result is None
            finally:
                queue.close()
    
    def test_reject_nonexistent_returns_none(self):
        """测试拒绝不存在的条目返回 None"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                result = run_async(queue.reject("nonexistent-id"))
                assert result is None
            finally:
                queue.close()
    
    @given(item=pending_item_strategy())
    @settings(max_examples=20, deadline=None)
    def test_cannot_approve_already_approved(self, item: PendingItem):
        """测试无法重复确认"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                # 添加并确认
                run_async(queue.add(item))
                run_async(queue.approve(item.item_id, "keep_new"))
                
                # 再次确认应返回 None
                result = run_async(queue.approve(item.item_id, "keep_old"))
                assert result is None
            finally:
                queue.close()


# ============================================================================
# Property 48: 批量操作原子性
# ============================================================================

class TestProperty48BatchOperationAtomicity:
    """Property 48: 批量操作原子性
    
    Validates: Requirement 20.6
    """
    
    @given(items=st.lists(pending_item_strategy(), min_size=2, max_size=5))
    @settings(max_examples=30, deadline=None)
    def test_batch_approve_all_success(self, items: List[PendingItem]):
        """测试批量确认全部成功
        
        **Validates: Requirement 20.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                # 添加所有条目
                for item in items:
                    run_async(queue.add(item))
                
                # 批量确认
                item_ids = [item.item_id for item in items]
                result = run_async(queue.batch_approve(item_ids, "keep_new"))
                
                # 验证结果
                assert result["total"] == len(items)
                assert result["success_count"] == len(items)
                assert result["failed_count"] == 0
                assert result["failed_ids"] == []
                
                # 验证所有条目状态
                for item in items:
                    loaded = run_async(queue.get(item.item_id))
                    assert loaded.status == "approved"
            finally:
                queue.close()
    
    @given(items=st.lists(pending_item_strategy(), min_size=2, max_size=5))
    @settings(max_examples=30, deadline=None)
    def test_batch_reject_all_success(self, items: List[PendingItem]):
        """测试批量拒绝全部成功
        
        **Validates: Requirement 20.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "pending.db")
            queue = PendingQueue(db_path)
            
            try:
                # 添加所有条目
                for item in items:
                    run_async(queue.add(item))
                
                # 批量拒绝
                item_ids = [item.item_id for item in items]
                result = run_async(queue.batch_reject(item_ids))
                
                # 验证结果
                assert result["total"] == len(items)
                assert result["success_count"] == len(items)
                assert result["failed_count"] == 0
                
                # 验证所有条目状态
                for item in items:
                    loaded = run_async(queue.get(item.item_id))
                    assert loaded.status == "rejected"
            finally:
                queue.close()
    
    def test_batch_approve_partial_failure(self):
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
                run_async(queue.add(item))
                
                # 批量确认（包含不存在的 ID）
                item_ids = [item.item_id, "nonexistent-id"]
                result = run_async(queue.batch_approve(item_ids, "keep_new"))
                
                # 验证结果
                assert result["total"] == 2
                assert result["success_count"] == 1
                assert result["failed_count"] == 1
                assert "nonexistent-id" in result["failed_ids"]
            finally:
                queue.close()


# ============================================================================
# 额外测试：统计和清理
# ============================================================================

class TestPendingQueueStatsAndCleanup:
    """测试统计和清理功能"""
    
    def test_get_stats(self):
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
                    run_async(queue.add(item))
                
                # 确认一个
                items, _ = run_async(queue.list_pending())
                run_async(queue.approve(items[0].item_id, "keep_new"))
                
                # 获取统计
                stats = run_async(queue.get_stats())
                
                assert stats["total"] == 3
                assert stats["pending"] == 2
                assert stats["approved"] == 1
                assert stats["rejected"] == 0
            finally:
                queue.close()
    
    def test_delete_item(self):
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
                run_async(queue.add(item))
                
                # 验证存在
                assert run_async(queue.exists(item.item_id))
                
                # 删除
                deleted = run_async(queue.delete(item.item_id))
                assert deleted is True
                
                # 验证不存在
                assert not run_async(queue.exists(item.item_id))
                
                # 再次删除返回 False
                deleted = run_async(queue.delete(item.item_id))
                assert deleted is False
            finally:
                queue.close()
    
    def test_list_pagination(self):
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
                    run_async(queue.add(item))
                
                # 第一页
                items, total = run_async(queue.list_pending(page=1, page_size=2))
                assert total == 5
                assert len(items) == 2
                
                # 第二页
                items, total = run_async(queue.list_pending(page=2, page_size=2))
                assert total == 5
                assert len(items) == 2
                
                # 第三页
                items, total = run_async(queue.list_pending(page=3, page_size=2))
                assert total == 5
                assert len(items) == 1
            finally:
                queue.close()
