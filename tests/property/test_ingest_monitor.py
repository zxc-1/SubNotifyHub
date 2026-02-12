"""属性测试 - 入库监控服务

Property 21: 监控配置响应完整性
Property 22: 监控日志响应格式
Validates: Requirements 5.6, 5.8
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Dict, Any

import pytest
from hypothesis import given, strategies as st, settings

from services.dedup.models import (
    MediaFile,
    MonitorConfig,
    MonitorLog,
    DuplicateMatch,
)
from services.dedup.services.ingest_monitor import IngestMonitor, get_ingest_monitor


# ============================================================================
# Helpers
# ============================================================================

def make_media_file(
    path: str = "/test/file.mkv",
    name: str = "file.mkv",
    size: int = 1024 * 1024 * 100,
    media_id: str = None,
) -> MediaFile:
    """创建测试用媒体文件"""
    return MediaFile(
        file_id=str(uuid.uuid4()),
        path=path,
        name=name,
        size=size,
        media_id=media_id,
    )


def make_emby_event(
    path: str = "/movies/test.mkv",
    name: str = "Test Movie",
    tmdb_id: str = None,
) -> Dict[str, Any]:
    """创建模拟的 Emby webhook 事件"""
    return {
        "Event": "library.new",
        "Item": {
            "Id": str(uuid.uuid4()),
            "Path": path,
            "Name": name,
            "Size": 1024 * 1024 * 100,
            "ProviderIds": {
                "Tmdb": tmdb_id,
            } if tmdb_id else {},
        },
    }


# ============================================================================
# Property 21: 监控配置响应完整性
# ============================================================================

class TestMonitorConfigCompleteness:
    """监控配置响应完整性测试"""
    
    def test_config_has_all_fields(self):
        """
        **Validates: Requirements 5.6**
        
        Property 21: 监控配置应包含所有必要字段
        """
        async def _test():
            monitor = IngestMonitor()
            
            config = await monitor.get_config()
            
            assert isinstance(config, MonitorConfig)
            assert hasattr(config, "enabled")
            assert hasattr(config, "strategy")
            assert hasattr(config, "score_threshold")
        
        asyncio.run(_test())
    
    def test_config_default_values(self):
        """默认配置值正确"""
        async def _test():
            monitor = IngestMonitor()
            
            config = await monitor.get_config()
            
            assert config.enabled is False
            assert config.strategy == "notify"
            assert config.score_threshold == 0.8
        
        asyncio.run(_test())
    
    def test_config_update_persistence(self):
        """配置更新应生效"""
        async def _test():
            monitor = IngestMonitor()
            
            new_config = MonitorConfig(
                enabled=True,
                strategy="merge",
                score_threshold=0.9,
            )
            await monitor.update_config(new_config)
            
            config = await monitor.get_config()
            
            assert config.enabled is True
            assert config.strategy == "merge"
            assert config.score_threshold == 0.9
        
        asyncio.run(_test())
    
    @given(st.booleans())
    @settings(max_examples=10)
    def test_config_enabled_toggle(self, enabled: bool):
        """启用/禁用配置应正确切换"""
        async def _test():
            monitor = IngestMonitor()
            
            config = MonitorConfig(enabled=enabled)
            await monitor.update_config(config)
            
            result = await monitor.get_config()
            assert result.enabled == enabled
        
        asyncio.run(_test())
    
    @given(st.sampled_from(["notify", "merge", "keep_best", "pending"]))
    @settings(max_examples=10)
    def test_config_strategy_options(self, strategy: str):
        """策略选项应正确保存"""
        async def _test():
            monitor = IngestMonitor()
            
            config = MonitorConfig(strategy=strategy)
            await monitor.update_config(config)
            
            result = await monitor.get_config()
            assert result.strategy == strategy
        
        asyncio.run(_test())


# ============================================================================
# Property 22: 监控日志响应格式
# ============================================================================

class TestMonitorLogFormat:
    """监控日志响应格式测试"""
    
    def test_logs_has_all_fields(self):
        """
        **Validates: Requirements 5.8**
        
        Property 22: 监控日志应包含所有必要字段
        """
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            
            # 添加已知文件
            existing = make_media_file(
                path="/movies/existing.mkv",
                name="existing.mkv",
                media_id="SSIS-123",
            )
            monitor.add_known_file(existing)
            
            # 触发重复检测
            event = make_emby_event(
                path="/movies/new.mkv",
                name="SSIS-123.mkv",
            )
            await monitor.on_media_added(event)
            
            logs = await monitor.get_logs()
            
            assert len(logs) > 0
            log = logs[0]
            assert isinstance(log, MonitorLog)
            assert hasattr(log, "log_id")
            assert hasattr(log, "timestamp")
            assert hasattr(log, "file_path")
            assert hasattr(log, "file_name")
            assert hasattr(log, "result")
        
        asyncio.run(_test())
    
    def test_logs_empty_by_default(self):
        """默认日志为空"""
        async def _test():
            monitor = IngestMonitor()
            
            logs = await monitor.get_logs()
            
            assert len(logs) == 0
        
        asyncio.run(_test())
    
    def test_logs_limit(self):
        """日志数量限制应生效"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            
            # 添加多个日志
            for i in range(10):
                existing = make_media_file(
                    path=f"/movies/existing{i}.mkv",
                    name=f"existing{i}.mkv",
                    media_id=f"SSIS-{100+i}",
                )
                monitor.add_known_file(existing)
                
                event = make_emby_event(
                    path=f"/movies/new{i}.mkv",
                    name=f"SSIS-{100+i}.mkv",
                )
                await monitor.on_media_added(event)
            
            logs = await monitor.get_logs(limit=5)
            
            assert len(logs) <= 5
        
        asyncio.run(_test())
    
    def test_logs_sorted_by_time(self):
        """日志应按时间倒序排序"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            
            # 添加多个日志
            for i in range(3):
                existing = make_media_file(
                    path=f"/movies/existing{i}.mkv",
                    name=f"existing{i}.mkv",
                    media_id=f"ABC-{100+i}",
                )
                monitor.add_known_file(existing)
                
                event = make_emby_event(
                    path=f"/movies/new{i}.mkv",
                    name=f"ABC-{100+i}.mkv",
                )
                await monitor.on_media_added(event)
            
            logs = await monitor.get_logs()
            
            # 验证按时间倒序
            for i in range(len(logs) - 1):
                assert logs[i].timestamp >= logs[i + 1].timestamp
        
        asyncio.run(_test())


# ============================================================================
# 重复检测测试
# ============================================================================

class TestDuplicateDetection:
    """重复检测功能测试"""
    
    def test_no_duplicate_for_new_file(self):
        """新文件不应被标记为重复"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            
            event = make_emby_event(
                path="/movies/new.mkv",
                name="SSIS-999.mkv",
            )
            
            match = await monitor.on_media_added(event)
            
            # 第一个文件不应有重复
            assert match is None
        
        asyncio.run(_test())
    
    def test_duplicate_detected_for_same_media_id(self):
        """相同媒体标识应被检测为重复"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            
            # 添加已知文件
            existing = make_media_file(
                path="/movies/existing.mkv",
                name="existing.mkv",
                media_id="SSIS-123",
            )
            monitor.add_known_file(existing)
            
            # 添加重复文件
            event = make_emby_event(
                path="/movies/new.mkv",
                name="SSIS-123.mkv",
            )
            
            match = await monitor.on_media_added(event)
            
            assert match is not None
            assert isinstance(match, DuplicateMatch)
            assert match.existing_file.media_id == "SSIS-123"
        
        asyncio.run(_test())
    
    def test_disabled_monitor_skips_detection(self):
        """禁用监控时应跳过检测"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = False
            
            # 添加已知文件
            existing = make_media_file(
                path="/movies/existing.mkv",
                name="existing.mkv",
                media_id="SSIS-123",
            )
            monitor.add_known_file(existing)
            
            event = make_emby_event(
                path="/movies/new.mkv",
                name="SSIS-123.mkv",
            )
            
            match = await monitor.on_media_added(event)
            
            # 禁用时不检测
            assert match is None
        
        asyncio.run(_test())
    
    def test_check_duplicate_method(self):
        """check_duplicate 方法应正确工作"""
        async def _test():
            monitor = IngestMonitor()
            
            # 添加已知文件
            existing = make_media_file(
                path="/movies/existing.mkv",
                name="existing.mkv",
                media_id="ABC-456",
            )
            monitor.add_known_file(existing)
            
            # 检查重复
            match = await monitor.check_duplicate(
                path="/movies/new.mkv",
                name="ABC-456.mkv",
            )
            
            assert match is not None
            assert match.existing_file.media_id == "ABC-456"
        
        asyncio.run(_test())


