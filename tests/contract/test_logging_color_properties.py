"""Property tests for BizTextFormatter color scheme.

**Feature: business-log-optimization, Property 14: 颜色方案应用**
**Validates: Requirements 5.1, 5.2**

For any log record, BizTextFormatter SHALL apply correct ANSI color codes
based on the kind field:
- ok/success/user_action/run/fetch → green (\x1b[32m)
- warn/skip → yellow (\x1b[33m)
- fail/error → red (\x1b[31m)
- detail/debug → cyan (\x1b[36m)
- meta → blue (\x1b[34m)
"""
from __future__ import annotations

import logging
from typing import Any

import pytest

try:
    from hypothesis import given, strategies as st, settings, HealthCheck
    HAS_HYPOTHESIS = True
except ImportError:
    HAS_HYPOTHESIS = False
    # Provide dummy decorators for when hypothesis is not installed
    def given(*args, **kwargs):
        def decorator(func):
            return pytest.mark.skip(reason="hypothesis not installed")(func)
        return decorator
    
    def settings(*args, **kwargs):
        def decorator(func):
            return func
        return decorator
    
    class st:
        @staticmethod
        def sampled_from(items):
            return None
    
    class HealthCheck:
        function_scoped_fixture = None
        @staticmethod
        def text(*args, **kwargs):
            return None

from core.logging import BizTextFormatter, _ANSI, _KIND_COLORS


# === Test Fixtures ===

def make_log_record(
    msg: str = "test message",
    level: int = logging.INFO,
    kind: str = "",
    **extra: Any
) -> logging.LogRecord:
    """Create a LogRecord with specified attributes."""
    record = logging.LogRecord(
        name="test.logger",
        level=level,
        pathname="test.py",
        lineno=42,
        msg=msg,
        args=(),
        exc_info=None,
    )
    record.kind = kind
    record.kv = extra.get("kv", {})
    record.indent = extra.get("indent", 0)
    record.phase = extra.get("phase", "")
    record.step = extra.get("step", "")
    record.trace_id = extra.get("trace_id", "")
    record.span_id = extra.get("span_id", "")
    record.parent_span_id = extra.get("parent_span_id", "")
    record.req_method = extra.get("req_method", "")
    record.req_path = extra.get("req_path", "")
    return record


# === Property 14: 颜色方案应用 ===


class TestColorSchemeApplication:
    """Property 14: BizTextFormatter applies correct ANSI colors based on kind."""

    # Green kinds
    @pytest.mark.parametrize("kind", ["ok", "success", "user_action", "user", "run", "fetch"])
    def test_green_kinds_get_green_color(self, kind: str):
        """Green kinds (ok/success/user_action/run/fetch) should use green color."""
        formatter = BizTextFormatter(style="pipe", use_color=True)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert _ANSI["green"] in output, f"kind={kind} should produce green output"
        assert _ANSI["reset"] in output, "Output should contain reset code"

    # Yellow kinds
    @pytest.mark.parametrize("kind", ["warn", "skip"])
    def test_yellow_kinds_get_yellow_color(self, kind: str):
        """Yellow kinds (warn/skip) should use yellow color."""
        formatter = BizTextFormatter(style="pipe", use_color=True)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert _ANSI["yellow"] in output, f"kind={kind} should produce yellow output"
        assert _ANSI["reset"] in output, "Output should contain reset code"

    # Red kinds
    @pytest.mark.parametrize("kind", ["fail", "error"])
    def test_red_kinds_get_red_color(self, kind: str):
        """Red kinds (fail/error) should use red color."""
        formatter = BizTextFormatter(style="pipe", use_color=True)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert _ANSI["red"] in output, f"kind={kind} should produce red output"
        assert _ANSI["reset"] in output, "Output should contain reset code"

    # Cyan kinds
    @pytest.mark.parametrize("kind", ["detail", "debug"])
    def test_cyan_kinds_get_cyan_color(self, kind: str):
        """Cyan kinds (detail/debug) should use cyan color."""
        formatter = BizTextFormatter(style="pipe", use_color=True)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert _ANSI["cyan"] in output, f"kind={kind} should produce cyan output"
        assert _ANSI["reset"] in output, "Output should contain reset code"

    # Blue kinds
    @pytest.mark.parametrize("kind", ["meta"])
    def test_blue_kinds_get_blue_color(self, kind: str):
        """Blue kinds (meta) should use blue color."""
        formatter = BizTextFormatter(style="pipe", use_color=True)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert _ANSI["blue"] in output, f"kind={kind} should produce blue output"
        assert _ANSI["reset"] in output, "Output should contain reset code"


