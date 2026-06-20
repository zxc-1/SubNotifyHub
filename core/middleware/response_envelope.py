from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_JSON_CT = "application/json"
_ENVELOPE_MAX_BYTES = 512 * 1024


@dataclass
class EnvelopeBufferState:
    start_message: Message | None = None
    body_messages: list[Message] = field(default_factory=list)
    trace_id: str = ""
    should_buffer: bool = False
    passthrough: bool = False


def _utc_now_z() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _headers_dict(headers: list[tuple[bytes, bytes]]) -> dict[bytes, bytes]:
    return {key.lower(): value for key, value in headers}


def _upsert_header(headers: list[tuple[bytes, bytes]], key: bytes, value: bytes) -> list[tuple[bytes, bytes]]:
    lowered = key.lower()
    filtered = [(name, header_value) for name, header_value in headers if name.lower() != lowered]
    filtered.append((key, value))
    return filtered


def _remove_header(headers: list[tuple[bytes, bytes]], key: bytes) -> list[tuple[bytes, bytes]]:
    lowered = key.lower()
    return [(name, value) for name, value in headers if name.lower() != lowered]


def _is_json_start(message: Message) -> bool:
    headers = _headers_dict(list(message.get("headers", [])))
    return _JSON_CT.encode("latin-1") in headers.get(b"content-type", b"").lower()


def _resolve_trace_id(scope: Scope, start_message: Message | None = None) -> str:
    scope_headers = _headers_dict(list(scope.get("headers", [])))
    start_headers = _headers_dict(list((start_message or {}).get("headers", [])))
    existing = start_headers.get(b"x-trace-id") or scope_headers.get(b"x-trace-id")
    if existing:
        return existing.decode("latin-1", errors="ignore").strip() or uuid.uuid4().hex[:12]
    return uuid.uuid4().hex[:12]


def should_wrap_scope(scope: Scope) -> bool:
    if scope.get("type") != "http":
        return False
    path = str(scope.get("path") or "")
    return path.startswith("/api") or path.startswith("/admin")


def capture_start_message(state: EnvelopeBufferState, message: Message, *, scope: Scope) -> Message:
    headers = list(message.get("headers", []))
    state.trace_id = _resolve_trace_id(scope, message)
    headers = _upsert_header(headers, b"x-trace-id", state.trace_id.encode("latin-1"))
    start_message = dict(message)
    start_message["headers"] = headers
    state.start_message = start_message
    state.should_buffer = _is_json_start(start_message)
    return start_message


def buffer_json_body(state: EnvelopeBufferState, message: Message) -> bool:
    state.body_messages.append(dict(message))
    total_bytes = sum(len(bytes(part.get("body", b""))) for part in state.body_messages)
    if total_bytes > _ENVELOPE_MAX_BYTES:
        state.passthrough = True
    return not bool(message.get("more_body"))


def _strip_ok_field(payload: Any) -> Any:
    if isinstance(payload, dict) and "ok" in payload:
        return {key: value for key, value in payload.items() if key != "ok"}
    return payload


def _looks_like_envelope(payload: Any) -> bool:
    return isinstance(payload, dict) and isinstance(payload.get("success"), bool) and ("data" in payload or "error" in payload)


def _normalize_existing_envelope(payload: dict[str, Any], *, trace_id: str) -> dict[str, Any]:
    success = bool(payload.get("success"))
    data = _strip_ok_field(payload.get("data")) if "data" in payload else None
    error = payload.get("error")
    normalized = {
        "success": success,
        "data": data if success else None,
        "error": None if success else error,
        "timestamp": str(payload.get("timestamp") or _utc_now_z()),
        "trace_id": str(payload.get("trace_id") or trace_id),
    }
    internal_keys = {"ok", "success", "data", "error", "timestamp", "trace_id", "status_code"}
    for key, value in payload.items():
        if key not in normalized and key not in internal_keys:
            normalized[key] = value
    return normalized