# ============================================================================
# 策略处理测试
# ============================================================================

class TestStrategyProcessing:
    """策略处理测试"""
    
    def test_notify_strategy_logs_detection(self):
        """notify 策略应记录检测"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            monitor._config.strategy = "notify"
            
            existing = make_media_file(
                path="/movies/existing.mkv",
                name="existing.mkv",
                media_id="TEST-001",
            )
            monitor.add_known_file(existing)
            
            event = make_emby_event(
                path="/movies/new.mkv",
                name="TEST-001.mkv",
            )
            await monitor.on_media_added(event)
            
            logs = await monitor.get_logs()
            assert len(logs) == 1
            assert logs[0].result == "detected"
        
        asyncio.run(_test())
    
    def test_pending_strategy_marks_pending(self):
        """pending 策略应标记为待确认"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            monitor._config.strategy = "pending"
            
            existing = make_media_file(
                path="/movies/existing.mkv",
                name="existing.mkv",
                media_id="TEST-002",
            )
            monitor.add_known_file(existing)
            
            event = make_emby_event(
                path="/movies/new.mkv",
                name="TEST-002.mkv",
            )
            await monitor.on_media_added(event)
            
            logs = await monitor.get_logs()
            assert len(logs) == 1
            assert logs[0].result == "pending"
        
        asyncio.run(_test())