class TestLogLevelColorPriority:
    """Log level should take priority over kind for coloring."""

    def test_error_level_overrides_kind(self):
        """ERROR level should always use red, regardless of kind."""
        formatter = BizTextFormatter(style="pipe", use_color=True)
        # Even with "ok" kind, ERROR level should be red
        record = make_log_record(kind="ok", level=logging.ERROR)
        output = formatter.format(record)
        
        assert _ANSI["red"] in output, "ERROR level should produce red output"
        assert _ANSI["green"] not in output, "Green should not appear for ERROR level"

    def test_warning_level_overrides_kind(self):
        """WARNING level should always use yellow, regardless of kind."""
        formatter = BizTextFormatter(style="pipe", use_color=True)
        # Even with "ok" kind, WARNING level should be yellow
        record = make_log_record(kind="ok", level=logging.WARNING)
        output = formatter.format(record)
        
        assert _ANSI["yellow"] in output, "WARNING level should produce yellow output"
        assert _ANSI["green"] not in output, "Green should not appear for WARNING level"


class TestColorDisabled:
    """When use_color=False, no ANSI codes should appear."""

    @pytest.mark.parametrize("kind", list(_KIND_COLORS.keys()))
    def test_no_color_when_disabled(self, kind: str):
        """No ANSI codes should appear when use_color=False."""
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        # Check no ANSI escape codes
        assert "\x1b[" not in output, f"No ANSI codes should appear when color disabled (kind={kind})"


class TestKindColorMapping:
    """Verify _KIND_COLORS mapping is complete and correct."""

    def test_kind_colors_mapping_exists(self):
        """_KIND_COLORS should contain all expected kinds."""
        expected_kinds = {
            "ok", "success", "user_action", "user", "run", "fetch",  # green
            "warn", "skip",  # yellow
            "fail", "error",  # red
            "detail", "debug",  # cyan
            "meta",  # blue
        }
        assert expected_kinds.issubset(set(_KIND_COLORS.keys())), \
            f"Missing kinds: {expected_kinds - set(_KIND_COLORS.keys())}"

    def test_kind_colors_map_to_valid_ansi(self):
        """All _KIND_COLORS values should be valid ANSI color names."""
        valid_colors = set(_ANSI.keys()) - {"reset", "bold", "dim"}
        for kind, color in _KIND_COLORS.items():
            assert color in valid_colors, f"kind={kind} maps to invalid color={color}"


# === Property-Based Tests (requires hypothesis) ===

if HAS_HYPOTHESIS:
    class TestColorSchemePropertyBased:
        """Property-based tests for color scheme application."""

        @settings(max_examples=100)
        @given(kind=st.sampled_from(list(_KIND_COLORS.keys())))
        def test_all_mapped_kinds_produce_colored_output(self, kind: str):
            """
            Feature: business-log-optimization, Property 14: 颜色方案应用
            
            For any kind in _KIND_COLORS, the formatter should produce
            output containing the corresponding ANSI color code.
            """
            formatter = BizTextFormatter(style="pipe", use_color=True)
            record = make_log_record(kind=kind)
            output = formatter.format(record)
            
            expected_color = _KIND_COLORS[kind]
            assert _ANSI[expected_color] in output, \
                f"kind={kind} should produce {expected_color} output"
            assert _ANSI["reset"] in output, \
                "Output should contain reset code"

        @settings(max_examples=100)
        @given(
            kind=st.sampled_from(list(_KIND_COLORS.keys())),
            msg=st.text(min_size=1, max_size=100).filter(
                lambda x: x.strip() and '\x1b' not in x  # Filter out ANSI escape sequences
            )
        )
        def test_message_preserved_with_color(self, kind: str, msg: str):
            """
            Feature: business-log-optimization, Property 14: 颜色方案应用
            
            For any kind and message, the original message content
            should be preserved in the colored output.
            """
            formatter = BizTextFormatter(style="pipe", use_color=True)
            record = make_log_record(msg=msg, kind=kind)
            output = formatter.format(record)
            
            # Message should appear in output (possibly with ANSI codes around it)
            # Strip ANSI codes to check message content
            import re
            clean_output = re.sub(r'\x1b\[[0-9;]*m', '', output)
            assert msg in clean_output, \
                f"Message '{msg}' should be preserved in output"

        @settings(max_examples=100)
        @given(kind=st.sampled_from(list(_KIND_COLORS.keys())))
        def test_no_color_when_disabled_property(self, kind: str):
            """
            Feature: business-log-optimization, Property 14: 颜色方案应用
            
            For any kind, when use_color=False, no ANSI codes should appear.
            """
            formatter = BizTextFormatter(style="pipe", use_color=False)
            record = make_log_record(kind=kind)
            output = formatter.format(record)
            
            assert "\x1b[" not in output, \
                f"No ANSI codes should appear when color disabled (kind={kind})"



