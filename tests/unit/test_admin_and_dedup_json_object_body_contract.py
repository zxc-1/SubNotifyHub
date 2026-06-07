from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_auth import _read_mapping_or_form
from admin.routes_base import get_admin_user
from admin.routes_hotlist import _read_json_object
from core.bootstrap import create_app
from services.dedup.api.base import _json_object_or_error
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.models import CleanResult


@dataclass
class JsonRequestStub:
    payload: Any = None
    json_exc: Exception | None = None
    form_payload: dict[str, Any] | None = None

    async def json(self) -> Any:
        if self.json_exc is not None:
            raise self.json_exc
        return self.payload

    async def form(self) -> dict[str, Any]:
        return dict(self.form_payload or {})


@pytest.mark.asyncio
async def test_dedup_json_object_helper_accepts_only_json_objects() -> None:
    assert await _json_object_or_error(JsonRequestStub({"file_ids": []})) == {"file_ids": []}

    for payload in ([], "text", 1):
        with pytest.raises(HTTPException) as exc:
            await _json_object_or_error(JsonRequestStub(payload))
        assert exc.value.status_code == 400
        assert exc.value.detail == "JSON_OBJECT_REQUIRED"

    with pytest.raises(HTTPException) as exc:
        await _json_object_or_error(JsonRequestStub(json_exc=ValueError("bad json")))
    assert exc.value.status_code == 400
    assert exc.value.detail == "INVALID_JSON"


@pytest.mark.asyncio
async def test_admin_auth_json_reader_rejects_non_object_json_and_falls_back_to_form() -> None:
    assert await _read_mapping_or_form(JsonRequestStub({"username": "admin"})) == {"username": "admin"}
    assert await _read_mapping_or_form(JsonRequestStub(json_exc=ValueError("bad json"), form_payload={"username": "form"})) == {"username": "form"}

    with pytest.raises(HTTPException) as exc:
        await _read_mapping_or_form(JsonRequestStub([]))
    assert exc.value.status_code == 400
    assert exc.value.detail == "JSON_OBJECT_REQUIRED"


@pytest.mark.asyncio
async def test_admin_hotlist_json_reader_rejects_non_object_json() -> None:
    assert await _read_json_object(JsonRequestStub({"chat_id": 1})) == {"chat_id": 1}

    with pytest.raises(HTTPException) as exc:
        await _read_json_object(JsonRequestStub([]))
    assert exc.value.status_code == 400
    assert exc.value.detail == "JSON_OBJECT_REQUIRED"

    with pytest.raises(HTTPException) as exc:
        await _read_json_object(JsonRequestStub(json_exc=ValueError("bad json")))
    assert exc.value.status_code == 400
    assert exc.value.detail == "INVALID_JSON"


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user():
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


def test_dedup_clean_endpoint_returns_400_for_json_array_body(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def clean_files(self, request):
            raise AssertionError("non-object JSON must not reach cleaner")

        async def preview_clean(self, request):
            raise AssertionError("non-object JSON must not reach cleaner")

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/clean", json=[])

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["message"] == "JSON_OBJECT_REQUIRED"


def test_dedup_clean_endpoint_still_accepts_json_object_body(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Cleaner:
        async def clean_files(self, request):
            assert request.file_ids == ["file-1"]
            return CleanResult(success_count=1, failed_count=0, skipped_count=0)

    monkeypatch.setattr(dedup_module, "get_cleaner", lambda: _Cleaner())

    with _make_client() as client:
        response = client.post("/admin/api/dedup/clean", json={"file_ids": ["file-1"], "action": "trash"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["success_count"] == 1
