from __future__ import annotations

from pathlib import Path

from core.exceptions.policy import (
    ALLOWED_BROAD_CATCH_BOUNDARIES,
    ERROR_CATEGORY_MATRIX,
    ERROR_CLASS_MATRIX,
    FAIL_FAST_BOUNDARIES,
    HANDLING_SEMANTICS,
    INTEGRATION_LANE_MATRIX,
    OWNER_GROUPS,
    REAL_INTEGRATION_GROUPS,
    build_runtime_policy_details,
    build_runtime_policy_details_if_known,
    has_runtime_policy,
    iter_runtime_policy_registry_rows,
    normalize_runtime_policy_details,
    runtime_policy_registry_row,
)


def test_exception_policy_registry_reexports_runtime_matrix_without_drift() -> None:
    assert tuple(ERROR_CLASS_MATRIX) == (
        "预期降级异常",
        "兼容层兜底异常",
        "真故障异常",
    )
    assert tuple(HANDLING_SEMANTICS) == (
        "fail-fast",
        "degrade-with-log",
        "best-effort",
    )
    assert "configuration" in ERROR_CATEGORY_MATRIX
    assert "http_api" in FAIL_FAST_BOUNDARIES
    assert tuple(ALLOWED_BROAD_CATCH_BOUNDARIES) == (
        "transport",
        "safe_context",
        "http_catch_all",
    )


def test_exception_policy_registry_tracks_owner_taxonomy_and_lane_groups() -> None:
    assert OWNER_GROUPS["entry / router"]
    assert OWNER_GROUPS["workflow / orchestrator"]
    assert OWNER_GROUPS["adapter / infrastructure"]
    assert set(REAL_INTEGRATION_GROUPS) == {
        "share-entry",
        "crawler-main-loop",
        "notifier-worker",
        "plugin-bootstrap",
        "forward-bridge",
        "netdisk-rapid",
    }
    assert INTEGRATION_LANE_MATRIX["share-entry"] == "pr_gate_smoke"
    assert INTEGRATION_LANE_MATRIX["crawler-main-loop"] == "main_full"


def test_runtime_policy_registry_rows_cover_existing_http_and_db_fail_fast_boundaries() -> None:
    rows = {row.error_code: row for row in iter_runtime_policy_registry_rows()}

    assert rows["http.retry.exhausted"].failure_stage == "http_retry"
    assert rows["http.retry.exhausted"].error_category == "http_api"
    assert rows["http.retry.exhausted"].error_class == "真故障异常"
    assert rows["http.retry.exhausted"].handling_semantics == "fail-fast"

    assert rows["db.retry.exhausted"].failure_stage == "db_retry"
    assert rows["db.retry.exhausted"].error_category == "database"
    assert rows["db.retry.exhausted"].error_class == "真故障异常"
    assert rows["db.retry.exhausted"].handling_semantics == "fail-fast"


def test_runtime_policy_registry_lookup_and_payload_builder_share_same_truth_source() -> None:
    row = runtime_policy_registry_row("http.safe_context.timeout")

    assert row.failure_stage == "http_safe_context"
    payload = build_runtime_policy_details("http.safe_context.timeout", trace_id="trace-fixed")
    assert payload == {
        "error_code": "http.safe_context.timeout",
        "error_category": "http_api",
        "error_class": "真故障异常",
        "handling_semantics": "fail-fast",
        "failure_stage": "http_safe_context",
        "trace_id": "trace-fixed",
    }


def test_runtime_policy_registry_can_fill_known_error_code_without_manual_field_copying() -> None:
    assert has_runtime_policy("cfg.plugin.required_failed") is True
    assert has_runtime_policy("http.retry.exhausted") is True
    assert has_runtime_policy("worker.notify.delivery_failed") is True

    assert build_runtime_policy_details_if_known("unknown.error_code") is None
    assert build_runtime_policy_details_if_known(None) is None

    payload = normalize_runtime_policy_details(
        {
            "error_code": "http.retry.exhausted",
            "error_type": "TimeoutException",
        },
        trace_id="trace-norm",
    )

    assert payload == {
        "error_code": "http.retry.exhausted",
        "error_category": "http_api",
        "error_class": "真故障异常",
        "handling_semantics": "fail-fast",
        "failure_stage": "http_retry",
        "trace_id": "trace-norm",
        "error_type": "TimeoutException",
    }


def test_runtime_policy_registry_keeps_unknown_payloads_stable_when_no_registry_row_exists() -> None:
    payload = normalize_runtime_policy_details(
        {
            "error_code": "unknown.runtime.policy",
            "error_category": "configuration",
            "error_type": "RuntimeError",
        },
        trace_id="trace-app",
    )

    assert payload == {
        "error_code": "unknown.runtime.policy",
        "error_category": "configuration",
        "error_type": "RuntimeError",
    }


def test_runtime_policy_registry_stays_separate_from_path_level_broad_catch_baseline() -> None:
    source = Path("core/exceptions/policy.py").read_text(encoding="utf-8")
    assert "broad_exception_paths.txt" not in source
    assert "test_no_broad_exception_outside_boundaries.py" not in source
    assert Path("tools/baselines/broad_exception_paths.txt").exists()
    assert Path("tests/contract/test_no_broad_exception_outside_boundaries.py").exists()
