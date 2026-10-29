from __future__ import annotations

import contextlib
import json
import logging

import pytest

from core.logging import get_biz_logger_adapter
from core.logging.context_filters import attach_common_filters
from core.logging.formatter_builders import BizTextFormatter, JsonLineFormatter

_LOGGER = "tests.bizlogger_adapter_fields"


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    # 与 init_logging 相同的过滤器链，渲染走真实的控制台 / JSON 格式化器。
    handler = _Capture()
    attach_common_filters(handler)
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


@pytest.fixture
def captured():
    with _capture(_LOGGER) as records:
        yield records


def _text(record: logging.LogRecord) -> str:
    return BizTextFormatter(style="pipe", use_color=False).format(record)


def test_keyword_fields_reach_the_record_and_the_rendered_line(captured) -> None:
    # 2026-10-27 天翼扫码排障：biz.warn(..., provider=, reason=) 在控制台只剩消息，字段整个丢了。
    get_biz_logger_adapter(_LOGGER).warn("网盘扫码登录已停止", provider="cloud189", reason="没有拿到网页 Cookie")
    (record,) = captured
    assert record.kv["provider"] == "cloud189"
    assert record.kv["reason"] == "没有拿到网页 Cookie"
    assert "provider=cloud189" in _text(record)
    assert json.loads(JsonLineFormatter().format(record))["kv"]["provider"] == "cloud189"


def test_call_site_extra_merges_over_adapter_extra(captured) -> None:
    adapter = get_biz_logger_adapter(_LOGGER, extra={"component": "rapid", "site": "default"})
    adapter.info("合并 extra", extra={"site": "call", "step": "exchange"}, attempt=2)
    (record,) = captured
    assert record.kv["component"] == "rapid"
    assert record.kv["site"] == "call"
    assert record.kv["attempt"] == 2
    assert record.step == "exchange"


@pytest.mark.parametrize("field", ["module", "name", "args", "message", "filename", "lineno"])
def test_fields_named_like_logrecord_attributes_are_kept_without_crashing(captured, field: str) -> None:
    # core/exceptions/safe_call.py 会传 module=；原样并入 extra 时 makeRecord 会抛 KeyError，把降级日志变成崩溃。
    get_biz_logger_adapter(_LOGGER).fail("同名字段", **{field: "caller-value"})
    (record,) = captured
    assert record.kv[f"{field}_"] == "caller-value"
    assert getattr(record, field, None) != "caller-value"


def test_non_json_field_values_render_in_text_and_json(captured) -> None:
    exc = ValueError("bad cookie")
    get_biz_logger_adapter(_LOGGER).warn("对象字段", error=exc, attempts=[1, exc])
    (record,) = captured
    assert "error=bad cookie" in _text(record)
    payload = json.loads(JsonLineFormatter().format(record))
    assert payload["kv"]["error"] == "bad cookie"
    assert payload["kv"]["attempts"] == [1, "bad cookie"]


@pytest.mark.parametrize("method", ["debug", "critical"])
def test_levels_without_overrides_accept_keyword_fields(captured, method: str) -> None:
    getattr(get_biz_logger_adapter(_LOGGER), method)("未覆写的级别", provider="cloud189")
    (record,) = captured
    assert record.kv["provider"] == "cloud189"


def test_safe_call_still_degrades_when_on_error_raises() -> None:
    # 真实调用点：safe_call 的 on_error 失败分支用 adapter 传 module=；只修"不丢字段"不改名就会在这里抛 KeyError。
    from core.exceptions import safe_call

    def broken_callback(exc: Exception) -> None:
        raise LookupError("callback failed")

    @safe_call(default="fallback", log_level="debug", on_error=broken_callback)
    def explode() -> str:
        raise RuntimeError("boom")

    with _capture("core.exceptions.safe_call") as records:
        assert explode() == "fallback"
    callback_logs = [r for r in records if r.kv.get("callback") == "on_error"]
    assert callback_logs and callback_logs[0].kv["module_"] == __name__
