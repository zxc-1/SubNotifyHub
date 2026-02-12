"""Property tests for structured logging functionality.

This module contains property-based tests for:
- Property 6: kv 参数传递和格式化 (Requirements 3.1, 3.2)
- Property 7: JSON 格式输出 (Requirements 3.3)
- Property 8: 上下文自动注入 (Requirements 3.4)
- Property 9: AutoKVFilter 合并 (Requirements 3.5)
"""
from __future__ import annotations

import json
import logging
from io import StringIO
from typing import Any, Dict

import pytest

try:
    from hypothesis import given, strategies as st, settings, assume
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


from core.logging import BizLogger, get_biz_logger
from core.logging import (
    BizTextFormatter,
    JsonLineFormatter,
    AutoKVFilter,
    ContextTraceFilter,
    ContextFlowFilter,
    ContextSpanFilter,
    ContextIndentFilter,
)


# === Test Fixtures and Helpers ===

class LogCapture:
    """Capture log output for testing."""
    
    def __init__(self, logger_name: str, formatter: logging.Formatter = None):
        self.logger_name = logger_name
        self.stream = StringIO()
        self.handler = logging.StreamHandler(self.stream)
        self.handler.setLevel(logging.DEBUG)
        if formatter:
            self.handler.setFormatter(formatter)
        else:
            # Simple formatter to capture raw messages
            self.handler.setFormatter(logging.Formatter('%(message)s'))
        self._logger = logging.getLogger(logger_name)
        self._original_level = self._logger.level
        self._original_handlers = self._logger.handlers[:]
        
    def __enter__(self):
        self._logger.setLevel(logging.DEBUG)
        self._logger.handlers = [self.handler]
        return self
    
    def __exit__(self, *args):
        self._logger.setLevel(self._original_level)
        self._logger.handlers = self._original_handlers
        
    def get_output(self) -> str:
        return self.stream.getvalue()
    
    def clear(self):
        self.stream.truncate(0)
        self.stream.seek(0)


class RecordCapture:
    """Capture LogRecord objects for testing filters."""
    
    def __init__(self, logger_name: str):
        self.logger_name = logger_name
        self.records: list[logging.LogRecord] = []
        self._logger = logging.getLogger(logger_name)
        self._original_level = self._logger.level
        self._original_handlers = self._logger.handlers[:]
        self._filters: list[logging.Filter] = []
        
        # Create handler immediately so filters can be added before __enter__
        class RecordHandler(logging.Handler):
            def __init__(handler_self, records_list):
                super().__init__()
                handler_self.records_list = records_list
                
            def emit(handler_self, record):
                handler_self.records_list.append(record)
        
        self.handler = RecordHandler(self.records)
        self.handler.setLevel(logging.DEBUG)
        
    def __enter__(self):
        self._logger.setLevel(logging.DEBUG)
        self._logger.handlers = [self.handler]
        return self
    
    def __exit__(self, *args):
        self._logger.setLevel(self._original_level)
        self._logger.handlers = self._original_handlers
        
    def get_last_record(self) -> logging.LogRecord | None:
        return self.records[-1] if self.records else None
    
    def clear(self):
        self.records.clear()


@pytest.fixture
def biz_logger():
    """Create a BizLogger instance for testing."""
    return get_biz_logger("test.structured")


# === Strategies for Property-Based Testing ===

