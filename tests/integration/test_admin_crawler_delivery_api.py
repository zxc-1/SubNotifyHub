from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from services.crawler.delivery_target import DeliveryTarget
from tests.integration.test_admin_crawler_api import _ok_data


def _err_obj(body: dict[str, Any]) -> dict[str, Any]:
    assert isinstance(body, dict), f"envelope must be dict, got {type(body).__name__}"
    assert body.get("success") is False, f"expected success=False, got {body!r}"
    err = body.get("error") or {}
    assert isinstance(err, dict), f"error must be dict, got {type(err).__name__}"
    return err


pytest_plugins = ("tests.integration.admin_crawler_api_fixtures",)

if TYPE_CHECKING:
    from tests.integration.admin_crawler_api_fixtures import StubUsecase


def test_deliver_forwards_explicit_candidate_with_default_target(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected_target = DeliveryTarget(provider="115", directory_cid=42)
    monkeypatch.setattr(crawler_api, "_resolve_default_deliver_target", lambda: expected_target)
    stub_uc._set(
        "deliver_item",
        {
            "ok": True,
            "data": {
                "queued": True,
                "provider": "115",
                "mode": "explicit",
                "requested_article_id": "123",
                "selected_article_id": "456",
                "target": expected_target.to_payload(),
            },
            "meta": {},
            "error": None,
        },
    )

    response = client.post(
        "/admin/crawler/api/posters/deliver?id=123",
        json={"mode": "explicit", "selected_article_id": "456"},
    )

    assert response.status_code == 200
    data = _ok_data(response.json())
    assert data["mode"] == "explicit"
    assert data["queued"] is True
    assert data["requested_article_id"] == "123"
    assert data["selected_article_id"] == "456"
    assert data["target"] == expected_target.to_payload()
    _name, kwargs = stub_uc.calls[-1]
    assert kwargs["body"] == {
        "mode": "explicit",
        "selected_article_id": "456",
        **expected_target.to_payload(),
    }


def test_deliver_returns_stable_error_when_no_default_target_is_enabled(
    client: TestClient,
    stub_uc: StubUsecase,
    tmp_path: Any,
) -> None:
    overrides_path = tmp_path / "overrides.json"
    overrides_path.write_text(
        json.dumps(
            {
                "deliver_115": {"enabled": False, "save_path": "/115-from-settings"},
                "deliver_cd2": {"enabled": False, "save_path": "/cd2-from-settings"},
                "deliver_defaults": {
                    "target": "115",
                    "directory_cid_115": 42,
                    "directory_label_115": "Movies",
                },
            }
        ),
        encoding="utf-8",
    )

    resp = client.post("/admin/crawler/api/posters/deliver?id=123")

    assert resp.status_code == 200, resp.text
    err = _err_obj(resp.json())
    assert err["code"] == "INVALID_DELIVERY_TARGET"
    assert err["message"] == "unknown_delivery_target"
    assert all(name != "deliver_item" for name, _kwargs in stub_uc.calls)


def test_deliver_expands_duplicate_result_fields_at_top_level(
    client: TestClient,
    stub_uc: StubUsecase,
) -> None:
    stub_uc._set(
        "deliver_item",
        {
            "ok": True,
            "data": {
                "queued": False,
                "already": True,
                "requeued": True,
                "task_id": "task-123",
                "status": "success",
                "provider": "115",
                "deliver_to": "115",
                "mode": "auto",
                "requested_article_id": "123",
                "selected_article_id": "456",
                "target": {"provider": "115", "directory_cid": 42, "save_path": None},
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.post(
        "/admin/crawler/api/posters/deliver?id=123",
        json={"mode": "auto", "provider": "115", "directory_cid": 42},
    )

    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["queued"] is False
    assert data["already"] is True
    assert data["requeued"] is True
    assert data["task_id"] == "task-123"
    assert data["status"] == "success"
    assert data["provider"] == "115"
    assert data["deliver_to"] == "115"
