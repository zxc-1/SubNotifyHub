from __future__ import annotations

import json
import logging

import pytest

from core.logging import (
    AutoKVFilter,
    BizTextFormatter,
    ContextFlowFilter,
    ContextTraceFilter,
    JsonLineFormatter,
    get_biz_logger,
)
from tests.contract.test_structured_log_properties import RecordCapture
from tests.helpers.log_assertions import LogCapture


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
        kv = getattr(record, "kv", None)
        assert kv is not None
        assert "user_id" in kv or "action" in kv

    def test_kv_formatted_in_output(self):
        """kv parameters should appear in formatted output."""
        logger = get_biz_logger("test.basic.kv_format")
        formatter = BizTextFormatter(style="pipe", use_color=False)
        capture = LogCapture("test.basic.kv_format", formatter)

        with capture:
            logger.ok("test", count=42)

        output = capture.get_output()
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
        assert "message" in parsed

    def test_json_includes_kv(self):
        """JsonLineFormatter should include kv field."""
        logger = get_biz_logger("test.basic.json_kv")
        formatter = JsonLineFormatter()
        capture = LogCapture("test.basic.json_kv", formatter)

        with capture:
            logger.ok("test", data="value")

        output = capture.get_output().strip()
        parsed = json.loads(output)
        assert "kv" in parsed

    def test_json_uses_biz_raw_message_and_respects_log_ts_ms(self, monkeypatch: pytest.MonkeyPatch):
        """JsonLineFormatter 应继续保留旧 raw message 与时间精度语义。"""
        logger = logging.getLogger("test.basic.json_raw_message")
        logger.setLevel(logging.INFO)
        formatter = JsonLineFormatter()
        capture = LogCapture("test.basic.json_raw_message", formatter)

        monkeypatch.setenv("LOG_TS_MS", "0")

        with capture:
            logger.info("原始消息", extra={"__biz_raw_message__": "去前缀消息"})

        output = capture.get_output().strip()
        parsed = json.loads(output)
        assert parsed["message"] == "去前缀消息"
        assert "." not in parsed["ts"]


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
        assert getattr(record, "trace_id", None) == "test123"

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
        assert getattr(record, "phase", None) == "TestPhase"
        assert getattr(record, "step", None) == "TestStep"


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

        logger.info("test", extra={"custom_field": "custom_value"})

        assert records
        kv = getattr(records[0], "kv", {})
        assert "custom_field" in kv
        assert kv["custom_field"] == "custom_value"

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

        logger.info("test", extra={"kind": "test_kind"})

        assert records
        kv = getattr(records[0], "kv", {})
        assert "kind" not in kv