# ============================================================================
# 媒体标识提取测试
# ============================================================================

class TestMediaIdExtraction:
    """媒体标识提取测试"""
    
    def test_extract_standard_code(self):
        """应正确提取标准番号"""
        monitor = IngestMonitor()
        
        test_cases = [
            ("SSIS-123.mkv", "SSIS-123"),
            ("ABC-456 中字.mkv", "ABC-456"),
            ("[字幕组] MIDE-789.mkv", "MIDE-789"),
        ]
        
        for name, expected in test_cases:
            result = monitor._extract_media_id(name)
            assert result == expected, f"Failed for {name}: got {result}"
    
    def test_extract_fc2_code(self):
        """应正确提取 FC2 番号"""
        monitor = IngestMonitor()
        
        result = monitor._extract_media_id("FC2-PPV-1234567.mkv")
        assert result == "FC2-PPV-1234567"
    
    def test_extract_numeric_code(self):
        """应正确提取数字番号"""
        monitor = IngestMonitor()
        
        result = monitor._extract_media_id("123456-789.mkv")
        assert result == "123456-789"
    
    def test_no_code_returns_none(self):
        """无法提取时应返回 None"""
        monitor = IngestMonitor()
        
        result = monitor._extract_media_id("random_movie.mkv")
        assert result is None


# ============================================================================
# 全局单例测试
# ============================================================================

class TestGlobalSingleton:
    """全局单例测试"""
    
    def test_get_ingest_monitor_returns_instance(self):
        """get_ingest_monitor 应返回实例"""
        monitor1 = get_ingest_monitor()
        monitor2 = get_ingest_monitor()
        
        assert isinstance(monitor1, IngestMonitor)
        assert isinstance(monitor2, IngestMonitor)


# ============================================================================
# 辅助方法测试
# ============================================================================

class TestHelperMethods:
    """辅助方法测试"""
    
    def test_add_known_file(self):
        """add_known_file 应正确添加文件"""
        monitor = IngestMonitor()
        
        file = make_media_file(media_id="TEST-100")
        monitor.add_known_file(file)
        
        assert "TEST-100" in monitor._known_files
    
    def test_clear_known_files(self):
        """clear_known_files 应清除所有文件"""
        monitor = IngestMonitor()
        
        file = make_media_file(media_id="TEST-100")
        monitor.add_known_file(file)
        monitor.clear_known_files()
        
        assert len(monitor._known_files) == 0
    
    def test_clear_logs(self):
        """clear_logs 应清除所有日志"""
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            
            existing = make_media_file(media_id="TEST-200")
            monitor.add_known_file(existing)
            
            event = make_emby_event(name="TEST-200.mkv")
            await monitor.on_media_added(event)
            
            monitor.clear_logs()
            
            logs = await monitor.get_logs()
            assert len(logs) == 0
        
        asyncio.run(_test())

# ============================================================================
# Property 53: 监控记录操作完整性
# ============================================================================

