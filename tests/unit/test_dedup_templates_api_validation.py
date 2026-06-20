from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.responses import JSONResponse

import services.dedup as dedup_module
from services.dedup.api.templates import create_template, delete_template, get_template_detail, get_templates, set_active_template
from services.dedup.stores.template_store import TemplateStoreError


class _Request:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

    async def json(self) -> dict[str, Any]:
        return dict(self._body)


@pytest.mark.asyncio
async def test_get_templates_uses_canonical_active_template_when_store_active_name_is_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        def get_all_templates(self) -> list[Any]:
            return [
                type("Template", (), {"name": "default", "display_name": "默认", "description": "默认模板", "is_builtin": True})(),
                type("Template", (), {"name": "custom", "display_name": "自定义", "description": "自定义模板", "is_builtin": False})(),
            ]

        def get_active_template_name(self) -> str:
            return "missing"

        def get_active_template(self) -> Any:
            return type("Template", (), {"name": "default"})()

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await get_templates(_Request({}), user="admin")

    assert not isinstance(response, JSONResponse)
    assert response["success"] is True
    assert response["data"]["active_template"] == "default"
    templates = {item["name"]: item for item in response["data"]["templates"]}
    assert templates["default"]["is_active"] is True
    assert templates["custom"]["is_active"] is False


@pytest.mark.asyncio
async def test_get_templates_maps_store_read_failure_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def get_all_templates(self) -> list[Any]:
            raise TemplateStoreError("templates file is unreadable")

        def get_active_template(self) -> Any:
            raise AssertionError("active template must not be read after list failure")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await get_templates(_Request({}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.templates.load_failed"


@pytest.mark.asyncio
async def test_get_template_detail_maps_store_read_failure_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def get_template(self, name: str) -> Any:  # noqa: ARG002
            raise TemplateStoreError("templates file is unreadable")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await get_template_detail(_Request({}), name="custom", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.templates.load_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [{}, {"name": "   ", "display_name": "空白模板"}])
async def test_create_template_rejects_missing_or_blank_name(
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, Any],
) -> None:
    calls: list[Any] = []

    class Store:
        def create_template(self, template: Any) -> Any:
            calls.append(template)
            return template

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await create_template(_Request(body), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"name": "custom", "normal_weights": []},
        {"name": "custom", "adult_weights": "oops"},
    ],
)
async def test_create_template_rejects_non_object_weight_groups(
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, Any],
) -> None:
    calls: list[Any] = []

    class Store:
        def create_template(self, template: Any) -> Any:
            calls.append(template)
            return template

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await create_template(_Request(body), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"name": "custom", "normal_weights": {"resolution": "30"}},
        {"name": "custom", "adult_weights": {"subtitle": True}},
    ],
)
async def test_create_template_rejects_non_integer_weight_values(
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, Any],
) -> None:
    calls: list[Any] = []

    class Store:
        def create_template(self, template: Any) -> Any:
            calls.append(template)
            return template

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await create_template(_Request(body), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"name": "custom", "display_name": 123},
        {"name": "custom", "description": ["bad"]},
    ],
)
async def test_create_template_rejects_non_string_text_fields(
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, Any],
) -> None:
    calls: list[Any] = []

    class Store:
        def create_template(self, template: Any) -> Any:
            calls.append(template)
            return template

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await create_template(_Request(body), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert calls == []


@pytest.mark.asyncio
async def test_create_template_maps_duplicate_store_error_to_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def create_template(self, template: Any) -> Any:  # noqa: ARG002
            raise TemplateStoreError("Template already exists: custom")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await create_template(_Request({"name": "custom", "display_name": "重复模板"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_create_template_maps_builtin_name_store_error_to_bad_request(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def create_template(self, template: Any) -> Any:  # noqa: ARG002
            raise TemplateStoreError("Cannot use builtin template name: default")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await create_template(_Request({"name": "default", "display_name": "内置模板"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_create_template_maps_store_persistence_error_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def create_template(self, template: Any) -> Any:  # noqa: ARG002
            raise TemplateStoreError("disk is read-only")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await create_template(_Request({"name": "custom", "display_name": "保存失败"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.templates.persist_failed"


@pytest.mark.asyncio
async def test_set_active_template_rejects_blank_name(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    class Store:
        def set_active_template(self, name: str) -> Any:
            calls.append(name)
            return None

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await set_active_template(_Request({"name": "   "}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert calls == []


@pytest.mark.asyncio
async def test_set_active_template_maps_missing_template_to_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def set_active_template(self, name: str) -> Any:  # noqa: ARG002
            raise TemplateStoreError("Template not found: missing")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await set_active_template(_Request({"name": "missing"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_set_active_template_maps_store_persistence_error_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def set_active_template(self, name: str) -> Any:  # noqa: ARG002
            raise TemplateStoreError("disk is read-only")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await set_active_template(_Request({"name": "custom"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.templates.persist_failed"


@pytest.mark.asyncio
async def test_delete_template_maps_store_persistence_error_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        def is_builtin(self, name: str) -> bool:  # noqa: ARG002
            return False

        def delete_template(self, name: str) -> bool:  # noqa: ARG002
            raise TemplateStoreError("disk is read-only")

    monkeypatch.setattr(dedup_module, "get_template_store", lambda: Store())

    response = await delete_template(_Request({}), name="custom", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.templates.persist_failed"
