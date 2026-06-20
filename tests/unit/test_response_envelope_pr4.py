from __future__ import annotations

import json

import pytest

from core.middleware import response_envelope as envelope_module


def test_response_envelope_helper_functions_exist() -> None:
    helper_names = [
        "should_wrap_scope",
        "capture_start_message",
        "buffer_json_body",
        "wrap_or_passthrough_payload",
        "flush_passthrough",
        "EnvelopeBufferState",
    ]
    for helper_name in helper_names:
        assert getattr(envelope_module, helper_name, None) is not None, helper_name


def test_response_envelope_preserves_existing_envelope_metadata() -> None:
    payload = envelope_module._normalize_existing_envelope(
        {
            "success": True,
            "data": {"count": 1},
            "timestamp": "2026-06-06T00:00:00Z",
            "trace_id": "trace-existing",
            "partial": True,
            "degraded_components": ["dashboard_health.state"],
            "status_code": 200,
        },
        trace_id="trace-fallback",
    )

    assert payload["success"] is True
    assert payload["data"] == {"count": 1}
    assert payload["timestamp"] == "2026-06-06T00:00:00Z"
    assert payload["trace_id"] == "trace-existing"
    assert payload["partial"] is True
    assert payload["degraded_components"] == ["dashboard_health.state"]
    assert "status_code" not in payload


def test_response_envelope_preserves_http_error_detail_payload() -> None:
    original = {"detail": {"reason": "missing_scope", "scope": "admin"}, "message": "Forbidden"}

    payload = envelope_module._normalize_plain_payload(original, status_code=403, trace_id="trace-error")

    assert payload["success"] is False
    assert payload["data"] is None
    assert payload["error"]["message"] == "Forbidden"
    assert payload["error"]["details"] == {"http_status": 403, "payload": original}
    assert payload["trace_id"] == "trace-error"


@pytest.mark.asyncio
async def test_response_envelope_wraps_json_api_payload() -> None:
    async def app(scope, receive, send):
        del scope, receive
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b'{"ok": true, "item": {"id": 1}}',
                "more_body": False,
            }
        )

    middleware = envelope_module.ResponseEnvelopeMiddleware(app)
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await middleware({"type": "http", "path": "/api/demo"}, receive, send)

    assert [message["type"] for message in sent] == ["http.response.start", "http.response.body"]
    headers = dict(sent[0]["headers"])
    assert b"x-trace-id" in headers

    payload = json.loads(sent[1]["body"].decode("utf-8"))
    assert payload["success"] is True
    assert payload["data"] == {"item": {"id": 1}}
    assert payload["error"] is None
    assert payload["trace_id"]
    assert payload["timestamp"]