class TestMonitorLogOperationCompleteness:
    """
    Property 53: 监控记录操作完整性
    
    **Validates: Requirements 24.5**
    
    For any 监控记录操作，应更新记录状态并生成操作日志。
    """
    
    async def _setup_monitor_with_log(self):
        monitor = IngestMonitor()
        monitor._config.enabled = True
        existing = make_media_file(
            path="/movies/existing.mkv",
            name="existing.mkv",
            media_id="SSIS-001",
        )
        monitor.add_known_file(existing)
        event = make_emby_event(
            path="/movies/new.mkv",
            name="SSIS-001.mkv",
        )
        await monitor.on_media_added(event)
        logs = await monitor.get_logs()
        assert len(logs) > 0
        log_id = logs[0].log_id
        return monitor, log_id
    
    def test_merge_versions_updates_status(self):
        async def _test():
            monitor, log_id = await self._setup_monitor_with_log()
            result = await monitor.merge_versions(log_id)
            assert result.success is True
            assert result.action == "merge"
            assert result.new_status == "merged"
            log = await monitor.get_log_by_id(log_id)
            assert log is not None
            assert log.result == "merged"
        asyncio.run(_test())
    
    def test_keep_new_updates_status(self):
        async def _test():
            monitor, log_id = await self._setup_monitor_with_log()
            result = await monitor.keep_new(log_id)
            assert result.success is True
            assert result.action == "keep_new"
            assert result.new_status == "kept_new"
            log = await monitor.get_log_by_id(log_id)
            assert log is not None
            assert log.result == "kept_new"
        asyncio.run(_test())
    
    def test_keep_old_updates_status(self):
        async def _test():
            monitor, log_id = await self._setup_monitor_with_log()
            result = await monitor.keep_old(log_id)
            assert result.success is True
            assert result.action == "keep_old"
            assert result.new_status == "kept_existing"
            log = await monitor.get_log_by_id(log_id)
            assert log is not None
            assert log.result == "kept_existing"
        asyncio.run(_test())
    
    def test_ignore_updates_status(self):
        async def _test():
            monitor, log_id = await self._setup_monitor_with_log()
            result = await monitor.ignore_log(log_id)
            assert result.success is True
            assert result.action == "ignore"
            assert result.new_status == "ignored"
            log = await monitor.get_log_by_id(log_id)
            assert log is not None
            assert log.result == "ignored"
        asyncio.run(_test())
    
    def test_operation_on_nonexistent_log_fails(self):
        async def _test():
            monitor = IngestMonitor()
            fake_log_id = "nonexistent-log-id"
            merge_result = await monitor.merge_versions(fake_log_id)
            assert merge_result.success is False
            keep_new_result = await monitor.keep_new(fake_log_id)
            assert keep_new_result.success is False
            keep_old_result = await monitor.keep_old(fake_log_id)
            assert keep_old_result.success is False
            ignore_result = await monitor.ignore_log(fake_log_id)
            assert ignore_result.success is False
        asyncio.run(_test())
    
    def test_batch_process_logs_success(self):
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            for i in range(3):
                existing = make_media_file(
                    path=f"/movies/existing{i}.mkv",
                    name=f"existing{i}.mkv",
                    media_id=f"BATCH-{100+i}",
                )
                monitor.add_known_file(existing)
                event = make_emby_event(
                    path=f"/movies/new{i}.mkv",
                    name=f"BATCH-{100+i}.mkv",
                )
                await monitor.on_media_added(event)
            logs = await monitor.get_logs()
            log_ids = [log.log_id for log in logs]
            result = await monitor.batch_process_logs(log_ids, "ignore")
            assert result.success_count == 3
            assert result.failed_count == 0
            assert len(result.results) == 3
        asyncio.run(_test())
    
    def test_batch_process_partial_failure(self):
        async def _test():
            monitor, log_id = await self._setup_monitor_with_log()
            log_ids = [log_id, "invalid-id-1", "invalid-id-2"]
            result = await monitor.batch_process_logs(log_ids, "merge")
            assert result.success_count == 1
            assert result.failed_count == 2
            assert len(result.results) == 3
        asyncio.run(_test())
    
    @given(st.sampled_from(["merge", "keep_new", "keep_old", "ignore"]))
    @settings(max_examples=10)
    def test_all_action_types_update_status(self, action):
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            existing = make_media_file(
                path="/movies/existing.mkv",
                name="existing.mkv",
                media_id=f"SSIS-{hash(action) % 1000:03d}",
            )
            monitor.add_known_file(existing)
            event = make_emby_event(
                path="/movies/new.mkv",
                name=f"SSIS-{hash(action) % 1000:03d}.mkv",
            )
            await monitor.on_media_added(event)
            logs = await monitor.get_logs()
            log_id = logs[0].log_id
            result = await monitor.batch_process_logs([log_id], action)
            assert result.success_count == 1
            log = await monitor.get_log_by_id(log_id)
            assert log.result != "detected"
        asyncio.run(_test())


class TestPendingLogs:
    def test_get_pending_logs_filters_correctly(self):
        async def _test():
            monitor = IngestMonitor()
            monitor._config.enabled = True
            for i in range(3):
                existing = make_media_file(
                    path=f"/movies/existing{i}.mkv",
                    name=f"existing{i}.mkv",
                    media_id=f"MIDE-{100+i}",
                )
                monitor.add_known_file(existing)
                event = make_emby_event(
                    path=f"/movies/new{i}.mkv",
                    name=f"MIDE-{100+i}.mkv",
                )
                await monitor.on_media_added(event)
            logs = await monitor.get_logs()
            await monitor.ignore_log(logs[0].log_id)
            pending = await monitor.get_pending_logs()
            assert len(pending) == 2
            for log in pending:
                assert log.result in ("detected", "pending")
        asyncio.run(_test())
