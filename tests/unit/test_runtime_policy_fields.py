from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.responses import error_response
from bootstrap.http_errors import register_exception_handlers
from core.exceptions.base import AppException
from core.exceptions.runtime_template import build_runtime_policy_details


class _RuntimePolicyAppError(AppException):
    category = "configuration"
    error_code = "cfg.plugin.required_failed"
    status_code = 500
    error_class = "真故障异常"
    handling_semantics = "fail-fast"
    failure_stage = "plugin_bootstrap"

    def __init__(self) -> None:
        Exception.__init__(self, "required plugin failed")


def test_runtime_policy_details_builder_keeps_fields_stable() -> None:
    details = build_runtime_policy_details(
        error_code="cfg.plugin.required_failed",
        error_category="configuration",
        error_class="真故障异常",
        handling_semantics="fail-fast",
        failure_stage="plugin_bootstrap",
        trace_id="trace-1",
    )

    assert details == {
        "error_code": "cfg.plugin.required_failed",
        "error_category": "configuration",
        "error_class": "真故障异常",
        "handling_semantics": "fail-fast",
        "failure_stage": "plugin_bootstrap",
        "trace_id": "trace-1",
    }


def test_live_api_error_envelope_exposes_runtime_policy_details_fields() -> None:
    app = FastAPI()
    register_exception_handlers(app=app, settings=SimpleNamespace(DEBUG_ENABLE_DEBUG_API=False))

    @app.get("/_runtime_policy_error")
    async def _runtime_policy_error() -> None:
        raise _RuntimePolicyAppError()

    with TestClient(app) as client:
        response = client.get("/_runtime_policy_error", headers={"X-Trace-Id": "trace-2"})

    assert response.status_code == 500
    body = response.json()
    details = body["error"]["details"]

    assert body["error"]["code"] == "cfg.plugin.required_failed"
    assert body["error"]["message"] == "required plugin failed"
    assert body["trace_id"] == "trace-2"
    assert response.headers["x-trace-id"] == "trace-2"
    assert details == {
        "error_code": "cfg.plugin.required_failed",
        "error_category": "configuration",
        "error_class": "真故障异常",
        "handling_semantics": "fail-fast",
        "failure_stage": "plugin_bootstrap",
        "trace_id": "trace-2",
    }


def test_error_response_preserves_non_runtime_details_when_normalizing_policy_fields() -> None:
    response = error_response(
        code="cfg.plugin.required_failed",
        message="required plugin failed",
        trace_id="trace-3",
        details={
            "error_code": "cfg.plugin.required_failed",
            "error_category": "configuration",
            "error_class": "真故障异常",
            "handling_semantics": "fail-fast",
            "failure_stage": "plugin_bootstrap",
            "trace_id": "trace-3",
            "error_type": "RuntimeError",
            "error": "boom",
        },
        status_code=500,
    )

    body = response.body.decode("utf-8")
    assert '"error_type":"RuntimeError"' in body
    assert '"error":"boom"' in body
    assert '"handling_semantics":"fail-fast"' in body
