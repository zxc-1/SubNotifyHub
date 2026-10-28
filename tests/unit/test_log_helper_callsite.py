from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys
import uuid

import pytest

from core.exceptions import safe_call
from core.exceptions.safe_context import async_safe_context, safe_context
from core.logging import get_biz_logger_adapter
from core.logging.formatter_builders import BizTextFormatter, JsonLineFormatter
from core.suppress import suppress

# 「替调用方写日志」的封装（safe_call / safe_context / suppress / 各模块 _warn_*）：
# 位置列 = 调用方模块:函数:行，而不是封装自己（也不是 logger 名 + 调用方行号这种指不到文件的组合）。
_THIS_FILE = os.path.basename(__file__)
_LOGGER = "tests.log_helper_callsite"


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


def _text(record: logging.LogRecord) -> str:
    return BizTextFormatter(style="pipe", use_color=False).format(record)


@safe_call(default="fallback", log_level="warning", include_traceback=False)
def _sync_boom() -> str:
    raise RuntimeError("sync boom")


@safe_call(default="fallback", log_level="warning", include_traceback=False)
async def _async_boom() -> str:
    raise RuntimeError("async boom")


def test_safe_call_points_at_the_caller() -> None:
    with _capture("core.exceptions.safe_call") as records:
        line = _line_after()
        assert _sync_boom() == "fallback"
    (record,) = records
    assert (record.filename, record.funcName, record.lineno) == (_THIS_FILE, "test_safe_call_points_at_the_caller", line)
    assert f"{__name__}:test_safe_call_points_at_the_caller:{line}" in _text(record)
    assert record.name == "core.exceptions.safe_call"


def test_async_safe_call_points_at_the_awaiting_caller() -> None:
    async def business() -> tuple[str, int]:
        line = _line_after()
        return await _async_boom(), line

    with _capture("core.exceptions.safe_call") as records:
        value, line = asyncio.run(business())
    assert value == "fallback"
    (record,) = records
    assert (record.filename, record.funcName, record.lineno) == (_THIS_FILE, "business", line)


def test_safe_call_as_task_root_stays_inside_the_project() -> None:
    # 直接被 asyncio 调度时，外面只有 asyncio 的帧：落在最外层的项目内封装，不记到 asyncio 里。
    with _capture("core.exceptions.safe_call") as records:
        assert asyncio.run(_async_boom()) == "fallback"
    (record,) = records
    assert (record.filename, record.funcName) == ("safe_call.py", "async_wrapper")
    assert "core.exceptions.safe_call:async_wrapper:" in _text(record)


def test_safe_context_points_at_the_with_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SAFE_CONTEXT_STRICT", raising=False)
    with _capture("core.exceptions.safe_context") as records:
        start = _line_after()
        with safe_context(context_name="probe", log_level="warning", include_traceback=False):
            raise RuntimeError("ctx boom")
    (record,) = records
    assert (record.filename, record.funcName) == (_THIS_FILE, "test_safe_context_points_at_the_with_block")
    assert start <= record.lineno <= start + 1


def test_async_safe_context_points_at_the_with_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SAFE_CONTEXT_STRICT", raising=False)

    async def business() -> int:
        start = _line_after()
        async with async_safe_context(context_name="probe", log_level="warning", include_traceback=False):
            raise RuntimeError("actx boom")
        return start

    with _capture("core.exceptions.safe_context") as records:
        start = asyncio.run(business())
    (record,) = records
    assert (record.filename, record.funcName) == (_THIS_FILE, "business")
    assert start <= record.lineno <= start + 1


def test_suppress_with_caller_logger_points_at_the_caller() -> None:
    adapter = get_biz_logger_adapter(_LOGGER)
    with _capture(_LOGGER) as records:
        line = _line_after()
        suppress(site=f"probe:{uuid.uuid4().hex}", exc=ValueError("x"), logger=adapter)
    (record,) = records
    assert (record.filename, record.funcName, record.lineno) == (_THIS_FILE, "test_suppress_with_caller_logger_points_at_the_caller", line)


def test_suppress_default_logger_shows_the_caller_module() -> None:
    with _capture("core.suppress") as records:
        line = _line_after()
        suppress(site=f"probe:{uuid.uuid4().hex}", exc=ValueError("x"))
    (record,) = records
    assert record.name == "core.suppress"
    assert f"{__name__}:test_suppress_default_logger_shows_the_caller_module:{line}" in _text(record)
    assert json.loads(JsonLineFormatter().format(record))["callsite_module"] == __name__


def test_nested_helpers_point_at_the_outermost_caller() -> None:
    from core.log_helper import log_helper

    adapter = get_biz_logger_adapter(_LOGGER)

    @log_helper
    def inner(message: str) -> None:
        adapter.warn(message)

    @log_helper
    def outer(message: str) -> None:
        inner(message)

    with _capture(_LOGGER) as records:
        line = _line_after()
        outer("嵌套封装")
    (record,) = records
    assert (record.filename, record.funcName, record.lineno) == (_THIS_FILE, "test_nested_helpers_point_at_the_outermost_caller", line)


@pytest.mark.parametrize("target", [42, "not a function", staticmethod(lambda: None)])
def test_log_helper_rejects_non_functions(target) -> None:
    from core.log_helper import log_helper

    with pytest.raises(TypeError):
        log_helper(target)


def test_plain_logger_location_is_unchanged() -> None:
    adapter = get_biz_logger_adapter("emby_notifier.admin")
    with _capture("emby_notifier.admin") as records:
        line = _line_after()
        adapter.warn("普通日志，没经过 helper")
    (record,) = records
    assert f"emby_notifier.admin:test_plain_logger_location_is_unchanged:{line}" in _text(record)
    assert "callsite_module" not in json.loads(JsonLineFormatter().format(record))


def test_real_bootstrap_warn_helper_points_at_the_caller() -> None:
    from bootstrap.bootstrap_wiring import _warn_bootstrap

    with _capture("bootstrap.bootstrap_wiring") as records:
        line = _line_after()
        _warn_bootstrap("启动降级（探针）", key=f"probe:{uuid.uuid4().hex}", site="probe", reason="probe")
    (record,) = records
    assert (record.filename, record.funcName, record.lineno) == (_THIS_FILE, "test_real_bootstrap_warn_helper_points_at_the_caller", line)