def _normalize_plain_payload(payload: Any, *, status_code: int, trace_id: str) -> dict[str, Any]:
    if _looks_like_envelope(payload):
        return _normalize_existing_envelope(payload, trace_id=trace_id)
    if isinstance(payload, dict) and "ok" in payload:
        ok_value = bool(payload.get("ok"))
        data = _strip_ok_field(payload)
        if ok_value:
            return {
                "success": True,
                "data": data if data else None,
                "error": None,
                "timestamp": _utc_now_z(),
                "trace_id": trace_id,
            }
        message = str(payload.get("detail") or payload.get("message") or payload.get("error") or "Request failed")
        detail_payload = {key: value for key, value in payload.items() if key not in {"ok", "detail", "message", "error"}}
        details = {"http_status": status_code}
        if detail_payload:
            details["payload"] = detail_payload
        return {
            "success": False,
            "data": None,
            "error": {"code": "HTTP_ERROR", "message": message, "details": details},
            "timestamp": _utc_now_z(),
            "trace_id": trace_id,
        }
    if status_code >= 400:
        if isinstance(payload, dict):
            message = "Request failed"
            for key in ("message", "error", "detail"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    message = value
                    break
            details = {"http_status": status_code, "payload": payload}
        else:
            message = payload if isinstance(payload, str) else "Request failed"
            details = {"http_status": status_code}
        return {
            "success": False,
            "data": None,
            "error": {"code": "HTTP_ERROR", "message": str(message), "details": details},
            "timestamp": _utc_now_z(),
            "trace_id": trace_id,
        }
    return {
        "success": True,
        "data": _strip_ok_field(payload),
        "error": None,
        "timestamp": _utc_now_z(),
        "trace_id": trace_id,
    }


def wrap_or_passthrough_payload(state: EnvelopeBufferState) -> tuple[Message, Message] | None:
    if state.start_message is None:
        return None
    raw_body = b"".join(bytes(part.get("body", b"")) for part in state.body_messages)
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        state.passthrough = True
        return None
    status_code = int(state.start_message.get("status", 200))
    wrapped = _normalize_plain_payload(payload, status_code=status_code, trace_id=state.trace_id)
    wrapped_bytes = json.dumps(wrapped, ensure_ascii=False).encode("utf-8")
    start_headers = list(state.start_message.get("headers", []))
    start_headers = _remove_header(start_headers, b"content-length")
    start_headers = _upsert_header(start_headers, b"content-length", str(len(wrapped_bytes)).encode("latin-1"))
    start_headers = _upsert_header(start_headers, b"content-type", b"application/json; charset=utf-8")
    start_message = dict(state.start_message)
    start_message["headers"] = start_headers
    body_message: Message = {
        "type": "http.response.body",
        "body": wrapped_bytes,
        "more_body": False,
    }
    return start_message, body_message


def flush_passthrough(state: EnvelopeBufferState) -> list[Message]:
    if state.start_message is None:
        return []
    messages = [state.start_message, *state.body_messages]
    state.start_message = None
    state.body_messages = []
    return messages


class ResponseEnvelopeMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def _handle_start_message(self, *, state: EnvelopeBufferState, scope: Scope, message: Message, send: Send) -> None:
        capture_start_message(state, message, scope=scope)
        if not state.should_buffer:
            start_message = state.start_message
            state.start_message = None
            if start_message is not None:
                await send(start_message)

    async def _handle_body_message(self, *, state: EnvelopeBufferState, message: Message, send: Send) -> None:
        if not state.should_buffer:
            await send(message)
            return

        is_final = buffer_json_body(state, message)
        if state.passthrough:
            for passthrough_message in flush_passthrough(state):
                await send(passthrough_message)
            return
        if not is_final:
            return

        wrapped_messages = wrap_or_passthrough_payload(state)
        if wrapped_messages is None:
            for passthrough_message in flush_passthrough(state):
                await send(passthrough_message)
            return

        start_message, body_message = wrapped_messages
        state.start_message = None
        state.body_messages = []
        await send(start_message)
        await send(body_message)

    async def _handle_message(self, *, state: EnvelopeBufferState, scope: Scope, message: Message, send: Send) -> None:
        if message["type"] == "http.response.start":
            await self._handle_start_message(state=state, scope=scope, message=message, send=send)
            return
        if message["type"] != "http.response.body" or state.start_message is None:
            await send(message)
            return
        await self._handle_body_message(state=state, message=message, send=send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not should_wrap_scope(scope):
            await self.app(scope, receive, send)
            return

        state = EnvelopeBufferState()

        async def _send(message: Message) -> None:
            await self._handle_message(state=state, scope=scope, message=message, send=send)

        await self.app(scope, receive, _send)


def add_response_envelope_middleware(app: FastAPI) -> None:
    app.add_middleware(ResponseEnvelopeMiddleware)
