from __future__ import annotations

import re

from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user

    # Minimal endpoints to exercise middleware without depending on DB.
    async def ok_handler():
        return {"ok": True, "hello": "world"}

    async def fail_handler():
        # NOTE: status_code stays 200; ok=False should still become success=False.
        return {"ok": False, "detail": "bad"}

    async def already_enveloped_handler():
        return {"success": True, "data": {"ok": True, "x": 1}, "error": None, "status_code": 200}

    app.add_api_route("/admin/_contract_ok", ok_handler, methods=["GET"], response_class=JSONResponse)
    app.add_api_route("/admin/_contract_fail", fail_handler, methods=["GET"], response_class=JSONResponse)
    app.add_api_route("/admin/_contract_enveloped", already_enveloped_handler, methods=["GET"], response_class=JSONResponse)

    return TestClient(app)


def test_envelope_success_and_trace_header_match():
    with _make_client() as c:
        r = c.get("/admin/_contract_ok")
        assert r.status_code == 200
        obj = r.json()

        assert obj.get("success") is True
        assert obj.get("error") is None
        assert obj.get("data") == {"hello": "world"}

        assert isinstance(obj.get("trace_id"), str) and obj["trace_id"].strip()
        assert r.headers.get("x-trace-id") == obj["trace_id"]

        ts = str(obj.get("timestamp") or "")
        assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", ts), ts


def test_envelope_absorb_ok_false_even_with_http_200():
    with _make_client() as c:
        r = c.get("/admin/_contract_fail")
        assert r.status_code == 200
        obj = r.json()

        assert obj.get("success") is False
        assert obj.get("data") is None
        err = obj.get("error") or {}
        assert "bad" in str(err.get("message") or "")
        details = err.get("details") or {}
        assert details.get("http_status") == 200


def test_envelope_keeps_existing_envelope_but_normalizes_fields():
    with _make_client() as c:
        r = c.get("/admin/_contract_enveloped")
        assert r.status_code == 200
        obj = r.json()

        assert obj.get("success") is True
        assert obj.get("data") == {"x": 1}  # ok stripped from data
        assert obj.get("error") is None
        assert "timestamp" in obj and isinstance(obj.get("timestamp"), str)
        assert "trace_id" in obj and isinstance(obj.get("trace_id"), str)
        assert "status_code" not in obj
