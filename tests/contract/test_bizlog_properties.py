"""BizLogger 基础属性测试与共享 support 定义。"""

from __future__ import annotations

import ast
import inspect

import pytest

import core.logging.bizlog as bizlog_module
from core.logging import get_biz_logger
from tests.helpers.log_assertions import LogCapture

try:
    from hypothesis import assume, given, settings
    from hypothesis import strategies as st

    HAS_HYPOTHESIS = True
except ImportError:
    HAS_HYPOTHESIS = False

    def given(*args, **kwargs):
        def decorator(func):
            return pytest.mark.skip(reason="hypothesis not installed")(func)

        return decorator

    def settings(*args, **kwargs):
        def decorator(func):
            return func

        return decorator

    def assume(condition):
        pass

    class st:
        @staticmethod
        def text(*args, **kwargs):
            return None

        @staticmethod
        def dictionaries(*args, **kwargs):
            return None

        @staticmethod
        def integers(*args, **kwargs):
            return None

        @staticmethod
        def floats(*args, **kwargs):
            return None

        @staticmethod
        def booleans():
            return None

        @staticmethod
        def one_of(*args):
            return None

        @staticmethod
        def none():
            return None


@pytest.fixture
def biz_logger():
    """Create a BizLogger instance for testing."""
    return get_biz_logger("test.bizlog")


@pytest.fixture
def log_capture():
    """Create a log capture context manager."""
    return LogCapture("test.bizlog")


