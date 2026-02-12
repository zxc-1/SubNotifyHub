"""通知服务属性测试

Property 35: Telegram 通知格式正确性
Property 36: 通知配置生效性
"""

from __future__ import annotations

import asyncio
from typing import List, Optional

import pytest
from hypothesis import given, settings, strategies as st, assume

from services.dedup.services.notifier import (
    DedupNotifier,
    NotifyConfig,
    get_dedup_notifier,
)
from services.dedup.models import (
    MediaFile,
    CleanResult,
    CleanFileDetail,
    DuplicateMatch,
    ScanTaskStatus,
)


# ============================================================================
# Helper Functions
# ============================================================================

def run_async(coro):
    """运行异步协程
    
    使用新创建的事件循环来避免与 pytest-asyncio 冲突
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ============================================================================
# Strategies
# ============================================================================

def notify_config_strategy() -> st.SearchStrategy[NotifyConfig]:
    """生成 NotifyConfig 对象的策略"""
    return st.builds(
        NotifyConfig,
        enabled=st.booleans(),
        on_scan_complete=st.booleans(),
        on_clean_complete=st.booleans(),
        on_duplicate_detected=st.booleans(),
        on_error=st.booleans(),
        quiet_hours_start=st.one_of(st.none(), st.integers(min_value=0, max_value=23)),
        quiet_hours_end=st.one_of(st.none(), st.integers(min_value=0, max_value=23)),
    )


def scan_task_status_strategy() -> st.SearchStrategy[ScanTaskStatus]:
    """生成 ScanTaskStatus 对象的策略"""
    return st.builds(
        ScanTaskStatus,
        task_id=st.uuids().map(str),
        status=st.sampled_from(["completed", "failed", "cancelled"]),
        progress=st.floats(min_value=0.0, max_value=100.0),
        scanned_count=st.integers(min_value=0, max_value=100000),
        total_count=st.integers(min_value=0, max_value=100000),
        duplicate_groups=st.integers(min_value=0, max_value=1000),
        duplicate_files=st.integers(min_value=0, max_value=10000),
        reclaimable_size=st.integers(min_value=0, max_value=10_000_000_000_000),
        error_message=st.one_of(st.none(), st.text(max_size=200)),
    )


def clean_result_strategy() -> st.SearchStrategy[CleanResult]:
    """生成 CleanResult 对象的策略"""
    return st.builds(
        CleanResult,
        success_count=st.integers(min_value=0, max_value=1000),
        failed_count=st.integers(min_value=0, max_value=100),
        skipped_count=st.integers(min_value=0, max_value=100),
        released_size=st.integers(min_value=0, max_value=10_000_000_000_000),
        is_dry_run=st.booleans(),
    )


def media_file_strategy() -> st.SearchStrategy[MediaFile]:
    """生成 MediaFile 对象的策略"""
    return st.builds(
        MediaFile,
        file_id=st.uuids().map(str),
        path=st.text(min_size=1, max_size=100).map(lambda x: f"/media/{x}.mkv"),
        name=st.text(min_size=1, max_size=50).map(lambda x: f"{x}.mkv"),
        size=st.integers(min_value=1, max_value=10_000_000_000),
    )


def duplicate_match_strategy() -> st.SearchStrategy[DuplicateMatch]:
    """生成 DuplicateMatch 对象的策略"""
    return st.builds(
        DuplicateMatch,
        new_file=media_file_strategy(),
        existing_file=media_file_strategy(),
        new_score=st.floats(min_value=0.0, max_value=100.0),
        existing_score=st.floats(min_value=0.0, max_value=100.0),
        score_diff=st.floats(min_value=-100.0, max_value=100.0),
        match_type=st.sampled_from(["exact", "similar"]),
        similarity=st.floats(min_value=0.0, max_value=1.0),
        recommended_action=st.sampled_from(["keep_new", "keep_existing", "keep_both", "pending"]),
    )


# ============================================================================
# Property 35: Telegram 通知格式正确性
# ============================================================================

class TestProperty35NotifyFormat:
    """Property 35: Telegram 通知格式正确性
    
    *For any* 通知内容，格式化后的消息应包含必要信息且格式正确。
    
    **Validates: Requirements 15.4**
    """
    
    @given(scan_task_status_strategy())
    @settings(max_examples=100)
    def test_scan_message_format(self, result: ScanTaskStatus):
        """扫描完成消息应包含必要信息
        
        **Validates: Requirements 15.4**
        """
        notifier = DedupNotifier()
        message = notifier._format_scan_message(result)
        
        # 消息应为非空字符串
        assert isinstance(message, str)
        assert len(message) > 0
        
        # 消息应包含关键信息
        assert "扫描" in message or "媒体" in message
        assert str(result.scanned_count) in message
        assert str(result.duplicate_groups) in message
        assert str(result.duplicate_files) in message
        
        # 如果有错误消息，应包含在内
        if result.error_message:
            assert "错误" in message or "⚠️" in message
    
    @given(clean_result_strategy())
    @settings(max_examples=100)
    def test_clean_message_format(self, result: CleanResult):
        """清理完成消息应包含必要信息
        
        **Validates: Requirements 15.4**
        """
        notifier = DedupNotifier()
        message = notifier._format_clean_message(result)
        
        # 消息应为非空字符串
        assert isinstance(message, str)
        assert len(message) > 0
        
        # 消息应包含关键信息
        assert "清理" in message
        assert str(result.success_count) in message
        assert str(result.failed_count) in message
        assert str(result.skipped_count) in message
        
        # dry_run 模式应有特殊标识
        if result.is_dry_run:
            assert "预览" in message
    
    @given(duplicate_match_strategy())
    @settings(max_examples=100)
    def test_duplicate_message_format(self, match: DuplicateMatch):
        """重复检测消息应包含必要信息
        
        **Validates: Requirements 15.4**
        """
        notifier = DedupNotifier()
        message = notifier._format_duplicate_message(match)
        
        # 消息应为非空字符串
        assert isinstance(message, str)
        assert len(message) > 0
        
        # 消息应包含关键信息
        assert "重复" in message
        assert match.new_file.path in message
        assert match.existing_file.path in message
        assert match.match_type in message
    
    @given(
        st.text(min_size=1, max_size=50),
        st.text(min_size=1, max_size=200),
    )
    @settings(max_examples=100)
    def test_error_message_format(self, error_type: str, error_message: str):
        """错误消息应包含必要信息
        
        **Validates: Requirements 15.4**
        """
        notifier = DedupNotifier()
        message = notifier._format_error_message(error_type, error_message)
        
        # 消息应为非空字符串
        assert isinstance(message, str)
        assert len(message) > 0
        
        # 消息应包含关键信息
        assert "错误" in message
        assert error_type in message
        # 错误消息可能被截断，但至少应包含部分内容
        assert error_message[:100] in message or len(error_message) > 500


# ============================================================================
# Property 36: 通知配置生效性
# ============================================================================

class TestProperty36NotifyConfigEffectiveness:
    """Property 36: 通知配置生效性
    
    *For any* 通知配置，配置应正确影响通知行为。
    
    **Validates: Requirements 15.5**
    """
    
    @given(notify_config_strategy())
    @settings(max_examples=100)
    def test_config_serialization_roundtrip(self, config: NotifyConfig):
        """配置序列化后应能正确反序列化
        
        **Validates: Requirements 15.5**
        """
        # 序列化
        json_str = config.to_json()
        
        # 反序列化
        restored = NotifyConfig.from_json(json_str)
        
        # 验证所有字段
        assert restored.enabled == config.enabled
        assert restored.on_scan_complete == config.on_scan_complete
        assert restored.on_clean_complete == config.on_clean_complete
        assert restored.on_duplicate_detected == config.on_duplicate_detected
        assert restored.on_error == config.on_error
        assert restored.quiet_hours_start == config.quiet_hours_start
        assert restored.quiet_hours_end == config.quiet_hours_end
    
    @given(notify_config_strategy())
    @settings(max_examples=100)
    def test_config_to_dict_roundtrip(self, config: NotifyConfig):
        """配置转换为字典后应能正确还原
        
        **Validates: Requirements 15.5**
        """
        # 转换为字典
        data = config.to_dict()
        
        # 从字典还原
        restored = NotifyConfig.from_dict(data)
        
        # 验证所有字段
        assert restored.enabled == config.enabled
        assert restored.on_scan_complete == config.on_scan_complete
        assert restored.on_clean_complete == config.on_clean_complete
        assert restored.on_duplicate_detected == config.on_duplicate_detected
        assert restored.on_error == config.on_error
        assert restored.quiet_hours_start == config.quiet_hours_start
        assert restored.quiet_hours_end == config.quiet_hours_end
    
    @given(notify_config_strategy())
    @settings(max_examples=100)
    def test_config_persistence_roundtrip(self, config: NotifyConfig):
        """配置保存后应能正确加载
        
        **Validates: Requirements 15.5**
        """
        import tempfile
        import os
        
        # 创建临时文件
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            temp_path = f.name
        
        try:
            # 创建通知服务并保存配置
            notifier = DedupNotifier(config_path=temp_path)
            run_async(notifier.update_config(config))
            
            # 创建新实例并加载配置
            notifier2 = DedupNotifier(config_path=temp_path)
            loaded = run_async(notifier2.get_config())
            
            # 验证所有字段
            assert loaded.enabled == config.enabled
            assert loaded.on_scan_complete == config.on_scan_complete
            assert loaded.on_clean_complete == config.on_clean_complete
            assert loaded.on_duplicate_detected == config.on_duplicate_detected
            assert loaded.on_error == config.on_error
            assert loaded.quiet_hours_start == config.quiet_hours_start
            assert loaded.quiet_hours_end == config.quiet_hours_end
        finally:
            # 清理临时文件
            if os.path.exists(temp_path):
                os.remove(temp_path)
    
    def test_disabled_config_blocks_notifications(self):
        """禁用通知时应阻止所有通知
        
        **Validates: Requirements 15.5**
        """
        notifier = DedupNotifier()
        config = NotifyConfig(enabled=False)
        run_async(notifier.update_config(config))
        
        # 创建测试数据
        scan_result = ScanTaskStatus(
            task_id="test-123",
            status="completed",
            scanned_count=100,
            duplicate_groups=5,
            duplicate_files=10,
            reclaimable_size=1000000,
        )
        
        # 禁用时不应发送通知（返回 False）
        result = run_async(notifier.notify_scan_complete(scan_result))
        assert result is False
    
    def test_specific_event_disabled(self):
        """禁用特定事件时应阻止该事件通知
        
        **Validates: Requirements 15.5**
        """
        notifier = DedupNotifier()
        config = NotifyConfig(
            enabled=True,
            on_scan_complete=False,
            on_clean_complete=True,
        )
        run_async(notifier.update_config(config))
        
        # 创建测试数据
        scan_result = ScanTaskStatus(
            task_id="test-123",
            status="completed",
            scanned_count=100,
            duplicate_groups=5,
            duplicate_files=10,
            reclaimable_size=1000000,
        )
        
        # 扫描完成通知被禁用，应返回 False
        result = run_async(notifier.notify_scan_complete(scan_result))
        assert result is False


# ============================================================================
# 辅助功能测试
# ============================================================================

class TestNotifierHelpers:
    """通知服务辅助功能测试"""
    
    @given(st.integers(min_value=0, max_value=10_000_000_000_000))
    @settings(max_examples=100)
    def test_format_size(self, size_bytes: int):
        """文件大小格式化应正确
        
        **Validates: Requirements 15.4**
        """
        notifier = DedupNotifier()
        formatted = notifier._format_size(size_bytes)
        
        # 应返回非空字符串
        assert isinstance(formatted, str)
        assert len(formatted) > 0
        
        # 应包含单位
        assert any(unit in formatted for unit in ["B", "KB", "MB", "GB", "TB"])
        
        # 应包含数字
        assert any(c.isdigit() for c in formatted)
    
    def test_format_size_specific_values(self):
        """特定值的文件大小格式化
        
        **Validates: Requirements 15.4**
        """
        notifier = DedupNotifier()
        
        # 测试各种大小
        assert "B" in notifier._format_size(0)
        assert "B" in notifier._format_size(100)
        assert "KB" in notifier._format_size(1024)
        assert "MB" in notifier._format_size(1024 * 1024)
        assert "GB" in notifier._format_size(1024 * 1024 * 1024)
        assert "TB" in notifier._format_size(1024 * 1024 * 1024 * 1024)
    
    @given(
        st.one_of(st.none(), st.integers(min_value=0, max_value=23)),
        st.one_of(st.none(), st.integers(min_value=0, max_value=23)),
    )
    @settings(max_examples=100)
    def test_quiet_hours_logic(
        self,
        quiet_start: Optional[int],
        quiet_end: Optional[int],
    ):
        """静默时段逻辑应正确
        
        **Validates: Requirements 15.5**
        """
        notifier = DedupNotifier()
        config = NotifyConfig(
            quiet_hours_start=quiet_start,
            quiet_hours_end=quiet_end,
        )
        
        # 调用不应抛出异常
        result = notifier._is_quiet_hours(config)
        
        # 结果应为布尔值
        assert isinstance(result, bool)
        
        # 如果任一参数为 None，应返回 False
        if quiet_start is None or quiet_end is None:
            assert result is False
    
    def test_default_config(self):
        """默认配置应正确
        
        **Validates: Requirements 15.5**
        """
        config = NotifyConfig()
        
        # 默认应启用
        assert config.enabled is True
        
        # 默认应启用所有事件通知
        assert config.on_scan_complete is True
        assert config.on_clean_complete is True
        assert config.on_duplicate_detected is True
        assert config.on_error is True
        
        # 默认无静默时段
        assert config.quiet_hours_start is None
        assert config.quiet_hours_end is None