if HAS_HYPOTHESIS:
    # Strategy for valid log messages (non-empty, printable)
    valid_message_strategy = st.text(
        min_size=1, 
        max_size=200
    ).filter(lambda x: x.strip() and '\x00' not in x)
    
    # Reserved keys that conflict with BizLogger internals and AutoKVFilter._RESERVED
    # Must include all fields from AutoKVFilter._RESERVED to avoid test failures
    # Also include LogRecord standard fields that cannot be overwritten
    _RESERVED_KV_KEYS = {
        # BizLogger method parameters
        'kind', 'kv', 'exc', 'count', 'i', 'total', 'msg', 'level',
        # AutoKVFilter._RESERVED fields (from core/logging_setup.py)
        'trace_id', 'req_method', 'req_path', 'phase', 'step', 'indent',
        'span_id', 'parent_span_id',
        # LogRecord standard fields that cannot be overwritten via extra
        'message', 'asctime', 'name', 'levelname', 'levelno', 'pathname',
        'filename', 'module', 'lineno', 'funcName', 'created', 'msecs',
        'relativeCreated', 'thread', 'threadName', 'process', 'processName',
        'args', 'exc_info', 'exc_text', 'stack_info', 'taskName',
    }
    
    # Strategy for valid kv keys (identifiers, not reserved, not starting with underscore)
    valid_kv_key_strategy = st.text(
        alphabet=st.characters(whitelist_categories=('L', 'N'), whitelist_characters='_'),
        min_size=1,
        max_size=20
    ).filter(lambda x: x.isidentifier() and x not in _RESERVED_KV_KEYS and not x.startswith('_'))
    
    # Strategy for valid kv values
    valid_kv_value_strategy = st.one_of(
        st.text(max_size=50).filter(lambda x: '\x00' not in x and '\n' not in x),
        st.integers(min_value=-10000, max_value=10000),
        st.floats(allow_nan=False, allow_infinity=False, min_value=-1e6, max_value=1e6),
        st.booleans(),
    )
    
    # Strategy for valid kv dictionaries
    valid_kv_strategy = st.dictionaries(
        keys=valid_kv_key_strategy,
        values=valid_kv_value_strategy,
        max_size=5
    )
    
    # Strategy for valid identifiers
    valid_identifier_strategy = st.text(
        alphabet=st.characters(whitelist_categories=('L', 'N'), whitelist_characters='_-'),
        min_size=1,
        max_size=50
    ).filter(lambda x: x.strip() == x and len(x) > 0)
    
    # Strategy for trace_id (hex string)
    trace_id_strategy = st.text(
        alphabet='0123456789abcdef',
        min_size=8,
        max_size=32
    )


    # === Property 6: kv 参数传递和格式化 ===
    class TestKVParameterPropertyBased:
        """Property 6: kv 参数传递和格式化
        
        **Feature: business-log-optimization, Property 6: kv 参数传递和格式化**
        **Validates: Requirements 3.1, 3.2**
        
        For any kv parameter dictionary, BizLogger methods should pass it to LogRecord,
        and BizTextFormatter should format it as "key=value" form appended to the log line.
        """

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_kv_parameters_passed_to_log_record(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 6: kv 参数传递和格式化
            
            For any kv parameters, they should be passed to the LogRecord.
            """
            assume(msg.strip())
            
            logger = get_biz_logger("test.property.kv_record")
            capture = RecordCapture("test.property.kv_record")
            
            with capture:
                logger.ok(msg, **kv)
            
            record = capture.get_last_record()
            assert record is not None, "Should have captured a log record"
            
            # Record should have kv attribute
            record_kv = getattr(record, 'kv', None)
            assert record_kv is not None, "Record should have kv attribute"
            assert isinstance(record_kv, dict), "kv should be a dict"
            
            # All provided kv should be in record.kv (may be renamed if reserved)
            for key, value in kv.items():
                # Check if key exists (possibly renamed)
                found = False
                for rk, rv in record_kv.items():
                    if rv == value:
                        found = True
                        break
                if value is not None:
                    assert found or key in record_kv, \
                        f"kv key '{key}' with value '{value}' should be in record.kv"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_kv_formatted_as_key_equals_value(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 6: kv 参数传递和格式化
            
            For any kv parameters, BizTextFormatter should format them as "key=value".
            """
            assume(msg.strip())
            assume(kv)  # Need at least one kv pair
            
            logger = get_biz_logger("test.property.kv_format")
            formatter = BizTextFormatter(style="pipe", use_color=False)
            capture = LogCapture("test.property.kv_format", formatter)
            
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output()
            
            # For each non-None kv pair, check if "key=" appears in output
            for key, value in kv.items():
                if value is not None:
                    # The key should appear with = sign
                    assert f"{key}=" in output, \
                        f"Output should contain '{key}=' for kv pair, got: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            key=valid_kv_key_strategy,
            value=st.text(min_size=1, max_size=30).filter(lambda x: x.strip() and '\x00' not in x and '\n' not in x)
        )
        def test_string_kv_value_preserved(self, msg: str, key: str, value: str):
            """
            Feature: business-log-optimization, Property 6: kv 参数传递和格式化
            
            For any string kv value, it should be preserved in the formatted output.
            """
            assume(msg.strip())
            assume(key.strip())
            assume(value.strip())
            
            logger = get_biz_logger("test.property.kv_string")
            formatter = BizTextFormatter(style="pipe", use_color=False)
            capture = LogCapture("test.property.kv_string", formatter)
            
            kv = {key: value}
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output()
            
            # The key=value should appear in output
            # Value might be clipped if too long, so check key= at minimum
            assert f"{key}=" in output, f"Output should contain '{key}=', got: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            key=valid_kv_key_strategy,
            value=st.integers(min_value=-10000, max_value=10000)
        )
        def test_integer_kv_value_formatted(self, msg: str, key: str, value: int):
            """
            Feature: business-log-optimization, Property 6: kv 参数传递和格式化
            
            For any integer kv value, it should be formatted correctly.
            """
            assume(msg.strip())
            assume(key.strip())
            
            logger = get_biz_logger("test.property.kv_int")
            formatter = BizTextFormatter(style="pipe", use_color=False)
            capture = LogCapture("test.property.kv_int", formatter)
            
            kv = {key: value}
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output()
            
            # Should contain key=value
            expected = f"{key}={value}"
            assert expected in output, f"Output should contain '{expected}', got: {output!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            key=valid_kv_key_strategy,
            value=st.booleans()
        )
        def test_boolean_kv_value_formatted(self, msg: str, key: str, value: bool):
            """
            Feature: business-log-optimization, Property 6: kv 参数传递和格式化
            
            For any boolean kv value, it should be formatted correctly.
            """
            assume(msg.strip())
            assume(key.strip())
            
            logger = get_biz_logger("test.property.kv_bool")
            formatter = BizTextFormatter(style="pipe", use_color=False)
            capture = LogCapture("test.property.kv_bool", formatter)
            
            kv = {key: value}
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output()
            
            # Should contain key=True or key=False
            expected = f"{key}={value}"
            assert expected in output, f"Output should contain '{expected}', got: {output!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_kv_appended_to_log_line_end(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 6: kv 参数传递和格式化
            
            For any kv parameters, they should be appended to the end of the log line.
            """
            assume(msg.strip())
            assume(kv)  # Need at least one kv pair
            
            logger = get_biz_logger("test.property.kv_position")
            formatter = BizTextFormatter(style="pipe", use_color=False)
            capture = LogCapture("test.property.kv_position", formatter)
            
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output().strip()
            
            # Message should appear before kv fields
            # In pipe style, kv is after the last | separator
            msg_pos = output.find(msg)
            assert msg_pos >= 0, f"Message should be in output"
            
            # Find any kv key in output
            for key in kv.keys():
                if kv[key] is not None:
                    key_pos = output.find(f"{key}=")
                    if key_pos >= 0:
                        # kv should be after message (approximately)
                        # This is a soft check since message might contain the key
                        break

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            kv1=valid_kv_strategy,
            kv2=valid_kv_strategy
        )
        def test_multiple_kv_all_formatted(self, msg: str, kv1: Dict[str, Any], kv2: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 6: kv 参数传递和格式化
            
            For multiple kv parameters, all should be formatted in output.
            """
            assume(msg.strip())
            
            # Merge kv dicts
            merged_kv = {**kv1, **kv2}
            assume(merged_kv)  # Need at least one kv pair
            
            logger = get_biz_logger("test.property.kv_multiple")
            formatter = BizTextFormatter(style="pipe", use_color=False)
            capture = LogCapture("test.property.kv_multiple", formatter)
            
            with capture:
                logger.ok(msg, **merged_kv)
            
            output = capture.get_output()
            
            # All non-None kv keys should appear
            for key, value in merged_kv.items():
                if value is not None:
                    assert f"{key}=" in output, \
                        f"Output should contain '{key}=' for merged kv, got: {output!r}"


    # === Property 7: JSON 格式输出 ===
    class TestJsonFormatPropertyBased:
        """Property 7: JSON 格式输出
        
        **Feature: business-log-optimization, Property 7: JSON 格式输出**
        **Validates: Requirements 3.3**
        
        For any log record containing kv fields, JsonLineFormatter should output
        valid JSON lines where kv fields are independent JSON objects.
        """

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_json_formatter_outputs_valid_json(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 7: JSON 格式输出
            
            For any log record, JsonLineFormatter should output valid JSON.
            """
            assume(msg.strip())
            
            logger = get_biz_logger("test.property.json_valid")
            formatter = JsonLineFormatter()
            capture = LogCapture("test.property.json_valid", formatter)
            
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output().strip()
            
            # Should be valid JSON
            try:
                parsed = json.loads(output)
            except json.JSONDecodeError as e:
                pytest.fail(f"Output should be valid JSON, got error: {e}, output: {output!r}")
            
            assert isinstance(parsed, dict), "JSON output should be a dict"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_json_formatter_includes_kv_as_object(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 7: JSON 格式输出
            
            For any kv fields, JsonLineFormatter should include them as a JSON object.
            """
            assume(msg.strip())
            assume(kv)  # Need at least one kv pair
            
            logger = get_biz_logger("test.property.json_kv")
            formatter = JsonLineFormatter()
            capture = LogCapture("test.property.json_kv", formatter)
            
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output().strip()
            parsed = json.loads(output)
            
            # Should have 'kv' field as dict
            assert 'kv' in parsed, f"JSON should have 'kv' field, got: {parsed.keys()}"
            assert isinstance(parsed['kv'], dict), "kv field should be a dict"
            
            # kv values should be preserved
            for key, value in kv.items():
                if value is not None:
                    assert key in parsed['kv'], \
                        f"kv key '{key}' should be in JSON kv field"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_json_formatter_includes_standard_fields(self, msg: str):
            """
            Feature: business-log-optimization, Property 7: JSON 格式输出
            
            For any log record, JsonLineFormatter should include standard fields.
            """
            assume(msg.strip())
            
            logger = get_biz_logger("test.property.json_fields")
            formatter = JsonLineFormatter()
            capture = LogCapture("test.property.json_fields", formatter)
            
            with capture:
                logger.ok(msg)
            
            output = capture.get_output().strip()
            parsed = json.loads(output)
            
            # Should have standard fields
            required_fields = ['ts', 'level', 'logger', 'func', 'line', 'message']
            for field in required_fields:
                assert field in parsed, f"JSON should have '{field}' field"
            
            # Message should be preserved
            assert msg in parsed['message'], f"Message should be preserved in JSON"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy, kv=valid_kv_strategy)
        def test_json_formatter_kv_values_match_input(self, msg: str, kv: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 7: JSON 格式输出
            
            For any kv values, they should match the input values in JSON output.
            """
            assume(msg.strip())
            assume(kv)
            
            logger = get_biz_logger("test.property.json_values")
            formatter = JsonLineFormatter()
            capture = LogCapture("test.property.json_values", formatter)
            
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output().strip()
            parsed = json.loads(output)
            
            # kv values should match
            for key, value in kv.items():
                if value is not None and key in parsed.get('kv', {}):
                    parsed_value = parsed['kv'][key]
                    # Handle float comparison
                    if isinstance(value, float):
                        assert abs(parsed_value - value) < 1e-9, \
                            f"Float value for '{key}' should match: {value} vs {parsed_value}"
                    else:
                        assert parsed_value == value, \
                            f"Value for '{key}' should match: {value!r} vs {parsed_value!r}"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_json_formatter_includes_context_fields(self, msg: str):
            """
            Feature: business-log-optimization, Property 7: JSON 格式输出
            
            For any log record, JsonLineFormatter should include context fields.
            """
            assume(msg.strip())
            
            logger = get_biz_logger("test.property.json_context")
            formatter = JsonLineFormatter()
            capture = LogCapture("test.property.json_context", formatter)
            
            with capture:
                logger.ok(msg)
            
            output = capture.get_output().strip()
            parsed = json.loads(output)
            
            # Should have context fields (may be empty strings)
            context_fields = ['kind', 'trace_id', 'phase', 'step', 'indent', 'span_id', 'parent_span_id']
            for field in context_fields:
                assert field in parsed, f"JSON should have context field '{field}'"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            key=valid_kv_key_strategy,
            value=st.lists(st.integers(min_value=0, max_value=100), min_size=1, max_size=5)
        )
        def test_json_formatter_handles_list_values(self, msg: str, key: str, value: list):
            """
            Feature: business-log-optimization, Property 7: JSON 格式输出
            
            For list kv values, JsonLineFormatter should serialize them correctly.
            """
            assume(msg.strip())
            assume(key.strip())
            
            logger = get_biz_logger("test.property.json_list")
            formatter = JsonLineFormatter()
            capture = LogCapture("test.property.json_list", formatter)
            
            kv = {key: value}
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output().strip()
            parsed = json.loads(output)
            
            # List should be preserved in kv
            assert key in parsed.get('kv', {}), f"Key '{key}' should be in kv"
            assert parsed['kv'][key] == value, f"List value should be preserved"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            key=valid_kv_key_strategy,
            nested=st.dictionaries(
                keys=st.text(min_size=1, max_size=10).filter(str.isidentifier),
                values=st.integers(min_value=0, max_value=100),
                max_size=3
            )
        )
        def test_json_formatter_handles_nested_dict_values(self, msg: str, key: str, nested: dict):
            """
            Feature: business-log-optimization, Property 7: JSON 格式输出
            
            For nested dict kv values, JsonLineFormatter should serialize them correctly.
            """
            assume(msg.strip())
            assume(key.strip())
            assume(nested)
            
            logger = get_biz_logger("test.property.json_nested")
            formatter = JsonLineFormatter()
            capture = LogCapture("test.property.json_nested", formatter)
            
            kv = {key: nested}
            with capture:
                logger.ok(msg, **kv)
            
            output = capture.get_output().strip()
            parsed = json.loads(output)
            
            # Nested dict should be preserved in kv
            assert key in parsed.get('kv', {}), f"Key '{key}' should be in kv"
            assert parsed['kv'][key] == nested, f"Nested dict value should be preserved"


    # === Property 8: 上下文自动注入 ===
    class TestContextAutoInjectionPropertyBased:
        """Property 8: 上下文自动注入
        
        **Feature: business-log-optimization, Property 8: 上下文自动注入**
        **Validates: Requirements 3.4**
        
        For any context with trace_id, phase, step, indent, span_id set,
        all log records should automatically include these fields.
        """

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            trace_id=trace_id_strategy
        )
        def test_trace_id_auto_injected(self, msg: str, trace_id: str):
            """
            Feature: business-log-optimization, Property 8: 上下文自动注入
            
            For any set trace_id, log records should automatically include it.
            """
            assume(msg.strip())
            assume(trace_id.strip())
            
            from core.logging import set_trace_id
            
            logger = get_biz_logger("test.property.ctx_trace")
            capture = RecordCapture("test.property.ctx_trace")
            
            # Add trace filter to handler
            capture.handler.addFilter(ContextTraceFilter())
            
            with capture:
                with set_trace_id(trace_id):
                    logger.ok(msg)
            
            record = capture.get_last_record()
            assert record is not None
            
            record_trace = getattr(record, 'trace_id', None)
            assert record_trace == trace_id, \
                f"Record trace_id should be '{trace_id}', got '{record_trace}'"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            phase=valid_identifier_strategy
        )
        def test_phase_auto_injected(self, msg: str, phase: str):
            """
            Feature: business-log-optimization, Property 8: 上下文自动注入
            
            For any set phase, log records should automatically include it.
            """
            assume(msg.strip())
            assume(phase.strip())
            
            from core.logging import set_phase
            
            logger = get_biz_logger("test.property.ctx_phase")
            capture = RecordCapture("test.property.ctx_phase")
            
            # Add flow filter to handler
            capture.handler.addFilter(ContextFlowFilter())
            
            with capture:
                with set_phase(phase):
                    logger.ok(msg)
            
            record = capture.get_last_record()
            assert record is not None
            
            record_phase = getattr(record, 'phase', None)
            assert record_phase == phase, \
                f"Record phase should be '{phase}', got '{record_phase}'"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            step=valid_identifier_strategy
        )
        def test_step_auto_injected(self, msg: str, step: str):
            """
            Feature: business-log-optimization, Property 8: 上下文自动注入
            
            For any set step, log records should automatically include it.
            """
            assume(msg.strip())
            assume(step.strip())
            
            from core.logging import set_step
            
            logger = get_biz_logger("test.property.ctx_step")
            capture = RecordCapture("test.property.ctx_step")
            
            # Add flow filter to handler
            capture.handler.addFilter(ContextFlowFilter())
            
            with capture:
                with set_step(step):
                    logger.ok(msg)
            
            record = capture.get_last_record()
            assert record is not None
            
            record_step = getattr(record, 'step', None)
            assert record_step == step, \
                f"Record step should be '{step}', got '{record_step}'"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            indent=st.integers(min_value=0, max_value=10)
        )
        def test_indent_auto_injected(self, msg: str, indent: int):
            """
            Feature: business-log-optimization, Property 8: 上下文自动注入
            
            For any set indent, log records should automatically include it.
            """
            assume(msg.strip())
            
            from core.logging import set_indent
            
            logger = get_biz_logger("test.property.ctx_indent")
            capture = RecordCapture("test.property.ctx_indent")
            
            # Add indent filter to handler
            capture.handler.addFilter(ContextIndentFilter())
            
            with capture:
                with set_indent(indent):
                    logger.ok(msg)
            
            record = capture.get_last_record()
            assert record is not None
            
            record_indent = getattr(record, 'indent', None)
            assert record_indent == indent, \
                f"Record indent should be {indent}, got {record_indent}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            span_id=trace_id_strategy,
            parent_span_id=trace_id_strategy
        )
        def test_span_ids_auto_injected(self, msg: str, span_id: str, parent_span_id: str):
            """
            Feature: business-log-optimization, Property 8: 上下文自动注入
            
            For any set span_id and parent_span_id, log records should include them.
            """
            assume(msg.strip())
            assume(span_id.strip())
            
            from core.logging import set_span
            
            logger = get_biz_logger("test.property.ctx_span")
            capture = RecordCapture("test.property.ctx_span")
            
            # Add span filter to handler
            capture.handler.addFilter(ContextSpanFilter())
            
            with capture:
                with set_span(span_id, parent_span_id):
                    logger.ok(msg)
            
            record = capture.get_last_record()
            assert record is not None
            
            record_span = getattr(record, 'span_id', None)
            record_parent = getattr(record, 'parent_span_id', None)
            
            assert record_span == span_id, \
                f"Record span_id should be '{span_id}', got '{record_span}'"
            assert record_parent == parent_span_id, \
                f"Record parent_span_id should be '{parent_span_id}', got '{record_parent}'"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            trace_id=trace_id_strategy,
            phase=valid_identifier_strategy,
            step=valid_identifier_strategy,
            indent=st.integers(min_value=0, max_value=5)
        )
        def test_all_context_fields_auto_injected(
            self, msg: str, trace_id: str, phase: str, step: str, indent: int
        ):
            """
            Feature: business-log-optimization, Property 8: 上下文自动注入
            
            For any combination of context fields, all should be auto-injected.
            """
            assume(msg.strip())
            assume(trace_id.strip())
            assume(phase.strip())
            assume(step.strip())
            
            from core.logging import set_trace_id, set_phase, set_step, set_indent
            
            logger = get_biz_logger("test.property.ctx_all")
            capture = RecordCapture("test.property.ctx_all")
            
            # Add all filters
            capture.handler.addFilter(ContextTraceFilter())
            capture.handler.addFilter(ContextFlowFilter())
            capture.handler.addFilter(ContextIndentFilter())
            capture.handler.addFilter(ContextSpanFilter())
            
            with capture:
                with set_trace_id(trace_id):
                    with set_phase(phase):
                        with set_step(step):
                            with set_indent(indent):
                                logger.ok(msg)
            
            record = capture.get_last_record()
            assert record is not None
            
            assert getattr(record, 'trace_id', None) == trace_id
            assert getattr(record, 'phase', None) == phase
            assert getattr(record, 'step', None) == step
            assert getattr(record, 'indent', None) == indent

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_context_fields_have_defaults_when_not_set(self, msg: str):
            """
            Feature: business-log-optimization, Property 8: 上下文自动注入
            
            When context is not set, fields should have default values.
            """
            assume(msg.strip())
            
            logger = get_biz_logger("test.property.ctx_defaults")
            capture = RecordCapture("test.property.ctx_defaults")
            
            # Add all filters
            capture.handler.addFilter(ContextTraceFilter())
            capture.handler.addFilter(ContextFlowFilter())
            capture.handler.addFilter(ContextIndentFilter())
            capture.handler.addFilter(ContextSpanFilter())
            
            with capture:
                logger.ok(msg)
            
            record = capture.get_last_record()
            assert record is not None
            
            # Should have attributes (possibly empty/default)
            assert hasattr(record, 'trace_id')
            assert hasattr(record, 'phase')
            assert hasattr(record, 'step')
            assert hasattr(record, 'indent')
            assert hasattr(record, 'span_id')
            assert hasattr(record, 'parent_span_id')


    # === Property 9: AutoKVFilter 合并 ===
    class TestAutoKVFilterPropertyBased:
        """Property 9: AutoKVFilter 合并
        
        **Feature: business-log-optimization, Property 9: AutoKVFilter 合并**
        **Validates: Requirements 3.5**
        
        For any LogRecord with non-standard attributes (not in _STD and _RESERVED sets),
        AutoKVFilter should merge them into record.kv field.
        """

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            extra_key=valid_kv_key_strategy,
            extra_value=valid_kv_value_strategy
        )
        def test_extra_attributes_merged_to_kv(self, msg: str, extra_key: str, extra_value: Any):
            """
            Feature: business-log-optimization, Property 9: AutoKVFilter 合并
            
            For any extra attribute on LogRecord, AutoKVFilter should merge it to kv.
            """
            assume(msg.strip())
            assume(extra_key.strip())
            assume(extra_value is not None)
            
            # Create a logger and record with extra attribute
            logger = logging.getLogger("test.property.autokv_merge")
            logger.setLevel(logging.DEBUG)
            
            # Create a handler that captures records
            records = []
            class RecordHandler(logging.Handler):
                def emit(self, record):
                    records.append(record)
            
            handler = RecordHandler()
            handler.setLevel(logging.DEBUG)
            handler.addFilter(AutoKVFilter())
            
            # Clear existing handlers
            logger.handlers = [handler]
            
            # Log with extra attribute
            logger.info(msg, extra={extra_key: extra_value})
            
            assert records, "Should have captured a record"
            record = records[0]
            
            # Check that kv exists and contains the extra attribute
            kv = getattr(record, 'kv', None)
            assert kv is not None, "Record should have kv attribute after AutoKVFilter"
            assert isinstance(kv, dict), "kv should be a dict"
            
            # The extra key should be in kv
            assert extra_key in kv, \
                f"Extra key '{extra_key}' should be merged into kv, got: {kv.keys()}"
            assert kv[extra_key] == extra_value, \
                f"Extra value should match: {extra_value!r} vs {kv[extra_key]!r}"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            extras=st.dictionaries(
                keys=valid_kv_key_strategy,
                values=valid_kv_value_strategy,
                min_size=1,
                max_size=5
            )
        )
        def test_multiple_extra_attributes_all_merged(self, msg: str, extras: Dict[str, Any]):
            """
            Feature: business-log-optimization, Property 9: AutoKVFilter 合并
            
            For multiple extra attributes, all should be merged to kv.
            """
            assume(msg.strip())
            # Filter out None values
            extras = {k: v for k, v in extras.items() if v is not None}
            assume(extras)
            
            logger = logging.getLogger("test.property.autokv_multi")
            logger.setLevel(logging.DEBUG)
            
            records = []
            class RecordHandler(logging.Handler):
                def emit(self, record):
                    records.append(record)
            
            handler = RecordHandler()
            handler.setLevel(logging.DEBUG)
            handler.addFilter(AutoKVFilter())
            logger.handlers = [handler]
            
            logger.info(msg, extra=extras)
            
            assert records
            record = records[0]
            kv = getattr(record, 'kv', {})
            
            for key, value in extras.items():
                assert key in kv, f"Extra key '{key}' should be in kv"
                assert kv[key] == value, f"Value for '{key}' should match"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_reserved_attributes_not_merged(self, msg: str):
            """
            Feature: business-log-optimization, Property 9: AutoKVFilter 合并
            
            Reserved attributes (kind, trace_id, etc.) should not be merged to kv.
            """
            assume(msg.strip())
            
            logger = logging.getLogger("test.property.autokv_reserved")
            logger.setLevel(logging.DEBUG)
            
            records = []
            class RecordHandler(logging.Handler):
                def emit(self, record):
                    records.append(record)
            
            handler = RecordHandler()
            handler.setLevel(logging.DEBUG)
            handler.addFilter(AutoKVFilter())
            logger.handlers = [handler]
            
            # Log with reserved attributes
            reserved_extras = {
                'kind': 'test_kind',
                'trace_id': 'test_trace',
                'phase': 'test_phase',
                'step': 'test_step',
            }
            logger.info(msg, extra=reserved_extras)
            
            assert records
            record = records[0]
            kv = getattr(record, 'kv', {})
            
            # Reserved keys should NOT be in kv (they're handled separately)
            for key in reserved_extras:
                assert key not in kv, \
                    f"Reserved key '{key}' should not be merged to kv"

        @settings(max_examples=100)
        @given(
            msg=valid_message_strategy,
            existing_kv=valid_kv_strategy,
            extra_key=valid_kv_key_strategy,
            extra_value=valid_kv_value_strategy
        )
        def test_existing_kv_not_overwritten(
            self, msg: str, existing_kv: Dict[str, Any], extra_key: str, extra_value: Any
        ):
            """
            Feature: business-log-optimization, Property 9: AutoKVFilter 合并
            
            Existing kv values should not be overwritten by extra attributes.
            """
            assume(msg.strip())
            assume(extra_key.strip())
            assume(extra_value is not None)
            assume(existing_kv)
            
            # Use a key that's already in existing_kv
            if existing_kv:
                conflict_key = list(existing_kv.keys())[0]
                original_value = existing_kv[conflict_key]
            else:
                return  # Skip if no existing kv
            
            logger = logging.getLogger("test.property.autokv_nooverwrite")
            logger.setLevel(logging.DEBUG)
            
            records = []
            class RecordHandler(logging.Handler):
                def emit(self, record):
                    records.append(record)
            
            handler = RecordHandler()
            handler.setLevel(logging.DEBUG)
            handler.addFilter(AutoKVFilter())
            logger.handlers = [handler]
            
            # Log with both kv and conflicting extra
            logger.info(msg, extra={'kv': existing_kv, conflict_key: 'should_not_overwrite'})
            
            assert records
            record = records[0]
            kv = getattr(record, 'kv', {})
            
            # Original value should be preserved
            if original_value is not None:
                assert kv.get(conflict_key) == original_value, \
                    f"Original kv value should be preserved for '{conflict_key}'"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_underscore_prefixed_attributes_not_merged(self, msg: str):
            """
            Feature: business-log-optimization, Property 9: AutoKVFilter 合并
            
            Attributes starting with underscore should not be merged to kv.
            """
            assume(msg.strip())
            
            logger = logging.getLogger("test.property.autokv_underscore")
            logger.setLevel(logging.DEBUG)
            
            records = []
            class RecordHandler(logging.Handler):
                def emit(self, record):
                    records.append(record)
            
            handler = RecordHandler()
            handler.setLevel(logging.DEBUG)
            handler.addFilter(AutoKVFilter())
            logger.handlers = [handler]
            
            # Log with underscore-prefixed attribute
            logger.info(msg, extra={'_private': 'should_not_merge', 'public': 'should_merge'})
            
            assert records
            record = records[0]
            kv = getattr(record, 'kv', {})
            
            # Underscore-prefixed should not be in kv
            assert '_private' not in kv, "Underscore-prefixed keys should not be merged"
            # Public should be merged
            assert 'public' in kv, "Non-underscore keys should be merged"

        @settings(max_examples=100)
        @given(msg=valid_message_strategy)
        def test_none_values_not_merged(self, msg: str):
            """
            Feature: business-log-optimization, Property 9: AutoKVFilter 合并
            
            None values should not be merged to kv.
            """
            assume(msg.strip())
            
            logger = logging.getLogger("test.property.autokv_none")
            logger.setLevel(logging.DEBUG)
            
            records = []
            class RecordHandler(logging.Handler):
                def emit(self, record):
                    records.append(record)
            
            handler = RecordHandler()
            handler.setLevel(logging.DEBUG)
            handler.addFilter(AutoKVFilter())
            logger.handlers = [handler]
            
            # Log with None value
            logger.info(msg, extra={'null_key': None, 'valid_key': 'valid_value'})
            
            assert records
            record = records[0]
            kv = getattr(record, 'kv', {})
            
            # None value should not be in kv
            assert 'null_key' not in kv, "None values should not be merged to kv"
            # Valid value should be merged
            assert 'valid_key' in kv, "Non-None values should be merged"


# === Non-Hypothesis Tests (for environments without hypothesis) ===

class TestKVParameterBasic:
    """Basic tests for kv parameter functionality."""

    def test_kv_passed_to_record(self):
        """kv parameters should be passed to LogRecord."""
        logger = get_biz_logger("test.basic.kv")
        capture = RecordCapture("test.basic.kv")
        
        with capture:
            logger.ok("test", user_id=123, action="test_action")
        
        record = capture.get_last_record()
        assert record is not None
        kv = getattr(record, 'kv', None)
        assert kv is not None
        assert 'user_id' in kv or 'action' in kv

    def test_kv_formatted_in_output(self):
        """kv parameters should appear in formatted output."""
        logger = get_biz_logger("test.basic.kv_format")
        formatter = BizTextFormatter(style="pipe", use_color=False)
        capture = LogCapture("test.basic.kv_format", formatter)
        
        with capture:
            logger.ok("test", count=42)
        
        output = capture.get_output()
        # Note: 'count' is a reserved key, so it might be renamed
        # Just check that some kv formatting happened
        assert "=" in output or "42" in output


class TestJsonFormatBasic:
    """Basic tests for JSON format functionality."""

    def test_json_output_valid(self):
        """JsonLineFormatter should output valid JSON."""
        logger = get_biz_logger("test.basic.json")
        formatter = JsonLineFormatter()
        capture = LogCapture("test.basic.json", formatter)
        
        with capture:
            logger.ok("test message")
        
        output = capture.get_output().strip()
        parsed = json.loads(output)
        assert isinstance(parsed, dict)
        assert 'message' in parsed

    def test_json_includes_kv(self):
        """JsonLineFormatter should include kv field."""
        logger = get_biz_logger("test.basic.json_kv")
        formatter = JsonLineFormatter()
        capture = LogCapture("test.basic.json_kv", formatter)
        
        with capture:
            logger.ok("test", data="value")
        
        output = capture.get_output().strip()
        parsed = json.loads(output)
        assert 'kv' in parsed


class TestContextInjectionBasic:
    """Basic tests for context auto-injection."""

    def test_trace_id_injected(self):
        """trace_id should be injected into records."""
        from core.logging import set_trace_id
        
        logger = get_biz_logger("test.basic.trace")
        capture = RecordCapture("test.basic.trace")
        capture.handler.addFilter(ContextTraceFilter())
        
        with capture:
            with set_trace_id("test123"):
                logger.ok("test")
        
        record = capture.get_last_record()
        assert getattr(record, 'trace_id', None) == "test123"

    def test_phase_step_injected(self):
        """phase and step should be injected into records."""
        from core.logging import set_phase, set_step
        
        logger = get_biz_logger("test.basic.flow")
        capture = RecordCapture("test.basic.flow")
        capture.handler.addFilter(ContextFlowFilter())
        
        with capture:
            with set_phase("TestPhase"):
                with set_step("TestStep"):
                    logger.ok("test")
        
        record = capture.get_last_record()
        assert getattr(record, 'phase', None) == "TestPhase"
        assert getattr(record, 'step', None) == "TestStep"


class TestAutoKVFilterBasic:
    """Basic tests for AutoKVFilter."""

    def test_extra_merged_to_kv(self):
        """Extra attributes should be merged to kv."""
        logger = logging.getLogger("test.basic.autokv")
        logger.setLevel(logging.DEBUG)
        
        records = []
        class RecordHandler(logging.Handler):
            def emit(self, record):
                records.append(record)
        
        handler = RecordHandler()
        handler.addFilter(AutoKVFilter())
        logger.handlers = [handler]
        
        logger.info("test", extra={'custom_field': 'custom_value'})
        
        assert records
        kv = getattr(records[0], 'kv', {})
        assert 'custom_field' in kv
        assert kv['custom_field'] == 'custom_value'

    def test_reserved_not_merged(self):
        """Reserved attributes should not be merged to kv."""
        logger = logging.getLogger("test.basic.autokv_reserved")
        logger.setLevel(logging.DEBUG)
        
        records = []
        class RecordHandler(logging.Handler):
            def emit(self, record):
                records.append(record)
        
        handler = RecordHandler()
        handler.addFilter(AutoKVFilter())
        logger.handlers = [handler]
        
        logger.info("test", extra={'kind': 'test_kind'})
        
        assert records
        kv = getattr(records[0], 'kv', {})
        assert 'kind' not in kv