class TestBizLoggerEmojiOutput:
    """基础 emoji 与格式输出测试。"""

    def test_ok_method_outputs_checkmark_emoji(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.ok("test message")
        output = log_capture.get_output()
        assert "✅" in output, "ok() should output ✅ emoji"
        assert "test message" in output, "Message should be preserved"

    def test_warn_method_outputs_warning_emoji(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.warning("test warning")
        output = log_capture.get_output()
        assert "⚠️" in output, "warn() should output ⚠️ emoji"
        assert "test warning" in output, "Message should be preserved"

    def test_fail_method_outputs_cross_emoji(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.fail("test failure")
        output = log_capture.get_output()
        assert "❌" in output, "fail() should output ❌ emoji"
        assert "test failure" in output, "Message should be preserved"

    def test_info_method_outputs_info_emoji(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.info("test info")
        output = log_capture.get_output()
        assert "ℹ️" in output, "info() should output ℹ️ emoji"
        assert "test info" in output, "Message should be preserved"

    def test_step_method_outputs_step_format(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.step("test step")
        output = log_capture.get_output()
        assert "步骤" in output or "第" in output, "step() should output step prefix"
        assert "test step" in output, "Message should be preserved"

    def test_group_start_outputs_play_emoji(self, biz_logger, log_capture):
        with log_capture:
            with biz_logger.group("test group"):
                pass
        output = log_capture.get_output()
        assert "▶️" in output, "group() should output ▶️ emoji at start"
        assert "test group" in output, "Group title should be preserved"

    def test_ok_method_normalizes_conflicting_emoji_prefix(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.ok("❌ conflict")
        output = log_capture.get_output()
        assert "✅" in output
        assert "❌ conflict" not in output

    def test_warn_method_normalizes_conflicting_emoji_prefix(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.warning("✅ conflict")
        output = log_capture.get_output()
        assert "⚠️" in output
        assert "✅ conflict" not in output

    def test_fail_method_normalizes_conflicting_emoji_prefix(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.fail("ℹ️ conflict")
        output = log_capture.get_output()
        assert "❌" in output
        assert "ℹ️ conflict" not in output

    def test_info_method_normalizes_conflicting_emoji_prefix(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.info("⚠️ conflict")
        output = log_capture.get_output()
        assert "ℹ️" in output
        assert "⚠️ conflict" not in output

    @pytest.mark.parametrize(
        ("method_name", "msg", "expected_marker"),
        [
            ("ok", "\r0", "✅"),
            ("warning", "\r0", "⚠️"),
            ("fail", "\r0", "❌"),
            ("info", "\r0", "ℹ️"),
            ("ok", "\x1f0", "✅"),
            ("warning", "\x1f0", "⚠️"),
            ("fail", "\x1f0", "❌"),
            ("info", "\x1f0", "ℹ️"),
            ("ok", "\x850", "✅"),
            ("info", "\x850", "ℹ️"),
        ],
    )
    def test_marker_injection_preserves_control_prefixed_messages(self, biz_logger, log_capture, method_name: str, msg: str, expected_marker: str):
        with log_capture:
            getattr(biz_logger, method_name)(msg)
        output = log_capture.get_output()
        assert expected_marker in output
        assert msg in output, f"{method_name} should preserve control-prefixed message, got: {output!r}"


class TestBizLoggerKVParameters:
    """基础 kv 透传测试。"""

    def test_ok_with_kv_parameters(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.ok("success", user_id=123, action="test")
        output = log_capture.get_output()
        assert "✅" in output
        assert "success" in output

    def test_warn_with_kv_parameters(self, biz_logger, log_capture):
        with log_capture:
            biz_logger.warning("warning", reason="test_reason")
        output = log_capture.get_output()
        assert "⚠️" in output
        assert "warning" in output

    def test_fail_with_exception(self, biz_logger, log_capture):
        exc = ValueError("test error")
        with log_capture:
            biz_logger.fail("failure", exc=exc)
        output = log_capture.get_output()
        assert "❌" in output
        assert "failure" in output


if HAS_HYPOTHESIS:
    _BIZLOG_PREFIX_MARKERS = ("✅", "⚠", "⚠️", "❌", "▶", "▶️", "ℹ", "ℹ️")

    def _no_bizlog_prefix(text: str) -> bool:
        return not str(text).lstrip().startswith(_BIZLOG_PREFIX_MARKERS)

    valid_message_strategy = st.text(min_size=1, max_size=200).filter(lambda x: x.strip() and "\x00" not in x and _no_bizlog_prefix(x))

    def _message_visible_in_output(msg: str, output: str) -> bool:
        """Whether message content is preserved in rendered bizlog output."""
        if msg[:1] in {" ", "\t"}:
            return msg.lstrip(" \t") in output
        return msg in output

    valid_identifier_strategy = st.text(alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_-"), min_size=1, max_size=50).filter(
        lambda x: x.strip() == x and len(x) > 0
    )

    # 方法签名参数 + logging 兼容参数（extra / exc_info 会被先 pop 掉，不进 record.kv）
    _RESERVED_KV_KEYS = {"kind", "kv", "exc", "count", "i", "total", "msg", "level", "domain", "action", "group_title", "extra", "exc_info"}

    valid_kv_strategy = st.dictionaries(
        keys=st.text(min_size=1, max_size=20).filter(lambda x: x.isidentifier() and x not in _RESERVED_KV_KEYS),
        values=st.one_of(
            st.text(max_size=50).filter(lambda x: "\x00" not in x),
            st.integers(min_value=-10000, max_value=10000),
            st.floats(allow_nan=False, allow_infinity=False, min_value=-1e6, max_value=1e6),
            st.booleans(),
            st.none(),
        ),
        max_size=5,
    )

    def test_valid_kv_strategy_excludes_context_manager_signature_keys():
        assert {"domain", "action", "group_title"}.issubset(_RESERVED_KV_KEYS)

    def _bizlog_intercepted_kv_keys() -> set[str]:
        """BizLogger 方法先从 **kv 里 pop 走的键（logging 兼容参数），它们不会进 record.kv。"""
        keys: set[str] = set()
        for node in ast.walk(ast.parse(inspect.getsource(bizlog_module))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "pop"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "kv"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                keys.add(node.args[0].value)
        return keys

    def test_valid_kv_strategy_excludes_keys_bizlog_pops_from_kv():
        # hypothesis 会把被测模块里的字符串常量当作生成值，于是 "extra" / "exc_info" 会被造成 kv 键；
        # fail()/info() 等先把它们 pop 掉，属性测试再断言「每个键都进了 record.kv」就会偶发失败。
        intercepted = _bizlog_intercepted_kv_keys()
        assert {"extra", "exc_info"} <= intercepted, "扫描没找到 kv.pop 调用，检查 bizlog.py 的写法是否变了"
        assert intercepted <= _RESERVED_KV_KEYS
