from __future__ import annotations

import contextlib
import logging
import os
import sys
import uuid

import pytest

from core.logging import get_biz_logger, get_biz_logger_adapter, log_ok
from core.logging.best_effort import best_effort_log

_LOGGER = "tests.log_record_location"
_THIS_FILE = os.path.basename(__file__)


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    handler = _Capture()
    base = logging.getLogger(name)
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield handler.records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


def _line_after() -> int:
    return sys._getframe(1).f_lineno + 1


def _where(record: logging.LogRecord) -> tuple[str, str, int]:
    # 位置列 = logger:funcName:lineno，应指向写日志的业务代码，而不是 core/logging 里的封装（如 warning:247、_emit:292）。
    return record.filename, record.funcName, record.lineno


# 每个调用占一行：期望的行号就是 lambda 所在行。
_ADAPTER_CALLS = {
    "info": lambda log: log.info("位置：info"),
    "ok": lambda log: log.ok("位置：ok"),
    "run": lambda log: log.run("位置：run"),
    "fetch": lambda log: log.fetch("位置：fetch"),
    "warning": lambda log: log.warning("位置：warning"),
    "warn": lambda log: log.warn("位置：warn"),
    "warn_once": lambda log: log.warn_once("位置：warn_once", key=uuid.uuid4().hex),
    "error": lambda log: log.error("位置：error"),
    "exception": lambda log: log.exception("位置：exception"),
    "fail": lambda log: log.fail("位置：fail"),
    "debug": lambda log: log.debug("位置：debug"),
    "critical": lambda log: log.critical("位置：critical"),
}

_DSL_CALLS = {
    "info": lambda log: log.info("位置：info"),
    "ok": lambda log: log.ok("位置：ok"),
    "warn": lambda log: log.warn("位置：warn"),
    "warning": lambda log: log.warning("位置：warning"),
    "warn_once": lambda log: log.warn_once("位置：warn_once", key=uuid.uuid4().hex),
    "fail": lambda log: log.fail("位置：fail"),
    "error": lambda log: log.error("位置：error"),
    "critical": lambda log: log.critical("位置：critical"),
    "exception": lambda log: log.exception("位置：exception"),
    "step": lambda log: log.step("位置：step"),
}


@pytest.mark.parametrize("call", list(_ADAPTER_CALLS.values()), ids=list(_ADAPTER_CALLS))
def test_adapter_records_the_calling_line(call) -> None:
    with _capture(_LOGGER) as records:
        call(get_biz_logger_adapter(_LOGGER))
    (record,) = records
    assert _where(record) == (_THIS_FILE, "<lambda>", call.__code__.co_firstlineno)


@pytest.mark.parametrize("call", list(_DSL_CALLS.values()), ids=list(_DSL_CALLS))
def test_biz_logger_records_the_calling_line(call) -> None:
    with _capture(_LOGGER) as records:
        call(get_biz_logger(_LOGGER))
    (record,) = records
    assert _where(record) == (_THIS_FILE, "<lambda>", call.__code__.co_firstlineno)


def test_group_lines_point_at_the_with_statement() -> None:
    # 分组的开始 / 结论行由 contextlib 驱动：位置应落在业务代码的 with 语句上。
    biz = get_biz_logger(_LOGGER)
    with _capture(_LOGGER) as records:
        start = _line_after()
        with biz.group("位置：分组"):
            biz.info("位置：分组内")
    assert len(records) >= 3
    for record in records:
        assert record.filename == _THIS_FILE
        assert record.funcName == "test_group_lines_point_at_the_with_statement"
        assert start <= record.lineno <= start + 1


def test_best_effort_log_records_the_calling_line() -> None:
    adapter = get_biz_logger_adapter(_LOGGER)
    with _capture(_LOGGER) as records:
        line = _line_after()
        best_effort_log(adapter, "位置：best_effort", throttle_key=uuid.uuid4().hex, exc_info=False)
    (record,) = records
    assert _where(record) == (_THIS_FILE, "test_best_effort_log_records_the_calling_line", line)


def test_log_ok_helper_records_the_calling_line() -> None:
    adapter = get_biz_logger_adapter(_LOGGER)
    with _capture(_LOGGER) as records:
        line = _line_after()
        log_ok(adapter, "位置：log_ok")
    (record,) = records
    assert _where(record) == (_THIS_FILE, "test_log_ok_helper_records_the_calling_line", line)


def _app_helper(log) -> None:
    log.warn("位置：显式 stacklevel", stacklevel=2)


def test_explicit_stacklevel_still_points_one_level_up() -> None:
    # 业务封装自己传 stacklevel=2 时，语义保持「再往上一层」，与 stdlib 一致。
    with _capture(_LOGGER) as records:
        line = _line_after()
        _app_helper(get_biz_logger_adapter(_LOGGER))
    (record,) = records
    assert _where(record) == (_THIS_FILE, "test_explicit_stacklevel_still_points_one_level_up", line)
