import logging
from dataclasses import asdict

from core.logging import best_effort_log, get_biz_logger_adapter
from core.exceptions.base import DegradedContext
from core.exceptions.recovery import build_degraded_context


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


def test_best_effort_log_emits_degraded_fields(caplog) -> None:
    logger = get_biz_logger_adapter("test.degraded_result_logging")
    caplog.set_level(logging.WARNING, logger="test.degraded_result_logging")

    ctx = build_degraded_context(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="load_dashboard_service_context",
        impact_scope="dashboard",
    )

    best_effort_log(
        logger,
        "获取 Emby recent 失败（已降级）",
        extra={"degraded": asdict(ctx)},
        exc_info=False,
    )

    record = caplog.records[-1]
    assert getattr(record, "degraded_source", None) == "dashboard_emby_recent"
    assert getattr(record, "degraded_reason", None) == "http_timeout"
    assert getattr(record, "degraded_recovered_by", None) == "load_dashboard_service_context"
    assert getattr(record, "degraded_scope", None) == "dashboard"
