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
