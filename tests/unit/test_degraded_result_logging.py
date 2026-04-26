import json
import logging
from dataclasses import asdict

import pytest

from core.exceptions import DegradedContext, build_degraded_context
from core.logging import best_effort_log, get_biz_logger_adapter, set_request, set_trace_id
from core.logging.context_filters import AutoKVFilter
from core.logging.logging_setup import JsonLineFormatter


class _JsonCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(self.format(record))


def test_degraded_context_exposes_standard_fields() -> None:
    ctx = DegradedContext(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="best_effort_log",
        impact_scope="dashboard",
    )

    assert ctx.source == "dashboard_emby_recent"
    assert ctx.reason == "http_timeout"
    assert ctx.recovered_by == "best_effort_log"
    assert ctx.impact_scope == "dashboard"


def test_build_degraded_context_sets_recovered_by_and_scope() -> None:
    ctx = build_degraded_context(
        source="settings_reload",
        reason="validation_error",
        recovered_by="reload_settings",
        impact_scope="settings",
    )

    assert ctx.recovered_by == "reload_settings"
    assert ctx.impact_scope == "settings"


@pytest.mark.parametrize(
    ("biz_detail", "expected_level"),
    [
        ("", logging.WARNING),
        ("1", logging.INFO),
    ],
)
def test_best_effort_log_emits_degraded_fields(caplog, monkeypatch, biz_detail: str, expected_level: int) -> None:
    if biz_detail:
        monkeypatch.setenv("BIZ_DETAIL", biz_detail)
    else:
        monkeypatch.delenv("BIZ_DETAIL", raising=False)

    logger_name = f"test.degraded_result_logging.{expected_level}"
    logger = get_biz_logger_adapter(logger_name)
    caplog.set_level(logging.INFO, logger=logger_name)

    ctx = build_degraded_context(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="load_dashboard_service_context",
        impact_scope="dashboard",
    )

    best_effort_log(
        logger,
        "获取 Emby recent 失败（已降级）",
        throttle_key=f"degraded-fields-{expected_level}",
        extra={"degraded": asdict(ctx)},
        exc_info=False,
    )

    assert len(caplog.records) == 1
    record = caplog.records[-1]
    assert record.levelno == expected_level
    assert getattr(record, "degraded_source", None) == "dashboard_emby_recent"
    assert getattr(record, "degraded_reason", None) == "http_timeout"
    assert getattr(record, "degraded_recovered_by", None) == "load_dashboard_service_context"
    assert getattr(record, "degraded_scope", None) == "dashboard"


def test_best_effort_log_accepts_degraded_context_object(caplog, monkeypatch) -> None:
    monkeypatch.delenv("BIZ_DETAIL", raising=False)

    logger_name = "test.degraded_result_logging.object"
    logger = get_biz_logger_adapter(logger_name)
    caplog.set_level(logging.INFO, logger=logger_name)

    ctx = build_degraded_context(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="load_dashboard_service_context",
        impact_scope="dashboard",
    )

    best_effort_log(
        logger,
        "获取 Emby recent 失败（已降级）",
        throttle_key="degraded-context-object",
        extra={"degraded": ctx},
        exc_info=False,
    )

    assert len(caplog.records) == 1
    record = caplog.records[-1]
    assert getattr(record, "degraded_source", None) == "dashboard_emby_recent"
    assert getattr(record, "degraded_reason", None) == "http_timeout"
    assert getattr(record, "degraded_recovered_by", None) == "load_dashboard_service_context"
    assert getattr(record, "degraded_scope", None) == "dashboard"


def test_best_effort_log_accepts_extra_keyword_fields(caplog, monkeypatch) -> None:
    monkeypatch.delenv("BIZ_DETAIL", raising=False)

    logger_name = "test.degraded_result_logging.kwargs"
    logger = get_biz_logger_adapter(logger_name)
    caplog.set_level(logging.INFO, logger=logger_name)

    best_effort_log(
        logger,
        "管理员状态读取失败（已降级）",
        throttle_key="degraded-extra-keyword-fields",
        component="admin_auth",
        site="admin_auth.session_probe",
        exc_info=False,
    )

    assert len(caplog.records) == 1
    record = caplog.records[-1]
    assert getattr(record, "component", None) == "admin_auth"
    assert getattr(record, "site", None) == "admin_auth.session_probe"


