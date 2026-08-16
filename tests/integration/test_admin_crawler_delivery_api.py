from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from services.crawler.delivery_target import DeliveryTarget
from tests.integration.test_admin_crawler_api import _ok_data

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
    assert data["requested_article_id"] == "123"
    assert data["selected_article_id"] == "456"
    assert data["target"] == expected_target.to_payload()
    _name, kwargs = stub_uc.calls[-1]
    assert kwargs["body"] == {
        "mode": "explicit",
        "selected_article_id": "456",
        **expected_target.to_payload(),
    }
