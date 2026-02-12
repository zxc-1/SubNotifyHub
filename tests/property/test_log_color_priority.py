"""Property test: Log Color Control Priority.

**Property 1: 颜色控制优先级**
*For any* 环境变量组合，颜色输出应遵循以下优先级：
1. LOG_COLOR=0 → 禁用颜色
2. NO_COLOR 非空 → 禁用颜色
3. 默认 → 启用颜色（Docker 友好）

**Validates: Requirements 6.1, 6.2, 6.3**

Feature: human-readable-logs, Property 1: 颜色控制优先级
"""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from hypothesis import given, strategies as st, settings, assume


# 定义环境变量的可能值
LOG_COLOR_VALUES = st.sampled_from(["", "0", "1", "false", "true", "no", "yes", "off", "on"])
NO_COLOR_VALUES = st.sampled_from(["", "1", "any_value"])
TTY_VALUES = st.booleans()


def _is_disable_value(v: str) -> bool:
    """Check if value represents 'disable'."""
    return v.lower() in ("0", "false", "no", "off")


class TestLogColorPriority:
    """Property 1: 颜色控制优先级测试。
    
    Feature: human-readable-logs, Property 1: 颜色控制优先级
    Validates: Requirements 6.1, 6.2, 6.3
    """
    
    @settings(max_examples=100)
    @given(
        log_color=LOG_COLOR_VALUES,
        no_color=NO_COLOR_VALUES,
        is_tty=TTY_VALUES,
    )
    def test_color_priority_property(
        self, log_color: str, no_color: str, is_tty: bool
    ):
        """颜色控制应遵循优先级规则。
        
        Feature: human-readable-logs, Property 1: 颜色控制优先级
        Validates: Requirements 6.1, 6.2, 6.3
        """
        # 需要重新导入以获取最新的函数
        import importlib
        import core.runtime_env
        importlib.reload(core.runtime_env)
        from core.runtime_env import should_use_log_color
        
        env = {
            "LOG_COLOR": log_color,
            "NO_COLOR": no_color,
        }
        
        with patch.dict(os.environ, env, clear=True):
            with patch("sys.stderr") as mock_stderr, patch("sys.stdout") as mock_stdout:
                mock_stderr.isatty.return_value = is_tty
                mock_stdout.isatty.return_value = is_tty
                
                result = should_use_log_color()
                
                # 验证优先级规则
                # 1. LOG_COLOR=0/false/no/off → 禁用颜色（最高优先级）
                if _is_disable_value(log_color):
                    assert result is False, (
                        f"LOG_COLOR={log_color} should disable colors, "
                        f"but got {result}"
                    )
                # 2. NO_COLOR 非空 → 禁用颜色
                elif no_color.strip():
                    assert result is False, (
                        f"NO_COLOR={no_color!r} (non-empty) should disable colors, "
                        f"but got {result}"
                    )
                # 3. 默认 → 启用颜色（Docker 友好）
                else:
                    assert result is True, (
                        f"Default should enable colors (Docker-friendly), "
                        f"but got {result}"
                    )
    
    def test_log_color_0_disables(self):
        """LOG_COLOR=0 应禁用颜色（最高优先级）。
        
        Feature: human-readable-logs, Property 1: 颜色控制优先级
        Validates: Requirements 6.2
        """
        import importlib
        import core.runtime_env
        importlib.reload(core.runtime_env)
        from core.runtime_env import should_use_log_color
        
        with patch.dict(os.environ, {
            "LOG_COLOR": "0",
        }, clear=True):
            assert should_use_log_color() is False
    
    def test_no_color_disables(self):
        """NO_COLOR 非空应禁用颜色。
        
        Feature: human-readable-logs, Property 1: 颜色控制优先级
        Validates: Requirements 6.2
        """
        import importlib
        import core.runtime_env
        importlib.reload(core.runtime_env)
        from core.runtime_env import should_use_log_color
        
        with patch.dict(os.environ, {
            "NO_COLOR": "1",
        }, clear=True):
            assert should_use_log_color() is False
    
    def test_default_enables_colors(self):
        """默认情况下应启用颜色（Docker 友好）。
        
        Feature: human-readable-logs, Property 1: 颜色控制优先级
        Validates: Requirements 6.3
        """
        import importlib
        import core.runtime_env
        importlib.reload(core.runtime_env)
        from core.runtime_env import should_use_log_color
        
        # 无任何环境变量时，应默认启用颜色
        with patch.dict(os.environ, {}, clear=True):
            # 即使非 TTY 环境也应启用颜色
            assert should_use_log_color() is True
    
    def test_default_enables_colors_in_non_tty(self):
        """非 TTY 环境下也应默认启用颜色。
        
        Feature: human-readable-logs, Property 1: 颜色控制优先级
        Validates: Requirements 6.1
        """
        import importlib
        import core.runtime_env
        importlib.reload(core.runtime_env)
        from core.runtime_env import should_use_log_color
        
        with patch.dict(os.environ, {}, clear=True):
            with patch("sys.stderr") as mock_stderr, patch("sys.stdout") as mock_stdout:
                # 模拟非 TTY 环境（如 Docker）
                mock_stderr.isatty.return_value = False
                mock_stdout.isatty.return_value = False
                assert should_use_log_color() is True
