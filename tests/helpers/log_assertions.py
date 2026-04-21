from __future__ import annotations

import logging
from io import StringIO


class LogCapture:
    """捕获日志输出，供日志 contract 复用。"""

    def __init__(self, logger_name: str, formatter: logging.Formatter | None = None):
        self.logger_name = logger_name
        self.stream = StringIO()
        self.handler = logging.StreamHandler(self.stream)
        self.handler.setLevel(logging.DEBUG)
        self.handler.setFormatter(formatter or logging.Formatter("%(message)s"))
        self._logger = logging.getLogger(logger_name)
        self._original_level = self._logger.level
        self._original_handlers = self._logger.handlers[:]

    def __enter__(self) -> LogCapture:
        self._logger.setLevel(logging.DEBUG)
        self._logger.handlers = [self.handler]
        return self

    def __exit__(self, *args: object) -> None:
        self._logger.setLevel(self._original_level)
        self._logger.handlers = self._original_handlers

    def get_output(self) -> str:
        return self.stream.getvalue()

    def clear(self) -> None:
        self.stream.truncate(0)
        self.stream.seek(0)


def assert_output_contains(output: str, *parts: str) -> None:
    for part in parts:
        assert part in output


def assert_output_not_contains(output: str, *parts: str) -> None:
    for part in parts:
        assert part not in output


__all__ = [
    "LogCapture",
    "assert_output_contains",
    "assert_output_not_contains",
]
