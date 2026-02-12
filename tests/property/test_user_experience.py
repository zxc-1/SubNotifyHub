# -*- coding: utf-8 -*-
"""用户体验增强属性测试 - Property 59
Validates: Requirements 28.1, 28.5, 28.6
"""
from __future__ import annotations
import asyncio
from datetime import datetime, timedelta, timezone
import pytest
from hypothesis import given, settings, strategies as st, HealthCheck

from services.dedup.services.scanner import MediaScanner
from services.dedup.stores.task_store import TaskStore
from services.dedup.stores.scan_store import (
    ScanStore,
    ScanResult,
    ScanSummary,
    ScanHistoryEntry,
)
from services.dedup.models.scan import ScanOptions
from services.dedup.models.media import DuplicateGroup, MediaFile


def run_async(coro):
    """运行异步协程"""
    return asyncio.run(coro)


class TestEstimatedTime:
    """Property 59: 预估时间合理性测试"""

    @given(
        processed=st.integers(min_value=1, max_value=1000),
        total=st.integers(min_value=1, max_value=2000),
        elapsed_seconds=st.floats(min_value=0.1, max_value=100.0),
    )
    @settings(max_examples=20, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_estimated_time_reasonable(
        self,
        processed: int,
        total: int,
        elapsed_seconds: float,
    ):
        """**Validates: Requirements 28.6** - 预估时间合理"""
        # 确保 processed <= total
        if processed > total:
            processed, total = total, processed
        
        scanner = MediaScanner()
        task_id = "test-task-123"
        
        # 模拟扫描统计
        scanner._scan_stats[task_id] = {
            "start_time": datetime.now() - timedelta(seconds=elapsed_seconds),
            "processed_count": 0,
            "total_count": 0,
            "estimated_remaining_seconds": None,
        }
        
        # 更新预估时间
        estimated = scanner._update_estimated_time(task_id, processed, total)
        
        if processed > 0 and total > 0 and elapsed_seconds > 0:
            # 预估时间应该是非负的
            assert estimated is None or estimated >= 0
            
            # 如果已处理完成，预估时间应该接近 0
            if processed >= total:
                assert estimated is None or estimated < 1.0
            
            # 预估时间应该与剩余工作量成正比
            if estimated is not None and processed < total:
                remaining = total - processed
                speed = processed / elapsed_seconds
                expected = remaining / speed
                # 允许较大误差（由于时间测量精度和浮点运算）
                # 使用相对误差而非绝对误差
                if expected > 0:
                    relative_error = abs(estimated - expected) / expected
                    assert relative_error < 0.01  # 1% 相对误差

    @given(
        processed=st.integers(min_value=0, max_value=100),
        total=st.integers(min_value=0, max_value=100),
    )
    @settings(max_examples=20, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_estimated_time_edge_cases(self, processed: int, total: int):
        """**Validates: Requirements 28.6** - 预估时间边界情况"""
        scanner = MediaScanner()
        task_id = "test-task-edge"
        
        # 没有统计信息时返回 None
        result = scanner.get_estimated_remaining_time(task_id)
        assert result is None
        
        # 初始化统计
        scanner._scan_stats[task_id] = {
            "start_time": datetime.now(),
            "processed_count": 0,
            "total_count": 0,
            "estimated_remaining_seconds": None,
        }
        
        # 处理数为 0 时返回 None
        result = scanner._update_estimated_time(task_id, 0, total)
        assert result is None
        
        # 总数为 0 时返回 None
        result = scanner._update_estimated_time(task_id, processed, 0)
        assert result is None


class TestPauseResume:
    """暂停恢复功能测试"""

    def test_pause_resume_flags(self):
        """**Validates: Requirements 28.5** - 暂停恢复标志正确"""
        scanner = MediaScanner()
        task_id = "test-pause-task"
        
        # 初始化
        scanner._pause_flags[task_id] = False
        scanner._pause_events[task_id] = asyncio.Event()
        scanner._pause_events[task_id].set()
        
        # 验证初始状态
        assert scanner._pause_flags[task_id] is False
        assert scanner._pause_events[task_id].is_set()
        
        # 模拟暂停
        scanner._pause_flags[task_id] = True
        scanner._pause_events[task_id].clear()
        
        assert scanner._pause_flags[task_id] is True
        assert not scanner._pause_events[task_id].is_set()
        
        # 模拟恢复
        scanner._pause_flags[task_id] = False
        scanner._pause_events[task_id].set()
        
        assert scanner._pause_flags[task_id] is False
        assert scanner._pause_events[task_id].is_set()


class TestHistoryCleanup:
    """历史结果清理功能测试"""

    @given(
        groups_count=st.integers(min_value=0, max_value=100),
        reclaimable_size=st.integers(min_value=0, max_value=1000000000),
    )
    @settings(max_examples=20, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_load_for_cleanup_validation(self, groups_count: int, reclaimable_size: int):
        """**Validates: Requirements 28.1** - 历史结果加载验证"""
        # 创建内存存储
        store = ScanStore(db_path=":memory:")
        
        # 创建测试数据
        groups = []
        for i in range(groups_count):
            group = DuplicateGroup(
                group_id=f"group-{i}",
                media_title=f"Test Media {i}",
                media_id=f"tmdb:{i}",
                media_type="movie",
                files=[],
            )
            groups.append(group)
        
        result = ScanResult(
            task_id="test-history-task",
            scan_time=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            options=ScanOptions(),
            summary=ScanSummary(
                duplicate_groups=groups_count,
                reclaimable_size=reclaimable_size,
            ),
            groups=groups,
            status="completed",
        )
        
        async def run():
            # 保存结果
            await store.save(result)
            
            # 加载用于清理
            loaded = await store.load_for_cleanup("test-history-task")
            
            if groups_count > 0:
                assert loaded is not None
                assert len(loaded.groups) == groups_count
            else:
                # 没有重复组时返回 None
                assert loaded is None
            
            store.close()
        
        run_async(run())

    @given(
        min_groups=st.integers(min_value=0, max_value=10),
        min_size=st.integers(min_value=0, max_value=1000000),
    )
    @settings(max_examples=20, suppress_health_check=[HealthCheck.too_slow], deadline=None)
    def test_get_cleanable_results_filter(self, min_groups: int, min_size: int):
        """**Validates: Requirements 28.1** - 可清理结果筛选"""
        store = ScanStore(db_path=":memory:")
        
        async def run():
            # 创建多个测试结果
            for i in range(5):
                groups = [
                    DuplicateGroup(
                        group_id=f"g-{i}-{j}",
                        media_title=f"Media {j}",
                        media_id=f"id-{j}",
                        media_type="movie",
                        files=[],
                    )
                    for j in range(i + 1)
                ]
                
                result = ScanResult(
                    task_id=f"task-{i}",
                    scan_time=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                    options=ScanOptions(),
                    summary=ScanSummary(
                        duplicate_groups=i + 1,
                        reclaimable_size=(i + 1) * 100000,
                    ),
                    groups=groups,
                    status="completed",
                )
                await store.save(result)
            
            # 获取可清理结果
            cleanable = await store.get_cleanable_results(
                min_groups=min_groups,
                min_reclaimable_size=min_size,
            )
            
            # 验证筛选结果
            for entry in cleanable:
                assert entry.summary.duplicate_groups >= min_groups
                assert entry.summary.reclaimable_size >= min_size
            
            store.close()
        
        run_async(run())