# === LOG_COLOR_SCHEME 环境变量测试 ===


class TestLogColorSchemeEnvVar:
    """Test LOG_COLOR_SCHEME environment variable support."""

    def test_custom_color_scheme_overrides_default(self, monkeypatch):
        """Custom color scheme should override default colors."""
        # Set custom scheme: ok should be cyan instead of green
        monkeypatch.setenv("LOG_COLOR_SCHEME", "ok:cyan")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        assert colors["ok"] == "cyan", "Custom scheme should override default"

    def test_custom_color_scheme_multiple_overrides(self, monkeypatch):
        """Multiple custom colors should all be applied."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "ok:cyan,warn:red,meta:green")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        assert colors["ok"] == "cyan"
        assert colors["warn"] == "red"
        assert colors["meta"] == "green"

    def test_custom_color_scheme_preserves_unspecified(self, monkeypatch):
        """Unspecified kinds should keep default colors."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "ok:cyan")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        # ok is overridden
        assert colors["ok"] == "cyan"
        # Others should keep defaults
        assert colors["success"] == "green"
        assert colors["fail"] == "red"

    def test_custom_color_scheme_invalid_color_ignored(self, monkeypatch):
        """Invalid color names should be ignored."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "ok:purple,warn:yellow")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        # purple is invalid, should keep default green
        assert colors["ok"] == "green"
        # yellow is valid
        assert colors["warn"] == "yellow"

    def test_custom_color_scheme_malformed_ignored(self, monkeypatch):
        """Malformed entries should be ignored."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "ok:cyan,invalid,warn:red,also:bad:format")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        assert colors["ok"] == "cyan"
        assert colors["warn"] == "red"

    def test_custom_color_scheme_empty_string(self, monkeypatch):
        """Empty LOG_COLOR_SCHEME should use defaults."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        assert colors["ok"] == "green"
        assert colors["warn"] == "yellow"

    def test_custom_color_scheme_whitespace_handling(self, monkeypatch):
        """Whitespace around entries should be trimmed."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "  ok : cyan  ,  warn : red  ")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        assert colors["ok"] == "cyan"
        assert colors["warn"] == "red"

    def test_custom_color_scheme_adds_new_kind(self, monkeypatch):
        """Custom scheme can add new kind mappings."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "custom_kind:blue")
        
        from core.logging import get_kind_colors
        colors = get_kind_colors()
        
        assert colors.get("custom_kind") == "blue"

    def test_formatter_uses_custom_scheme(self, monkeypatch):
        """BizTextFormatter should use custom color scheme."""
        monkeypatch.setenv("LOG_COLOR_SCHEME", "ok:cyan")
        
        # Need to reimport to pick up env change
        import importlib
        import core.logging.logging_setup
        importlib.reload(core.logging.logging_setup)
        
        from core.logging import BizTextFormatter, _ANSI
        
        formatter = BizTextFormatter(style="pipe", use_color=True)
        record = make_log_record(kind="ok")
        output = formatter.format(record)
        
        # Should use cyan instead of green
        assert _ANSI["cyan"] in output, "Custom scheme should apply cyan to 'ok' kind"


# === Property 15: 颜色禁用 ===


class TestColorDisabledEnvVar:
    """Property 15: 颜色禁用
    
    **Feature: business-log-optimization, Property 15: 颜色禁用**
    **Validates: Requirements 5.4**
    
    For any log output, when LOG_COLOR=0 or NO_COLOR is set or output target
    is non-TTY, the output should NOT contain ANSI color codes.
    """

    @pytest.mark.parametrize("kind", list(_KIND_COLORS.keys()))
    def test_log_color_zero_disables_color(self, kind: str, monkeypatch):
        """LOG_COLOR=0 should disable all ANSI color codes."""
        monkeypatch.setenv("LOG_COLOR", "0")
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is False, "LOG_COLOR=0 should return False"
        
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert "\x1b[" not in output, f"No ANSI codes should appear when LOG_COLOR=0 (kind={kind})"

    @pytest.mark.parametrize("kind", list(_KIND_COLORS.keys()))
    def test_log_color_false_disables_color(self, kind: str, monkeypatch):
        """LOG_COLOR=false should disable all ANSI color codes."""
        monkeypatch.setenv("LOG_COLOR", "false")
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is False, "LOG_COLOR=false should return False"
        
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert "\x1b[" not in output, f"No ANSI codes should appear when LOG_COLOR=false (kind={kind})"

    @pytest.mark.parametrize("kind", list(_KIND_COLORS.keys()))
    def test_log_color_no_disables_color(self, kind: str, monkeypatch):
        """LOG_COLOR=no should disable all ANSI color codes."""
        monkeypatch.setenv("LOG_COLOR", "no")
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is False, "LOG_COLOR=no should return False"
        
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert "\x1b[" not in output, f"No ANSI codes should appear when LOG_COLOR=no (kind={kind})"

    @pytest.mark.parametrize("kind", list(_KIND_COLORS.keys()))
    def test_log_color_off_disables_color(self, kind: str, monkeypatch):
        """LOG_COLOR=off should disable all ANSI color codes."""
        monkeypatch.setenv("LOG_COLOR", "off")
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is False, "LOG_COLOR=off should return False"
        
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert "\x1b[" not in output, f"No ANSI codes should appear when LOG_COLOR=off (kind={kind})"

    @pytest.mark.parametrize("kind", list(_KIND_COLORS.keys()))
    def test_no_color_env_disables_color(self, kind: str, monkeypatch):
        """NO_COLOR environment variable should disable all ANSI color codes."""
        monkeypatch.setenv("NO_COLOR", "1")
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is False, "NO_COLOR=1 should return False"
        
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert "\x1b[" not in output, f"No ANSI codes should appear when NO_COLOR is set (kind={kind})"

    @pytest.mark.parametrize("kind", list(_KIND_COLORS.keys()))
    def test_no_color_any_value_disables_color(self, kind: str, monkeypatch):
        """NO_COLOR with any non-empty value should disable colors."""
        monkeypatch.setenv("NO_COLOR", "anything")
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is False, "NO_COLOR with any value should return False"
        
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(kind=kind)
        output = formatter.format(record)
        
        assert "\x1b[" not in output, f"No ANSI codes should appear when NO_COLOR is set (kind={kind})"

    def test_log_color_default_enables_color(self, monkeypatch):
        """Default (no LOG_COLOR set) should enable colors when TTY is available."""
        monkeypatch.delenv("LOG_COLOR", raising=False)
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.delenv("LOG_FORCE_COLOR", raising=False)
        
        # Mock TTY detection to simulate terminal environment
        import sys
        monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is True, "Default should enable colors when TTY is available"

    def test_log_force_color_enables_color(self, monkeypatch):
        """LOG_FORCE_COLOR=1 should enable colors even without TTY."""
        monkeypatch.setenv("LOG_FORCE_COLOR", "1")
        monkeypatch.delenv("LOG_COLOR", raising=False)
        monkeypatch.delenv("NO_COLOR", raising=False)
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is True, "LOG_FORCE_COLOR=1 should enable colors"

    def test_no_color_takes_precedence_over_log_force_color(self, monkeypatch):
        """NO_COLOR should take precedence over LOG_FORCE_COLOR=1."""
        monkeypatch.setenv("LOG_FORCE_COLOR", "1")
        monkeypatch.setenv("NO_COLOR", "1")
        
        from core.runtime_env import should_use_log_color
        assert should_use_log_color() is False, "NO_COLOR should take precedence over LOG_FORCE_COLOR"


# === Property 15: 颜色禁用 - Property-Based Tests ===

if HAS_HYPOTHESIS:
    class TestColorDisabledPropertyBased:
        """Property-based tests for color disabling.
        
        **Feature: business-log-optimization, Property 15: 颜色禁用**
        **Validates: Requirements 5.4**
        """

        @settings(max_examples=100)
        @given(kind=st.sampled_from(list(_KIND_COLORS.keys())))
        def test_use_color_false_never_produces_ansi(self, kind: str):
            """
            Feature: business-log-optimization, Property 15: 颜色禁用
            
            For any kind, when use_color=False, no ANSI escape codes should appear.
            """
            formatter = BizTextFormatter(style="pipe", use_color=False)
            record = make_log_record(kind=kind)
            output = formatter.format(record)
            
            assert "\x1b[" not in output, \
                f"No ANSI codes should appear when use_color=False (kind={kind})"

        @settings(max_examples=100)
        @given(
            kind=st.sampled_from(list(_KIND_COLORS.keys())),
            msg=st.text(min_size=1, max_size=100).filter(lambda x: x.strip() and '\x00' not in x and '\x1b' not in x)
        )
        def test_message_preserved_without_color(self, kind: str, msg: str):
            """
            Feature: business-log-optimization, Property 15: 颜色禁用
            
            For any kind and message, when color is disabled, the message
            should be preserved without any ANSI codes.
            """
            formatter = BizTextFormatter(style="pipe", use_color=False)
            record = make_log_record(msg=msg, kind=kind)
            output = formatter.format(record)
            
            # No ANSI codes (formatter should not add any)
            assert "\x1b[" not in output, \
                f"No ANSI codes should appear when color disabled"
            # Message preserved
            assert msg in output, \
                f"Message '{msg}' should be preserved in output"

        @settings(max_examples=100)
        @given(
            kind=st.sampled_from(list(_KIND_COLORS.keys())),
            level=st.sampled_from([logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR])
        )
        def test_no_color_regardless_of_level(self, kind: str, level: int):
            """
            Feature: business-log-optimization, Property 15: 颜色禁用
            
            For any kind and log level, when use_color=False, no ANSI codes should appear.
            """
            formatter = BizTextFormatter(style="pipe", use_color=False)
            record = make_log_record(kind=kind, level=level)
            output = formatter.format(record)
            
            assert "\x1b[" not in output, \
                f"No ANSI codes should appear when use_color=False (kind={kind}, level={level})"

        @settings(max_examples=100)
        @given(
            kind=st.sampled_from(list(_KIND_COLORS.keys())),
            style=st.sampled_from(["pipe", "classic"])
        )
        def test_no_color_regardless_of_style(self, kind: str, style: str):
            """
            Feature: business-log-optimization, Property 15: 颜色禁用
            
            For any kind and output style, when use_color=False, no ANSI codes should appear.
            """
            formatter = BizTextFormatter(style=style, use_color=False)
            record = make_log_record(kind=kind)
            output = formatter.format(record)
            
            assert "\x1b[" not in output, \
                f"No ANSI codes should appear when use_color=False (kind={kind}, style={style})"

        @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
        @given(
            log_color_value=st.sampled_from(["0", "false", "no", "off"])
        )
        def test_should_use_log_color_returns_false_for_disable_values(self, log_color_value: str, monkeypatch):
            """
            Feature: business-log-optimization, Property 15: 颜色禁用
            
            For any disable value (0, false, no, off), should_use_log_color() should return False.
            """
            monkeypatch.setenv("LOG_COLOR", log_color_value)
            monkeypatch.delenv("NO_COLOR", raising=False)
            
            from core.runtime_env import should_use_log_color
            assert should_use_log_color() is False, \
                f"LOG_COLOR={log_color_value} should return False"

        @settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
        @given(
            no_color_value=st.text(min_size=1, max_size=20).filter(lambda x: x.strip() and '\x00' not in x)
        )
        def test_no_color_any_nonempty_value_disables(self, no_color_value: str, monkeypatch):
            """
            Feature: business-log-optimization, Property 15: 颜色禁用
            
            For any non-empty NO_COLOR value, should_use_log_color() should return False.
            """
            monkeypatch.setenv("NO_COLOR", no_color_value)
            
            from core.runtime_env import should_use_log_color
            assert should_use_log_color() is False, \
                f"NO_COLOR={no_color_value!r} should return False"


# === Property 16: 输出风格 ===


class TestOutputStylePipe:
    """Property 16: 输出风格 - Pipe 风格测试
    
    **Feature: business-log-optimization, Property 16: 输出风格**
    **Validates: Requirements 5.5**
    
    当 LOG_STYLE=pipe 时应使用 `|` 分隔符格式。
    """

    def test_pipe_style_uses_pipe_separator(self):
        """Pipe style should use | as separator between fields."""
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        # Pipe style uses | as separator
        assert " | " in output, "Pipe style should use | as separator"

    def test_pipe_style_format_structure(self):
        """Pipe style should have structure: ts | level | loc | msg."""
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        parts = output.split(" | ")
        # At minimum: timestamp, level, location, message
        assert len(parts) >= 4, f"Pipe style should have at least 4 parts, got {len(parts)}: {parts}"
        
        # First part should be timestamp (YYYY-MM-DD HH:MM:SS format)
        assert "-" in parts[0] and ":" in parts[0], "First part should be timestamp"
        
        # Second part should be log level
        assert parts[1] in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"), \
            f"Second part should be log level, got {parts[1]}"

    def test_pipe_style_includes_location(self):
        """Pipe style should include logger:func:line location."""
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        # Location format: name:funcName:lineno
        assert "test.logger:" in output, "Output should include logger name"
        assert ":42" in output, "Output should include line number"

    def test_pipe_style_includes_message(self):
        """Pipe style should include the log message."""
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(msg="my test message")
        output = formatter.format(record)
        
        assert "my test message" in output, "Output should include the message"

    def test_pipe_style_includes_kv(self):
        """Pipe style should append kv fields at the end."""
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(msg="test", kv={"key1": "value1", "key2": 42})
        output = formatter.format(record)
        
        assert "key1=value1" in output, "Output should include kv fields"
        assert "key2=42" in output, "Output should include numeric kv fields"

    def test_pipe_style_no_brackets(self):
        """Pipe style should NOT use brackets for level/trace."""
        formatter = BizTextFormatter(style="pipe", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        # Pipe style doesn't wrap level in brackets
        assert "[INFO]" not in output, "Pipe style should not use [LEVEL] format"
        assert "[DEBUG]" not in output, "Pipe style should not use [LEVEL] format"


class TestOutputStyleClassic:
    """Property 16: 输出风格 - Classic 风格测试
    
    **Feature: business-log-optimization, Property 16: 输出风格**
    **Validates: Requirements 5.5**
    
    当 LOG_STYLE=classic 时应使用方括号格式。
    """

    def test_classic_style_uses_brackets(self):
        """Classic style should use brackets for level."""
        formatter = BizTextFormatter(style="classic", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        # Classic style uses [LEVEL] format
        assert "[INFO]" in output, "Classic style should use [LEVEL] format"

    def test_classic_style_format_structure(self):
        """Classic style should have structure: ts [level] loc: msg."""
        formatter = BizTextFormatter(style="classic", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        # Classic format: timestamp [LEVEL] location: message
        assert "[INFO]" in output or "[DEBUG]" in output or "[WARNING]" in output or "[ERROR]" in output, \
            "Classic style should have [LEVEL] format"
        assert ": " in output, "Classic style should use colon separator before message"

    def test_classic_style_includes_location(self):
        """Classic style should include logger:func:line location."""
        formatter = BizTextFormatter(style="classic", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        # Location format: name:funcName:lineno
        assert "test.logger:" in output, "Output should include logger name"

    def test_classic_style_includes_message(self):
        """Classic style should include the log message."""
        formatter = BizTextFormatter(style="classic", use_color=False)
        record = make_log_record(msg="my test message")
        output = formatter.format(record)
        
        assert "my test message" in output, "Output should include the message"

    def test_classic_style_includes_kv_with_pipe(self):
        """Classic style should append kv fields with | separator."""
        formatter = BizTextFormatter(style="classic", use_color=False)
        record = make_log_record(msg="test", kv={"key1": "value1"})
        output = formatter.format(record)
        
        assert "| key1=value1" in output, "Classic style should append kv with | separator"

    def test_classic_style_trace_in_brackets(self, monkeypatch):
        """Classic style should show trace_id in brackets when enabled."""
        monkeypatch.setenv("LOG_SHOW_TRACE", "1")
        
        formatter = BizTextFormatter(style="classic", use_color=False)
        formatter.show_trace = True  # Force enable
        record = make_log_record(msg="test", trace_id="abc123")
        output = formatter.format(record)
        
        assert "[abc123]" in output, "Classic style should show trace_id in brackets"

    def test_classic_style_flow_in_brackets(self):
        """Classic style should show flow (phase/step) in brackets."""
        formatter = BizTextFormatter(style="classic", use_color=False)
        record = make_log_record(msg="test", phase="Notifier", step="入队")
        output = formatter.format(record)
        
        assert "[Notifier/入队]" in output, "Classic style should show flow in brackets"


class TestOutputStyleComparison:
    """Compare pipe and classic styles side by side."""

    def test_same_message_different_format(self):
        """Same log record should produce different formats for pipe vs classic."""
        pipe_formatter = BizTextFormatter(style="pipe", use_color=False)
        classic_formatter = BizTextFormatter(style="classic", use_color=False)
        
        record = make_log_record(msg="test message")
        
        pipe_output = pipe_formatter.format(record)
        classic_output = classic_formatter.format(record)
        
        # Both should contain the message
        assert "test message" in pipe_output
        assert "test message" in classic_output
        
        # But formats should differ
        assert pipe_output != classic_output, "Pipe and classic should produce different output"
        
        # Pipe uses | separator
        assert " | " in pipe_output
        # Classic uses [LEVEL] format
        assert "[INFO]" in classic_output

    def test_default_style_is_pipe(self):
        """Default style (empty string) should be pipe."""
        formatter = BizTextFormatter(style="", use_color=False)
        record = make_log_record(msg="test message")
        output = formatter.format(record)
        
        # Default should be pipe style
        assert " | " in output, "Default style should be pipe"
        assert "[INFO]" not in output, "Default style should not use classic format"


class TestOutputStyleEnvVar:
    """Test LOG_STYLE environment variable."""

    def test_log_style_pipe(self, monkeypatch):
        """LOG_STYLE=pipe should use pipe format."""
        monkeypatch.setenv("LOG_STYLE", "pipe")
        
        # Import directly from the module to avoid caching issues
        from core.logging.logging_setup import _style
        assert _style() == "pipe"

    def test_log_style_classic(self, monkeypatch):
        """LOG_STYLE=classic should use classic format."""
        monkeypatch.setenv("LOG_STYLE", "classic")
        
        from core.logging.logging_setup import _style
        assert _style() == "classic"

    def test_log_style_default_is_pipe(self, monkeypatch):
        """Default LOG_STYLE should be pipe."""
        monkeypatch.delenv("LOG_STYLE", raising=False)
        
        from core.logging.logging_setup import _style
        assert _style() == "pipe"

    def test_log_style_empty_is_pipe(self, monkeypatch):
        """Empty LOG_STYLE should default to pipe."""
        monkeypatch.setenv("LOG_STYLE", "")
        
        from core.logging.logging_setup import _style
        assert _style() == "pipe"

    def test_log_style_case_insensitive(self, monkeypatch):
        """LOG_STYLE should be case insensitive."""
        from core.logging.logging_setup import _style
        
        monkeypatch.setenv("LOG_STYLE", "PIPE")
        assert _style() == "pipe"
        
        monkeypatch.setenv("LOG_STYLE", "CLASSIC")
        assert _style() == "classic"
        
        monkeypatch.setenv("LOG_STYLE", "Pipe")
        assert _style() == "pipe"


# === Property 16: 输出风格 - Property-Based Tests ===

if HAS_HYPOTHESIS:
    class TestOutputStylePropertyBased:
        """Property-based tests for output style.
        
        **Feature: business-log-optimization, Property 16: 输出风格**
        **Validates: Requirements 5.5**
        """

        @settings(max_examples=100)
        @given(
            msg=st.text(min_size=1, max_size=100).filter(lambda x: x.strip() and '\x00' not in x and '|' not in x)
        )
        def test_pipe_style_always_uses_pipe_separator(self, msg: str):
            """
            Feature: business-log-optimization, Property 16: 输出风格
            
            For any message, pipe style should always use | as separator.
            """
            formatter = BizTextFormatter(style="pipe", use_color=False)
            record = make_log_record(msg=msg)
            output = formatter.format(record)
            
            assert " | " in output, \
                f"Pipe style should use | separator for message: {msg!r}"

        @settings(max_examples=100)
        @given(
            msg=st.text(min_size=1, max_size=100).filter(lambda x: x.strip() and '\x00' not in x)
        )
        def test_classic_style_always_uses_brackets(self, msg: str):
            """
            Feature: business-log-optimization, Property 16: 输出风格
            
            For any message, classic style should always use [LEVEL] format.
            """
            formatter = BizTextFormatter(style="classic", use_color=False)
            record = make_log_record(msg=msg)
            output = formatter.format(record)
            
            # Classic style should have [LEVEL] format
            has_level_bracket = any(
                f"[{level}]" in output 
                for level in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
            )
            assert has_level_bracket, \
                f"Classic style should use [LEVEL] format for message: {msg!r}"

        @settings(max_examples=100)
        @given(
            msg=st.text(min_size=1, max_size=100).filter(lambda x: x.strip() and '\x00' not in x),
            kind=st.sampled_from(list(_KIND_COLORS.keys()))
        )
        def test_message_preserved_in_both_styles(self, msg: str, kind: str):
            """
            Feature: business-log-optimization, Property 16: 输出风格
            
            For any message and kind, both styles should preserve the message content.
            """
            pipe_formatter = BizTextFormatter(style="pipe", use_color=False)
            classic_formatter = BizTextFormatter(style="classic", use_color=False)
            
            record = make_log_record(msg=msg, kind=kind)
            
            pipe_output = pipe_formatter.format(record)
            classic_output = classic_formatter.format(record)
            
            assert msg in pipe_output, \
                f"Pipe style should preserve message: {msg!r}"
            assert msg in classic_output, \
                f"Classic style should preserve message: {msg!r}"

        @settings(max_examples=100)
        @given(
            msg=st.text(min_size=1, max_size=100).filter(lambda x: x.strip() and '\x00' not in x),
            level=st.sampled_from([logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR])
        )
        def test_level_shown_in_both_styles(self, msg: str, level: int):
            """
            Feature: business-log-optimization, Property 16: 输出风格
            
            For any message and level, both styles should show the log level.
            """
            pipe_formatter = BizTextFormatter(style="pipe", use_color=False)
            classic_formatter = BizTextFormatter(style="classic", use_color=False)
            
            record = make_log_record(msg=msg, level=level)
            level_name = logging.getLevelName(level)
            
            pipe_output = pipe_formatter.format(record)
            classic_output = classic_formatter.format(record)
            
            assert level_name in pipe_output, \
                f"Pipe style should show level {level_name}"
            assert level_name in classic_output, \
                f"Classic style should show level {level_name}"

        @settings(max_examples=100)
        @given(
            style=st.sampled_from(["pipe", "classic"]),
            kv_key=st.text(min_size=1, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz").filter(str.isidentifier),
            kv_value=st.one_of(st.text(min_size=1, max_size=50).filter(lambda x: x.strip()), st.integers(-1000, 1000))
        )
        def test_kv_fields_shown_in_both_styles(self, style: str, kv_key: str, kv_value):
            """
            Feature: business-log-optimization, Property 16: 输出风格
            
            For any style and kv field, the kv should be formatted as key=value.
            """
            formatter = BizTextFormatter(style=style, use_color=False)
            record = make_log_record(msg="test", kv={kv_key: kv_value})
            output = formatter.format(record)
            
            # kv should appear as key=value
            assert f"{kv_key}=" in output, \
                f"Style {style} should show kv key: {kv_key}"

        @settings(max_examples=100)
        @given(
            phase=st.text(min_size=1, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz中文").filter(lambda x: x.strip()),
            step=st.text(min_size=1, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz中文").filter(lambda x: x.strip())
        )
        def test_flow_shown_in_both_styles(self, phase: str, step: str):
            """
            Feature: business-log-optimization, Property 16: 输出风格
            
            For any phase and step, both styles should show the flow information.
            """
            pipe_formatter = BizTextFormatter(style="pipe", use_color=False)
            classic_formatter = BizTextFormatter(style="classic", use_color=False)
            
            record = make_log_record(msg="test", phase=phase, step=step)
            
            pipe_output = pipe_formatter.format(record)
            classic_output = classic_formatter.format(record)
            
            flow = f"{phase}/{step}"
            
            # Both styles should show flow
            assert flow in pipe_output, \
                f"Pipe style should show flow: {flow}"
            assert flow in classic_output, \
                f"Classic style should show flow: {flow}"

        @settings(max_examples=100)
        @given(
            msg=st.text(min_size=1, max_size=100).filter(lambda x: x.strip() and '\x00' not in x)
        )
        def test_pipe_and_classic_produce_different_output(self, msg: str):
            """
            Feature: business-log-optimization, Property 16: 输出风格
            
            For any message, pipe and classic styles should produce different output.
            """
            pipe_formatter = BizTextFormatter(style="pipe", use_color=False)
            classic_formatter = BizTextFormatter(style="classic", use_color=False)
            
            record = make_log_record(msg=msg)
            
            pipe_output = pipe_formatter.format(record)
            classic_output = classic_formatter.format(record)
            
            assert pipe_output != classic_output, \
                f"Pipe and classic should produce different output for: {msg!r}"
