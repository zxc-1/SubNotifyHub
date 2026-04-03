from __future__ import annotations

from dataclasses import asdict

from core.exceptions.base import DegradedContext
from core.exceptions.recovery import build_degraded_context
from core.logging import get_biz_logger_adapter
from core.logging.best_effort import best_effort_log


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


def test_build_degraded_context_exposes_optional_detail() -> None:
    ctx = build_degraded_context(
        source="settings_reload",
        reason="validation_error",
        recovered_by="reload_settings",
        impact_scope="settings",
        detail="missing token",
    )

    assert ctx.detail == "missing token"
    assert asdict(ctx) == {
        "source": "settings_reload",
        "reason": "validation_error",
        "recovered_by": "reload_settings",
        "impact_scope": "settings",
        "detail": "missing token",
    }


def test_best_effort_log_emits_degraded_fields(caplog) -> None:
    logger = get_biz_logger_adapter("tests.unit.degraded")
    ctx = build_degraded_context(
        source="dashboard_emby_recent",
        reason="http_timeout",
        recovered_by="load_dashboard_service_context",
        impact_scope="dashboard",
    )

    caplog.set_level("WARNING")
    best_effort_log(
        logger,
        "获取 Emby recent 失败（已降级）",
        extra={"degraded": asdict(ctx)},
        exc_info=False,
    )

    record = caplog.records[-1]
    assert record.degraded_source == "dashboard_emby_recent"
    assert record.degraded_reason == "http_timeout"
    assert record.degraded_recovered_by == "load_dashboard_service_context"
    assert record.degraded_scope == "dashboard"
    assert record.trace_id is not None
