from __future__ import annotations

import json
import logging


def test_json_line_formatter_treats_invalid_indent_as_zero() -> None:
    from core.logging.formatter_builders import JsonLineFormatter

    record = logging.LogRecord(
        name="test.json_formatter",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="hello",
        args=(),
        exc_info=None,
    )
    record.indent = "not-an-int"

    payload = json.loads(JsonLineFormatter().format(record))

    assert payload["indent"] == 0
