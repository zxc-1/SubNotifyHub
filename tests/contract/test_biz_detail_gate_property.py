"""Contract: human-readable-logs, Property 3: BIZ_DETAIL control.

Validates: design.md Property 3
- When BIZ_DETAIL is unset/empty: biz.detail() and adapter.detail() emit nothing.
- When BIZ_DETAIL=1: they emit output.
"""

from __future__ import annotations

import logging
from io import StringIO

import pytest

from core.logging import get_biz_logger, get_biz_logger_adapter


class LogCapture:
    def __init__(self, logger_name: str):
        self.logger_name = logger_name
        self.stream = StringIO()
        self.handler = logging.StreamHandler(self.stream)
        self.handler.setLevel(logging.DEBUG)
        self.handler.setFormatter(logging.Formatter("%(message)s"))
        self._logger = logging.getLogger(logger_name)
        self._orig_level = self._logger.level
        self._orig_handlers = self._logger.handlers[:]

    def __enter__(self):
        self._logger.setLevel(logging.DEBUG)
        self._logger.handlers = [self.handler]
        return self

    def __exit__(self, *args):
        self._logger.setLevel(self._orig_level)
        self._logger.handlers = self._orig_handlers

    def out(self) -> str:
        return self.stream.getvalue()


@pytest.mark.parametrize("enabled", [False, True])
def test_detail_gate_for_bizlogger(monkeypatch, enabled: bool) -> None:
    monkeypatch.setenv("BIZ_DETAIL", "1" if enabled else "")
    biz = get_biz_logger("test.detail.biz")
    with LogCapture("test.detail.biz") as cap:
        try:
            raise RuntimeError("boom")
        except Exception as e:
            biz.detail("调试：捕获异常", exc=e)
    out = cap.out()
    if enabled:
        assert "调试：捕获异常" in out
    else:
        assert out.strip() == ""


@pytest.mark.parametrize("enabled", [False, True])
def test_detail_gate_for_adapter(monkeypatch, enabled: bool) -> None:
    monkeypatch.setenv("BIZ_DETAIL", "1" if enabled else "")
    log = get_biz_logger_adapter("test.detail.adapter")
    with LogCapture("test.detail.adapter") as cap:
        try:
            raise RuntimeError("boom")
        except Exception as e:
            log.detail("调试：捕获异常", exc=e)
    out = cap.out()
    if enabled:
        assert "调试：捕获异常" in out
    else:
        assert out.strip() == ""
