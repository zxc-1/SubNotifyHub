from __future__ import annotations

import io
import logging

from core.suppress import suppress


def test_suppress_uses_provided_stdlib_logger_without_falling_back_to_module_logger() -> None:
    stream = io.StringIO()
    logger = logging.getLogger("tests.suppress.provided_logger")
    logger.handlers[:] = []
    logger.setLevel(logging.ERROR)
    logger.propagate = False
    logger.addHandler(logging.StreamHandler(stream))

    result = suppress(site="unit:test", exc=ValueError("boom"), logger=logger, fallback="fallback")

    assert result == "fallback"
    output = stream.getvalue()
    assert "suppressed_exception 已抑制异常 site=unit:test" in output
