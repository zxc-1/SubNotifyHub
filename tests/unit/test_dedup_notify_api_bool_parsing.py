from __future__ import annotations

from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup as dedup_module
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user
from services.dedup.api.notify import update_notify_config
from services.dedup.services.notifier import DedupNotifier, NotifyConfig


class _Request:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

    async def json(self) -> dict[str, Any]:
        return dict(self._body)


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app)


@pytest.mark.asyncio
async def test_update_notify_config_parses_string_false_bool_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, NotifyConfig] = {}

    class Notifier:
        async def update_config(self, config: NotifyConfig) -> None:
            captured["config"] = config

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    response = await update_notify_config(
        _Request(
            {
                "enabled": "false",
                "on_scan_complete": "false",
                "on_clean_complete": "false",
                "on_duplicate_found": "false",
                "on_error": "false",
            }
        ),
        user="admin",
    )

    config = captured["config"]
    assert response["success"] is True
    assert config.enabled is False
    assert config.on_scan_complete is False
    assert config.on_clean_complete is False
    assert config.on_duplicate_detected is False
    assert config.on_error is False
    assert response["data"]["enabled"] is False
    assert response["data"]["on_scan_complete"] is False
    assert response["data"]["on_clean_complete"] is False
    assert response["data"]["on_duplicate_found"] is False
    assert response["data"]["on_error"] is False


@pytest.mark.asyncio
async def test_update_notify_config_partial_put_preserves_existing_flags_and_quiet_hours(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, NotifyConfig] = {}

    class Notifier:
        async def get_config(self) -> NotifyConfig:
            return NotifyConfig(
                enabled=True,
                on_scan_complete=False,
                on_clean_complete=False,
                on_duplicate_detected=True,
                on_error=False,
                quiet_hours_start=22,
                quiet_hours_end=7,
            )

        async def update_config(self, config: NotifyConfig) -> None:
            captured["config"] = config

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    response = await update_notify_config(_Request({"enabled": "false"}), user="admin")

    config = captured["config"]
    assert response["success"] is True
    assert config.enabled is False
    assert config.on_scan_complete is False
    assert config.on_clean_complete is False
    assert config.on_duplicate_detected is True
    assert config.on_error is False
    assert config.quiet_hours_start == 22
    assert config.quiet_hours_end == 7


def test_update_notify_config_returns_stable_persist_failed_when_write_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Notifier:
        async def update_config(self, config: NotifyConfig) -> None:  # noqa: ARG002
            raise OSError("disk full")

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    with _make_client() as client:
        response = client.put(
            "/admin/api/dedup/notify/config",
            json={"enabled": True, "on_scan_complete": True},
        )

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.notify.persist_failed"
    assert "通知配置未保存" in payload["error"]["message"]


def test_update_notify_config_rejects_unknown_bool_literals(monkeypatch: pytest.MonkeyPatch) -> None:
    updated = False

    class Notifier:
        async def get_config(self) -> NotifyConfig:
            return NotifyConfig(enabled=True)

        async def update_config(self, config: NotifyConfig) -> None:  # noqa: ARG002
            nonlocal updated
            updated = True

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    with _make_client() as client:
        response = client.put("/admin/api/dedup/notify/config", json={"enabled": "maybe"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.notify.invalid_bool_field"
    assert updated is False


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("enabled", 2),
        ("enabled", []),
        ("on_error", {}),
    ],
)
def test_update_notify_config_rejects_non_bool_json_values(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: Any,
) -> None:
    updated = False

    class Notifier:
        async def get_config(self) -> NotifyConfig:
            return NotifyConfig(enabled=True)

        async def update_config(self, config: NotifyConfig) -> None:  # noqa: ARG002
            nonlocal updated
            updated = True

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    with _make_client() as client:
        response = client.put("/admin/api/dedup/notify/config", json={field: value})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.notify.invalid_bool_field"
    assert updated is False


def test_get_notify_config_response_includes_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Notifier:
        async def get_config(self) -> NotifyConfig:
            return NotifyConfig(enabled=True, on_error=False)

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/notify/config")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["on_error"] is False


def test_get_notify_config_returns_stable_load_failed_when_config_is_corrupt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    config_path = tmp_path / "dedup_notify_config.json"
    config_path.write_text("{bad json", encoding="utf-8")

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: DedupNotifier(config_path=str(config_path)))

    with _make_client() as client:
        response = client.get("/admin/api/dedup/notify/config")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.notify.config_load_failed"
    assert "通知配置读取失败" in payload["error"]["message"]


def test_get_notify_config_returns_stable_load_failed_when_bool_field_type_is_dirty(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    config_path = tmp_path / "dedup_notify_config.json"
    config_path.write_text('{"enabled": "false"}', encoding="utf-8")

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: DedupNotifier(config_path=str(config_path)))

    with _make_client() as client:
        response = client.get("/admin/api/dedup/notify/config")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.notify.config_load_failed"


def test_get_notify_config_returns_stable_load_failed_when_read_raises_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Notifier:
        async def get_config(self) -> NotifyConfig:
            raise OSError("notify config unreadable")

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    with _make_client() as client:
        response = client.get("/admin/api/dedup/notify/config")

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.notify.config_load_failed"


def test_update_notify_config_returns_stable_load_failed_when_existing_read_raises_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updated = False

    class Notifier:
        async def get_config(self) -> NotifyConfig:
            raise OSError("notify config unreadable")

        async def update_config(self, config: NotifyConfig) -> None:  # noqa: ARG002
            nonlocal updated
            updated = True

    monkeypatch.setattr(dedup_module, "get_dedup_notifier", lambda: Notifier())

    with _make_client() as client:
        response = client.put("/admin/api/dedup/notify/config", json={"enabled": False})

    assert response.status_code == 500
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.notify.config_load_failed"
    assert updated is False
