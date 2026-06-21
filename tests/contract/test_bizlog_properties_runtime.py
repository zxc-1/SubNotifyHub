from __future__ import annotations

import logging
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
    valid_identifier_strategy = shared.valid_identifier_strategy
    valid_kv_strategy = shared.valid_kv_strategy
    valid_message_strategy = shared.valid_message_strategy

    class TestDetailEnvControlPropertyBased:
        """Property 12: detail 环境变量控制

        **Feature: business-log-optimization, Property 12: detail 环境变量控制**
        **Validates: Requirements 4.3**

        For any log message, when BIZ_DETAIL environment variable is not set or empty,
        detail() and detail_step() methods should not output logs; when set to "1" or
        "true", they should output logs.
        """

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_detail_disabled_when_env_not_set(self, msg: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For any message, when BIZ_DETAIL is not set, detail() should not output.
            """
            import os
            from unittest.mock import patch

            assume(msg.strip())

            logger = get_biz_logger("test.property.detail_not_set")
            capture = LogCapture("test.property.detail_not_set")

            env = {k: v for k, v in os.environ.items() if k != "BIZ_DETAIL"}
            with patch.dict(os.environ, env, clear=True):
                with capture:
                    logger.detail(msg)

            output = capture.get_output()
            assert output.strip() == "", f"detail() should not output when BIZ_DETAIL is not set, got: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_detail_disabled_when_env_empty(self, msg: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For any message, when BIZ_DETAIL is empty string, detail() should not output.
            """
            import os
            from unittest.mock import patch

            assume(msg.strip())

            logger = get_biz_logger("test.property.detail_empty")
            capture = LogCapture("test.property.detail_empty")

            with patch.dict(os.environ, {"BIZ_DETAIL": ""}, clear=False):
                with capture:
                    logger.detail(msg)

            output = capture.get_output()
            assert output.strip() == "", f"detail() should not output when BIZ_DETAIL is empty, got: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_detail_enabled_when_env_is_1(self, msg: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For any message, when BIZ_DETAIL is "1", detail() should output the message.
            """
            import os
            from unittest.mock import patch

            assume(msg.strip())

            logger = get_biz_logger("test.property.detail_1")
            capture = LogCapture("test.property.detail_1")

            with patch.dict(os.environ, {"BIZ_DETAIL": "1"}, clear=False):
                with capture:
                    logger.detail(msg)

            output = capture.get_output()
            assert msg in output, f"detail() should output message when BIZ_DETAIL='1', got: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_detail_enabled_when_env_is_true(self, msg: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For any message, when BIZ_DETAIL is "true", detail() should output the message.
            """
            import os
            from unittest.mock import patch

            assume(msg.strip())

            logger = get_biz_logger("test.property.detail_true")
            capture = LogCapture("test.property.detail_true")

            with patch.dict(os.environ, {"BIZ_DETAIL": "true"}, clear=False):
                with capture:
                    logger.detail(msg)

            output = capture.get_output()
            assert msg in output, f"detail() should output message when BIZ_DETAIL='true', got: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_detail_step_disabled_when_env_not_set(self, msg: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For any message, when BIZ_DETAIL is not set, detail_step() should not output.
            """
            import os
            from unittest.mock import patch

            assume(msg.strip())

            logger = get_biz_logger("test.property.detail_step_not_set")
            capture = LogCapture("test.property.detail_step_not_set")

            env = {k: v for k, v in os.environ.items() if k != "BIZ_DETAIL"}
            with patch.dict(os.environ, env, clear=True):
                with capture:
                    logger.detail_step(msg, i=1, total=3)

            output = capture.get_output()
            assert output.strip() == "", f"detail_step() should not output when BIZ_DETAIL is not set, got: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            i=st.integers(min_value=1, max_value=100),
            total=st.integers(min_value=1, max_value=100),
        )
        def test_detail_step_enabled_when_env_is_1(self, msg: str, i: int, total: int):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For any message, when BIZ_DETAIL is "1", detail_step() should output with step format.
            """
            import os
            from unittest.mock import patch

            assume(msg.strip())
            assume(i <= total)

            logger = get_biz_logger("test.property.detail_step_1")
            capture = LogCapture("test.property.detail_step_1")

            with patch.dict(os.environ, {"BIZ_DETAIL": "1"}, clear=False):
                with capture:
                    logger.detail_step(msg, i=i, total=total)

            output = capture.get_output()
            expected_prefix = f"第{i}步/共{total}步"
            assert expected_prefix in output, f"detail_step() should output step format when BIZ_DETAIL='1', got: {output!r}"
            assert msg in output, f"detail_step() should output message when BIZ_DETAIL='1', got: {output!r}"

        @settings(max_examples=100)
        @given(env_value=st.sampled_from(["yes", "y", "on", "all", "YES", "TRUE", "On", "ALL"]))
        def test_detail_enabled_with_various_truthy_values(self, env_value: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For various truthy values of BIZ_DETAIL, detail() should output.
            """
            import os
            from unittest.mock import patch

            msg = "test detail message"
            logger = get_biz_logger("test.property.detail_truthy")
            capture = LogCapture("test.property.detail_truthy")

            with patch.dict(os.environ, {"BIZ_DETAIL": env_value}, clear=False):
                with capture:
                    logger.detail(msg)

            output = capture.get_output()
            assert msg in output, f"detail() should output when BIZ_DETAIL='{env_value}', got: {output!r}"

        @settings(max_examples=100)
        @given(env_value=st.sampled_from(["0", "false", "no", "off", "FALSE", "NO", "Off"]))
        def test_detail_disabled_with_various_falsy_values(self, env_value: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For various falsy values of BIZ_DETAIL, detail() should not output.
            """
            import os
            from unittest.mock import patch

            msg = "test detail message"
            logger = get_biz_logger("test.property.detail_falsy")
            capture = LogCapture("test.property.detail_falsy")

            with patch.dict(os.environ, {"BIZ_DETAIL": env_value}, clear=False):
                with capture:
                    logger.detail(msg)

            output = capture.get_output()
            assert output.strip() == "", f"detail() should not output when BIZ_DETAIL='{env_value}', got: {output!r}"

        @settings(max_examples=100)
        @given(domain=valid_identifier_strategy)
        def test_detail_enabled_with_domain_filter(self, domain: str):
            """
            Feature: business-log-optimization, Property 12: detail 环境变量控制

            For any domain, when BIZ_DETAIL is set to that domain, detail() should
            output only when the current phase matches.
            """
            import os
            from unittest.mock import patch

            from core.logging import set_phase

            assume(domain.strip())
            assume(domain.lower() not in {"0", "false", "no", "n", "off"})

            msg = "test detail message"
            logger = get_biz_logger("test.property.detail_domain")
            capture = LogCapture("test.property.detail_domain")

            with patch.dict(os.environ, {"BIZ_DETAIL": domain}, clear=False):
                with set_phase(domain):
                    with capture:
                        logger.detail(msg)

            output = capture.get_output()
            assert msg in output, f"detail() should output when BIZ_DETAIL='{domain}' and phase matches, got: {output!r}"

    class TestFailExceptionRecordingPropertyBased:
        """Property 17: fail() 异常记录

        **Feature: business-log-optimization, Property 17: fail() 异常记录**
        **Validates: Requirements 8.1**

        For any exception object passed to fail() method's exc parameter,
        the log record should contain the exception type and message,
        and exc_info should be set to enable stack trace output.
        """

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, exc_msg=valid_message_strategy)
        def test_fail_with_exception_contains_exception_type(self, msg: str, exc_msg: str):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For any exception, fail() should include the exception type in the log.
            """
            assume(msg.strip())
            assume(exc_msg.strip())

            logger = get_biz_logger("test.property.fail_exc_type")
            captured_records = []

            class RecordCapturingHandler(logging.Handler):
                def emit(self, record):
                    captured_records.append(record)

            handler = RecordCapturingHandler()
            handler.setLevel(logging.DEBUG)
            test_logger = logging.getLogger("test.property.fail_exc_type")
            original_handlers = test_logger.handlers[:]
            test_logger.handlers = [handler]
            test_logger.setLevel(logging.DEBUG)

            try:
                exc = ValueError(exc_msg)
                logger.fail(msg, exc=exc)

                assert len(captured_records) == 1, f"Should capture exactly 1 record, got {len(captured_records)}"
                record = captured_records[0]

                assert record.exc_info is not None, "exc_info should be set when exception is provided"

                exc_type, exc_value, exc_tb = record.exc_info
                assert exc_type is ValueError, f"Exception type should be ValueError, got {exc_type}"
                assert exc_value is exc, "Exception value should be the provided exception"

                kv = getattr(record, "kv", {})
                assert "err" in kv, f"kv should contain 'err' field, got: {kv}"
                assert "ValueError" in kv["err"], f"err field should contain exception type, got: {kv['err']}"
                assert exc_msg in kv["err"], f"err field should contain exception message, got: {kv['err']}"
            finally:
                test_logger.handlers = original_handlers

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, exc_msg=valid_message_strategy)
        def test_fail_with_exception_contains_exception_message(self, msg: str, exc_msg: str):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For any exception, fail() should include the exception message in the log.
            """
            assume(msg.strip())
            assume(exc_msg.strip())

            logger = get_biz_logger("test.property.fail_exc_msg")
            captured_records = []

            class RecordCapturingHandler(logging.Handler):
                def emit(self, record):
                    captured_records.append(record)

            handler = RecordCapturingHandler()
            handler.setLevel(logging.DEBUG)
            test_logger = logging.getLogger("test.property.fail_exc_msg")
            original_handlers = test_logger.handlers[:]
            test_logger.handlers = [handler]
            test_logger.setLevel(logging.DEBUG)

            try:
                exc = RuntimeError(exc_msg)
                logger.fail(msg, exc=exc)

                assert len(captured_records) == 1
                record = captured_records[0]

                kv = getattr(record, "kv", {})
                assert "err" in kv, "kv should contain 'err' field"
                assert exc_msg in kv["err"], f"err field should contain exception message '{exc_msg}', got: {kv['err']}"
            finally:
                test_logger.handlers = original_handlers

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_fail_with_various_exception_types(self, msg: str):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For various exception types, fail() should correctly record the type.
            """
            assume(msg.strip())

            exception_types = [
                ValueError("value error"),
                TypeError("type error"),
                RuntimeError("runtime error"),
                KeyError("key error"),
                IndexError("index error"),
                AttributeError("attribute error"),
                IOError("io error"),
            ]

            for exc in exception_types:
                logger = get_biz_logger(f"test.property.fail_exc_types_{type(exc).__name__}")
                captured_records = []

                class RecordCapturingHandler(logging.Handler):
                    def emit(self, record, *, _captured=captured_records):
                        _captured.append(record)

                handler = RecordCapturingHandler()
                handler.setLevel(logging.DEBUG)
                test_logger = logging.getLogger(f"test.property.fail_exc_types_{type(exc).__name__}")
                original_handlers = test_logger.handlers[:]
                test_logger.handlers = [handler]
                test_logger.setLevel(logging.DEBUG)

                try:
                    captured_records.clear()
                    logger.fail(msg, exc=exc)

                    assert len(captured_records) == 1
                    record = captured_records[0]

                    assert record.exc_info is not None
                    exc_type, exc_value, _ = record.exc_info
                    assert exc_type is type(exc), f"Exception type should be {type(exc)}, got {exc_type}"

                    kv = getattr(record, "kv", {})
                    assert type(exc).__name__ in kv.get("err", ""), f"err should contain {type(exc).__name__}, got: {kv.get('err')}"
                finally:
                    test_logger.handlers = original_handlers

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, exc_msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_fail_with_exception_and_kv_parameters(self, msg: str, exc_msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For any exception with additional kv parameters, both should be recorded.
            """
            assume(msg.strip())
            assume(exc_msg.strip())

            logger = get_biz_logger("test.property.fail_exc_kv")
            captured_records = []

            class RecordCapturingHandler(logging.Handler):
                def emit(self, record):
                    captured_records.append(record)

            handler = RecordCapturingHandler()
            handler.setLevel(logging.DEBUG)
            test_logger = logging.getLogger("test.property.fail_exc_kv")
            original_handlers = test_logger.handlers[:]
            test_logger.handlers = [handler]
            test_logger.setLevel(logging.DEBUG)

            try:
                exc = ValueError(exc_msg)
                logger.fail(msg, exc=exc, **kv)

                assert len(captured_records) == 1
                record = captured_records[0]

                assert record.exc_info is not None

                record_kv = getattr(record, "kv", {})
                assert "err" in record_kv, "kv should contain 'err' field"

                for k, v in kv.items():
                    if v is not None:
                        renamed_key = {
                            "kind": "user_kind",
                            "kv": "user_kv",
                            "exc": "user_exc",
                            "count": "user_count",
                        }.get(k, k)
                        assert renamed_key in record_kv, f"kv should contain key '{renamed_key}' (original: '{k}'), got: {record_kv}"
            finally:
                test_logger.handlers = original_handlers

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_fail_without_exception_has_no_exc_info(self, msg: str):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For fail() without exception, exc_info should not be set.
            """
            assume(msg.strip())

            logger = get_biz_logger("test.property.fail_no_exc")
            captured_records = []

            class RecordCapturingHandler(logging.Handler):
                def emit(self, record):
                    captured_records.append(record)

            handler = RecordCapturingHandler()
            handler.setLevel(logging.DEBUG)
            test_logger = logging.getLogger("test.property.fail_no_exc")
            original_handlers = test_logger.handlers[:]
            test_logger.handlers = [handler]
            test_logger.setLevel(logging.DEBUG)

            try:
                logger.fail(msg)

                assert len(captured_records) == 1
                record = captured_records[0]

                assert record.exc_info is None or record.exc_info == (None, None, None), (
                    f"exc_info should be None when no exception is provided, got: {record.exc_info}"
                )

                kv = getattr(record, "kv", {})
                assert "err" not in kv, f"kv should not contain 'err' when no exception, got: {kv}"
            finally:
                test_logger.handlers = original_handlers

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, exc_msg=valid_message_strategy)
        def test_fail_exception_traceback_is_preserved(self, msg: str, exc_msg: str):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For any exception with traceback, fail() should preserve the traceback.
            """
            assume(msg.strip())
            assume(exc_msg.strip())

            logger = get_biz_logger("test.property.fail_exc_tb")
            captured_records = []

            class RecordCapturingHandler(logging.Handler):
                def emit(self, record):
                    captured_records.append(record)

            handler = RecordCapturingHandler()
            handler.setLevel(logging.DEBUG)
            test_logger = logging.getLogger("test.property.fail_exc_tb")
            original_handlers = test_logger.handlers[:]
            test_logger.handlers = [handler]
            test_logger.setLevel(logging.DEBUG)

            try:
                try:
                    raise ValueError(exc_msg)
                except ValueError as e:
                    exc_with_tb = e

                logger.fail(msg, exc=exc_with_tb)

                assert len(captured_records) == 1
                record = captured_records[0]

                assert record.exc_info is not None
                exc_type, exc_value, exc_tb = record.exc_info

                assert exc_type is ValueError
                assert exc_value is exc_with_tb
                assert exc_tb is not None, "Traceback should be preserved"
            finally:
                test_logger.handlers = original_handlers

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_fail_outputs_cross_emoji_with_exception(self, msg: str):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For any exception, fail() should still output ❌ emoji in the message.
            """
            assume(msg.strip())

            logger = get_biz_logger("test.property.fail_exc_emoji")
            capture = LogCapture("test.property.fail_exc_emoji")

            exc = ValueError("test error")

            with capture:
                logger.fail(msg, exc=exc)

            output = capture.get_output()
            assert "❌" in output, f"fail() with exception should output ❌ emoji, got: {output}"
            assert msg in output, f"fail() should preserve message, got: {output}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, exc_msg=valid_message_strategy)
        def test_fail_exception_err_format(self, msg: str, exc_msg: str):
            """
            Feature: business-log-optimization, Property 17: fail() 异常记录

            For any exception, the 'err' field should follow "ExceptionType: message" format.
            """
            assume(msg.strip())
            assume(exc_msg.strip())

            logger = get_biz_logger("test.property.fail_exc_format")
            captured_records = []

            class RecordCapturingHandler(logging.Handler):
                def emit(self, record):
                    captured_records.append(record)

            handler = RecordCapturingHandler()
            handler.setLevel(logging.DEBUG)
            test_logger = logging.getLogger("test.property.fail_exc_format")
            original_handlers = test_logger.handlers[:]
            test_logger.handlers = [handler]
            test_logger.setLevel(logging.DEBUG)

            try:
                exc = ValueError(exc_msg)
                logger.fail(msg, exc=exc)

                assert len(captured_records) == 1
                record = captured_records[0]

                kv = getattr(record, "kv", {})
                err_field = kv.get("err", "")

                expected_format = f"ValueError: {exc_msg}"
                assert err_field == expected_format, f"err field should be '{expected_format}', got: '{err_field}'"
            finally:
                test_logger.handlers = original_handlers

    class TestWarnThrottlePropertyBased:
        """Property 19: warn() 节流

        **Feature: business-log-optimization, Property 19: warn() 节流**
        **Validates: Requirements 9.1**

        For any consecutive warn() calls with the same reason field,
        when BIZ_THROTTLE_REASON is enabled, only the first call within
        the BIZ_THROTTLE_SECONDS time window should output a log.
        """

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, reason=valid_identifier_strategy)
        def test_warn_throttle_first_call_always_outputs(self, msg: str, reason: str):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            For any message and reason, the first warn() call should always output.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map

            assume(msg.strip())
            assume(reason.strip())

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_first")
            capture = LogCapture("test.property.warn_throttle_first")

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "1", "BIZ_THROTTLE_SECONDS": "30"}, clear=False):
                with capture:
                    logger.warning(msg, reason=reason)

            output = capture.get_output()
            assert "⚠️" in output, f"First warn() should output ⚠️ emoji, got: {output!r}"
            assert _message_visible_in_output(msg, output), f"First warn() should output message, got: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            reason=valid_identifier_strategy,
            call_count=st.integers(min_value=2, max_value=10),
        )
        def test_warn_throttle_subsequent_calls_suppressed(self, msg: str, reason: str, call_count: int):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            For any consecutive warn() calls with the same reason within the throttle window,
            only the first call should output a log.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map, set_phase

            assume(msg.strip())
            assume(reason.strip())

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_suppress")
            unique_phase = f"test_phase_{reason}"

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "1", "BIZ_THROTTLE_SECONDS": "3600"}, clear=False):
                with set_phase(unique_phase):
                    capture1 = LogCapture("test.property.warn_throttle_suppress")
                    with capture1:
                        logger.warning(msg, reason=reason)
                    output1 = capture1.get_output()

                    for i in range(call_count - 1):
                        capture_n = LogCapture("test.property.warn_throttle_suppress")
                        with capture_n:
                            logger.warning(msg, reason=reason)
                        output_n = capture_n.get_output()

                        assert output_n.strip() == "", f"Call {i + 2} should be suppressed, got: {output_n!r}"

            assert "⚠️" in output1, f"First warn() should output, got: {output1!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, reason1=valid_identifier_strategy, reason2=valid_identifier_strategy)
        def test_warn_throttle_different_reasons_not_suppressed(self, msg: str, reason1: str, reason2: str):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            For warn() calls with different reasons, each should output independently.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map, set_phase

            assume(msg.strip())
            assume(reason1.strip())
            assume(reason2.strip())
            assume(reason1 != reason2)

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_diff_reason")

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "1", "BIZ_THROTTLE_SECONDS": "3600"}, clear=False):
                with set_phase("test_phase"):
                    capture1 = LogCapture("test.property.warn_throttle_diff_reason")
                    with capture1:
                        logger.warning(msg, reason=reason1)
                    output1 = capture1.get_output()

                    capture2 = LogCapture("test.property.warn_throttle_diff_reason")
                    with capture2:
                        logger.warning(msg, reason=reason2)
                    output2 = capture2.get_output()

            assert "⚠️" in output1, f"First reason should output, got: {output1!r}"
            assert "⚠️" in output2, f"Different reason should also output, got: {output2!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, reason=valid_identifier_strategy)
        def test_warn_without_reason_not_throttled(self, msg: str, reason: str):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            For warn() calls without reason parameter, throttling should not apply.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map

            assume(msg.strip())

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_no_reason")

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "1", "BIZ_THROTTLE_SECONDS": "3600"}, clear=False):
                outputs = []
                for i in range(3):
                    capture = LogCapture("test.property.warn_no_reason")
                    with capture:
                        logger.warning(f"{msg}_{i}")
                    outputs.append(capture.get_output())

            for i, output in enumerate(outputs):
                assert "⚠️" in output, f"Call {i + 1} without reason should output, got: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, reason=valid_identifier_strategy)
        def test_warn_throttle_disabled_when_env_is_falsy(self, msg: str, reason: str):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            When BIZ_THROTTLE_REASON is set to a falsy value (0, false, no),
            throttling should not apply.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map

            assume(msg.strip())
            assume(reason.strip())

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_disabled")

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "0"}, clear=False):
                outputs = []
                for i in range(3):
                    capture = LogCapture("test.property.warn_throttle_disabled")
                    with capture:
                        logger.warning(f"{msg}_{i}", reason=reason)
                    outputs.append(capture.get_output())

            for i, output in enumerate(outputs):
                assert "⚠️" in output, f"Call {i + 1} should output when throttle disabled, got: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, reason=valid_identifier_strategy)
        def test_warn_throttle_enabled_by_default_when_env_not_set(self, msg: str, reason: str):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            When BIZ_THROTTLE_REASON is not set or empty, throttling is enabled by default.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map, set_phase

            assume(msg.strip())
            assume(reason.strip())

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_default")

            env = {k: v for k, v in os.environ.items() if k not in ("BIZ_THROTTLE_REASON",)}
            env["BIZ_THROTTLE_SECONDS"] = "3600"

            with patch.dict(os.environ, env, clear=True):
                with set_phase("test_phase"):
                    capture1 = LogCapture("test.property.warn_throttle_default")
                    with capture1:
                        logger.warning(msg, reason=reason)
                    output1 = capture1.get_output()

                    capture2 = LogCapture("test.property.warn_throttle_default")
                    with capture2:
                        logger.warning(msg, reason=reason)
                    output2 = capture2.get_output()

            assert "⚠️" in output1, f"First call should output, got: {output1!r}"
            assert output2.strip() == "", f"Second call should be suppressed by default throttling, got: {output2!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            reason=valid_identifier_strategy,
            phase1=valid_identifier_strategy,
            phase2=valid_identifier_strategy,
        )
        def test_warn_throttle_different_phases_not_suppressed(self, msg: str, reason: str, phase1: str, phase2: str):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            For warn() calls with the same reason but different phases, each should output.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map, set_phase

            assume(msg.strip())
            assume(reason.strip())
            assume(phase1.strip())
            assume(phase2.strip())
            assume(phase1 != phase2)

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_diff_phase")

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "1", "BIZ_THROTTLE_SECONDS": "3600"}, clear=False):
                with set_phase(phase1):
                    capture1 = LogCapture("test.property.warn_throttle_diff_phase")
                    with capture1:
                        logger.warning(msg, reason=reason)
                    output1 = capture1.get_output()

                with set_phase(phase2):
                    capture2 = LogCapture("test.property.warn_throttle_diff_phase")
                    with capture2:
                        logger.warning(msg, reason=reason)
                    output2 = capture2.get_output()

            assert "⚠️" in output1, f"First phase should output, got: {output1!r}"
            assert "⚠️" in output2, f"Different phase should also output, got: {output2!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            reason=valid_identifier_strategy,
            throttle_seconds=st.integers(min_value=1, max_value=60),
        )
        def test_warn_throttle_respects_custom_seconds(self, msg: str, reason: str, throttle_seconds: int):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            For any BIZ_THROTTLE_SECONDS value, throttling should use that window.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map, set_phase

            assume(msg.strip())
            assume(reason.strip())

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_seconds")

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "1", "BIZ_THROTTLE_SECONDS": str(throttle_seconds)}, clear=False):
                with set_phase("test_phase"):
                    capture1 = LogCapture("test.property.warn_throttle_seconds")
                    with capture1:
                        logger.warning(msg, reason=reason)
                    output1 = capture1.get_output()

                    capture2 = LogCapture("test.property.warn_throttle_seconds")
                    with capture2:
                        logger.warning(msg, reason=reason)
                    output2 = capture2.get_output()

            assert "⚠️" in output1, f"First call should output, got: {output1!r}"
            assert output2.strip() == "", f"Second call should be suppressed, got: {output2!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, reason=valid_identifier_strategy)
        def test_warn_throttle_counter_still_incremented(self, msg: str, reason: str):
            """
            Feature: business-log-optimization, Property 19: warn() 节流

            Even when warn() is throttled, the counter should still be incremented.
            """
            import os
            from unittest.mock import patch

            from core.logging import _throttle_map, set_phase

            assume(msg.strip())
            assume(reason.strip())

            _throttle_map.clear()

            logger = get_biz_logger("test.property.warn_throttle_counter")

            with patch.dict(os.environ, {"BIZ_THROTTLE_REASON": "1", "BIZ_THROTTLE_SECONDS": "3600"}, clear=False):
                with set_phase("test_phase"):
                    with logger.group("test_group"):
                        for _i in range(5):
                            logger.warning(msg, reason=reason)

                        from core.logging import _top

                        ent = _top()
                        if ent:
                            skip_count = ent.get("skip", 0)
                            assert skip_count == 5, f"Skip counter should be 5, got: {skip_count}"