def test_best_effort_log_accepts_degraded_keyword_object(caplog, monkeypatch) -> None:
    monkeypatch.delenv("BIZ_DETAIL", raising=False)

    logger_name = "test.degraded_result_logging.degraded_kwarg"
    logger = get_biz_logger_adapter(logger_name)
    caplog.set_level(logging.INFO, logger=logger_name)

    ctx = build_degraded_context(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="load_dashboard_service_context",
        impact_scope="dashboard",
    )

    best_effort_log(
        logger,
        "获取 Emby recent 失败（已降级）",
        throttle_key="degraded-keyword-object",
        degraded=ctx,
        exc_info=False,
    )

    assert len(caplog.records) == 1
    record = caplog.records[-1]
    assert getattr(record, "degraded_source", None) == "dashboard_emby_recent"
    assert getattr(record, "degraded_reason", None) == "http_timeout"
    assert getattr(record, "degraded_recovered_by", None) == "load_dashboard_service_context"
    assert getattr(record, "degraded_scope", None) == "dashboard"


def test_best_effort_log_preserves_request_context_and_throttling(caplog, monkeypatch) -> None:
    monkeypatch.delenv("BIZ_DETAIL", raising=False)

    logger_name = "test.degraded_result_logging.context"
    logger = get_biz_logger_adapter(logger_name)
    caplog.set_level(logging.INFO, logger=logger_name)

    ctx = build_degraded_context(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="load_dashboard_service_context",
        impact_scope="dashboard",
    )

    with set_trace_id("trace-pr-a2"), set_request("GET", "/admin/dashboard"):
        best_effort_log(
            logger,
            "获取 Emby recent 失败（已降级）",
            throttle_key="degraded-context-throttle",
            extra={"degraded": asdict(ctx)},
            exc_info=False,
        )
        best_effort_log(
            logger,
            "获取 Emby recent 失败（已降级）",
            throttle_key="degraded-context-throttle",
            extra={"degraded": asdict(ctx)},
            exc_info=False,
        )

    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert getattr(record, "trace_id", None) == "trace-pr-a2"
    assert getattr(record, "req_method", None) == "GET"
    assert getattr(record, "req_path", None) == "/admin/dashboard"


def test_json_line_formatter_accepts_mapping_degraded_payload() -> None:
    logger_name = "test.degraded_result_logging.json_formatter_mapping"
    base_logger = logging.getLogger(logger_name)
    base_logger.handlers.clear()
    base_logger.setLevel(logging.WARNING)
    base_logger.propagate = False

    handler = _JsonCaptureHandler()
    handler.addFilter(AutoKVFilter())
    handler.setFormatter(JsonLineFormatter())
    base_logger.addHandler(handler)

    degraded = asdict(
        build_degraded_context(
            source="share_resolver.pre_resolve.contract_json",
            reason="contract_json_pre_resolve",
            recovered_by="share_resolver.pre_resolve.warn_once",
            impact_scope="share_resolver_pre_resolve",
        )
    )

    try:
        base_logger.warning(
            "⚠️ 非关键异常已忽略：示例 warn 已降级继续。建议：请查看 degraded 字段。",
            extra={
                "degraded": degraded,
                "site": degraded["source"],
                "reason": degraded["reason"],
            },
        )
    finally:
        base_logger.handlers.clear()
        base_logger.propagate = True

    assert len(handler.messages) == 1
    payload = json.loads(handler.messages[0])
    degraded = payload["kv"]["degraded"]
    assert degraded["source"] == "share_resolver.pre_resolve.contract_json"
    assert degraded["reason"] == "contract_json_pre_resolve"
    assert degraded["recovered_by"] == "share_resolver.pre_resolve.warn_once"
    assert degraded["impact_scope"] == "share_resolver_pre_resolve"
