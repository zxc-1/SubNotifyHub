from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.responses import JSONResponse

import services.dedup as dedup_module
from services.dedup.api import templates as templates_api
from services.dedup.stores.template_store import TemplateStoreError


class _CreateRequest:
    async def json(self) -> dict[str, Any]:
        return {
            "name": "quality_first",
            "display_name": "duplicate",
            "description": "duplicate builtin name",
            "normal_weights": {},
            "adult_weights": {},
        }


class _ActiveRequest:
    async def json(self) -> dict[str, str]:
        return {"name": "missing-template"}


def _body(response: JSONResponse) -> dict[str, Any]:
    return json.loads(response.body.decode("utf-8"))


pytestmark = pytest.mark.asyncio


async def test_create_template_store_conflict_returns_controlled_409(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Store:
        def create_template(self, template: Any) -> None:
            raise TemplateStoreError(f"Cannot use builtin template name: {template.name}")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: _Store())

    response = await templates_api.create_template(_CreateRequest(), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    payload = _body(response)
    assert payload["error"]["code"] == "dedup.templates.conflict"
    assert "quality_first" in payload["error"]["message"]


async def test_delete_template_store_error_returns_controlled_400(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Store:
        def is_builtin(self, name: str) -> bool:
            return False

        def delete_template(self, name: str) -> bool:
            raise TemplateStoreError(f"Cannot delete builtin template: {name}")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: _Store())

    response = await templates_api.delete_template(SimpleNamespace(), name="quality_first", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = _body(response)
    assert payload["error"]["code"] == "dedup.templates.cannot_delete_builtin"
    assert "quality_first" in payload["error"]["message"]


async def test_set_active_template_missing_name_returns_controlled_404(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Store:
        def set_active_template(self, name: str) -> None:
            raise TemplateStoreError(f"Template not found: {name}")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: _Store())

    response = await templates_api.set_active_template(_ActiveRequest(), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    payload = _body(response)
    assert payload["error"]["code"] == "dedup.templates.not_found"
    assert "missing-template" in payload["error"]["message"]
