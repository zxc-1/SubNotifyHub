from __future__ import annotations

from typing import Any, Dict

from tests.contract import test_bizlog_properties as shared

HAS_HYPOTHESIS = shared.HAS_HYPOTHESIS
LogCapture = shared.LogCapture
assume = shared.assume
get_biz_logger = shared.get_biz_logger
given = shared.given
settings = shared.settings
st = shared.st

if HAS_HYPOTHESIS:
    _message_visible_in_output = shared._message_visible_in_output
    valid_kv_strategy = shared.valid_kv_strategy
    valid_message_strategy = shared.valid_message_strategy

    class TestBizLoggerPropertyBased:
        """Property-based tests for BizLogger methods."""

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_ok_always_contains_checkmark(self, msg: str):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message, ok() should always output ✅ emoji.
            """
            assume(msg.strip())
            logger = get_biz_logger("test.property.ok")
            capture = LogCapture("test.property.ok")

            with capture:
                logger.ok(msg)

            output = capture.get_output()
            assert "✅" in output, f"ok() should contain ✅ for message: {msg!r}"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_warn_always_contains_warning_emoji(self, msg: str):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message, warn() should always output ⚠️ emoji.
            """
            assume(msg.strip())
            logger = get_biz_logger("test.property.warn")
            capture = LogCapture("test.property.warn")

            with capture:
                logger.warning(msg)

            output = capture.get_output()
            assert "⚠️" in output, f"warn() should contain ⚠️ for message: {msg!r}"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_fail_always_contains_cross_emoji(self, msg: str):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message, fail() should always output ❌ emoji.
            """
            assume(msg.strip())
            logger = get_biz_logger("test.property.fail")
            capture = LogCapture("test.property.fail")

            with capture:
                logger.fail(msg)

            output = capture.get_output()
            assert "❌" in output, f"fail() should contain ❌ for message: {msg!r}"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_info_always_contains_info_emoji(self, msg: str):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message, info() should always output ℹ️ emoji.
            """
            assume(msg.strip())
            logger = get_biz_logger("test.property.info")
            capture = LogCapture("test.property.info")

            with capture:
                logger.info(msg)

            output = capture.get_output()
            assert "ℹ️" in output, f"info() should contain ℹ️ for message: {msg!r}"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_ok_preserves_message_with_kv(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message and kv parameters, ok() should preserve
            the message content and include ✅ emoji.
            """
            assume(msg.strip())
            logger = get_biz_logger("test.property.ok_kv")
            capture = LogCapture("test.property.ok_kv")

            with capture:
                logger.ok(msg, **kv)

            output = capture.get_output()
            assert "✅" in output, "ok() should contain ✅"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_warn_preserves_message_with_kv(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message and kv parameters, warn() should preserve
            the message content and include ⚠️ emoji.
            """
            assume(msg.strip())
            kv_filtered = {k: v for k, v in kv.items() if k != "reason"}

            logger = get_biz_logger("test.property.warn_kv")
            capture = LogCapture("test.property.warn_kv")

            with capture:
                logger.warning(msg, **kv_filtered)

            output = capture.get_output()
            assert "⚠️" in output, "warn() should contain ⚠️"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_fail_preserves_message_with_kv(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message and kv parameters, fail() should preserve
            the message content and include ❌ emoji.
            """
            assume(msg.strip())
            logger = get_biz_logger("test.property.fail_kv")
            capture = LogCapture("test.property.fail_kv")

            with capture:
                logger.fail(msg, **kv)

            output = capture.get_output()
            assert "❌" in output, "fail() should contain ❌"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_info_preserves_message_with_kv(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 1: BizLogger 方法输出正确的 emoji 和格式

            For any valid message and kv parameters, info() should preserve
            the message content and include ℹ️ emoji.
            """
            assume(msg.strip())
            logger = get_biz_logger("test.property.info_kv")
            capture = LogCapture("test.property.info_kv")

            with capture:
                logger.info(msg, **kv)

            output = capture.get_output()
            assert "ℹ️" in output, "info() should contain ℹ️"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

    class TestStepFormatPropertyBased:
        """Property 10: step() 步骤格式

        **Feature: business-log-optimization, Property 10: step() 步骤格式**
        **Validates: Requirements 4.1**

        For any i and total parameters, step() method should output
        "第{i}步/共{total}步" format prefix.
        """

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=1000),
            total=st.integers(min_value=1, max_value=1000),
        )
        def test_step_with_i_and_total_outputs_correct_format(self, msg: str, i: int, total: int):
            """
            Feature: business-log-optimization, Property 10: step() 步骤格式

            For any valid i and total, step() should output "第{i}步/共{total}步" format.
            """
            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.step_format")
            capture = LogCapture("test.property.step_format")

            with capture:
                logger.step(msg, i=i, total=total)

            output = capture.get_output()
            expected_prefix = f"第{i}步/共{total}步"
            assert expected_prefix in output, f"step() should contain '{expected_prefix}', got: {output!r}"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, i=st.integers(min_value=1, max_value=1000))
        def test_step_with_only_i_outputs_step_number(self, msg: str, i: int):
            """
            Feature: business-log-optimization, Property 10: step() 步骤格式

            For any valid i (without total), step() should output "第{i}步" format.
            """
            assume(msg.strip())

            logger = get_biz_logger("test.property.step_i_only")
            capture = LogCapture("test.property.step_i_only")

            with capture:
                logger.step(msg, i=i)

            output = capture.get_output()
            expected_prefix = f"第{i}步 "
            assert expected_prefix in output, f"step() should contain '{expected_prefix}', got: {output!r}"
            assert f"第{i}步/共" not in output, "step() should not contain '共' when total is not provided"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_step_without_i_outputs_generic_prefix(self, msg: str):
            """
            Feature: business-log-optimization, Property 10: step() 步骤格式

            For any message without i/total, step() should output "步骤" prefix.
            """
            assume(msg.strip())

            logger = get_biz_logger("test.property.step_no_i")
            capture = LogCapture("test.property.step_no_i")

            with capture:
                logger.step(msg)

            output = capture.get_output()
            assert "步骤 " in output, f"step() should contain '步骤 ' prefix, got: {output!r}"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=1000),
            total=st.integers(min_value=1, max_value=1000),
            kv=valid_kv_strategy,
        )
        def test_step_preserves_kv_parameters(self, msg: str, i: int, total: int, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 10: step() 步骤格式

            For any valid parameters, step() should preserve message and format.
            """
            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.step_kv")
            capture = LogCapture("test.property.step_kv")

            with capture:
                logger.step(msg, i=i, total=total, **kv)

            output = capture.get_output()
            expected_prefix = f"第{i}步/共{total}步"
            assert expected_prefix in output, f"step() should contain '{expected_prefix}'"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

    class TestItemMethodsPropertyBased:
        """Property 11: item 方法序号输出

        **Feature: business-log-optimization, Property 11: item 方法序号输出**
        **Validates: Requirements 4.2**

        For any i and total parameters, ok_item(), warn_item(), fail_item()
        methods should output logs containing "({i}/{total})" format.
        """

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=100),
            total=st.integers(min_value=1, max_value=100),
        )
        def test_ok_item_outputs_sequence_format(self, msg: str, i: int, total: int):
            """
            Feature: business-log-optimization, Property 11: item 方法序号输出

            For any valid i and total, ok_item() should output "({i}/{total})" format.
            """
            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.ok_item")
            capture = LogCapture("test.property.ok_item")

            with capture:
                logger.ok_item(msg, i=i, total=total)

            output = capture.get_output()
            expected_seq = f"({i}/{total})"
            assert expected_seq in output, f"ok_item() should contain '{expected_seq}', got: {output!r}"
            assert "✅" in output, "ok_item() should contain ✅ emoji"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=100),
            total=st.integers(min_value=1, max_value=100),
        )
        def test_warn_item_outputs_sequence_format(self, msg: str, i: int, total: int):
            """
            Feature: business-log-optimization, Property 11: item 方法序号输出

            For any valid i and total, warn_item() should output "({i}/{total})" format.
            """
            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.warn_item")
            capture = LogCapture("test.property.warn_item")

            with capture:
                logger.warn_item(msg, i=i, total=total)

            output = capture.get_output()
            expected_seq = f"({i}/{total})"
            assert expected_seq in output, f"warn_item() should contain '{expected_seq}', got: {output!r}"
            assert "⚠️" in output, "warn_item() should contain ⚠️ emoji"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=100),
            total=st.integers(min_value=1, max_value=100),
        )
        def test_fail_item_outputs_sequence_format(self, msg: str, i: int, total: int):
            """
            Feature: business-log-optimization, Property 11: item 方法序号输出

            For any valid i and total, fail_item() should output "({i}/{total})" format.
            """
            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.fail_item")
            capture = LogCapture("test.property.fail_item")

            with capture:
                logger.fail_item(msg, i=i, total=total)

            output = capture.get_output()
            expected_seq = f"({i}/{total})"
            assert expected_seq in output, f"fail_item() should contain '{expected_seq}', got: {output!r}"
            assert "❌" in output, "fail_item() should contain ❌ emoji"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=100),
            total=st.integers(min_value=1, max_value=100),
            kv=valid_kv_strategy,
        )
        def test_ok_item_preserves_kv_parameters(self, msg: str, i: int, total: int, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 11: item 方法序号输出

            For any valid parameters, ok_item() should preserve message and format with kv.
            """
            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.ok_item_kv")
            capture = LogCapture("test.property.ok_item_kv")

            with capture:
                logger.ok_item(msg, i=i, total=total, **kv)

            output = capture.get_output()
            expected_seq = f"({i}/{total})"
            assert expected_seq in output, f"ok_item() should contain '{expected_seq}'"
            assert "✅" in output, "ok_item() should contain ✅ emoji"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=100),
            total=st.integers(min_value=1, max_value=100),
        )
        def test_fail_item_with_exception(self, msg: str, i: int, total: int):
            """
            Feature: business-log-optimization, Property 11: item 方法序号输出

            For any valid parameters, fail_item() with exception should still output correct format.
            """
            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.fail_item_exc")
            capture = LogCapture("test.property.fail_item_exc")
            exc = ValueError("test error")

            with capture:
                logger.fail_item(msg, i=i, total=total, exc=exc)

            output = capture.get_output()
            expected_seq = f"({i}/{total})"
            assert expected_seq in output, f"fail_item() should contain '{expected_seq}'"
            assert "❌" in output, "fail_item() should contain ❌ emoji"
            assert _message_visible_in_output(msg, output), f"Message should be preserved: {msg!r}, output: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=100),
            total=st.integers(min_value=1, max_value=100),
        )
        def test_all_item_methods_consistent_format(self, msg: str, i: int, total: int):
            """
            Feature: business-log-optimization, Property 11: item 方法序号输出

            For any valid parameters, all item methods should use consistent "({i}/{total})" format.
            """
            assume(msg.strip())
            assume(i <= total)

            expected_seq = f"({i}/{total})"

            logger_ok = get_biz_logger("test.property.item_consistent_ok")
            capture_ok = LogCapture("test.property.item_consistent_ok")
            with capture_ok:
                logger_ok.ok_item(msg, i=i, total=total)
            output_ok = capture_ok.get_output()

            logger_warn = get_biz_logger("test.property.item_consistent_warn")
            capture_warn = LogCapture("test.property.item_consistent_warn")
            with capture_warn:
                logger_warn.warn_item(msg, i=i, total=total)
            output_warn = capture_warn.get_output()

            logger_fail = get_biz_logger("test.property.item_consistent_fail")
            capture_fail = LogCapture("test.property.item_consistent_fail")
            with capture_fail:
                logger_fail.fail_item(msg, i=i, total=total)
            output_fail = capture_fail.get_output()

            assert expected_seq in output_ok, f"ok_item() should contain '{expected_seq}'"
            assert expected_seq in output_warn, f"warn_item() should contain '{expected_seq}'"
            assert expected_seq in output_fail, f"fail_item() should contain '{expected_seq}'"
