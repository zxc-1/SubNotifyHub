from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import admin.routes_ui as routes_ui


@pytest.mark.asyncio
async def test_ui_prefs_save_rejects_invalid_json_without_saving_empty_prefs(monkeypatch: pytest.MonkeyPatch) -> None:
    saved: list[dict[str, object]] = []

    class _FakeUsecase:
        async def save_prefs(self, body):  # type: ignore[no-untyped-def]
            saved.append(dict(body))

    request = SimpleNamespace(
        json=AsyncMock(side_effect=ValueError("invalid json")),
    )
    monkeypatch.setattr(routes_ui, "get_admin_user", lambda _request: "admin")
    monkeypatch.setattr(routes_ui, "get_ui_prefs_usecase", lambda: _FakeUsecase())

    with pytest.raises(routes_ui.HTTPException) as exc:
        await routes_ui.api_save_ui_prefs(request)

    assert exc.value.status_code == 400
    assert exc.value.detail == "INVALID_JSON"
    assert saved == []


@pytest.mark.asyncio
async def test_ui_prefs_save_accepts_valid_json_object(monkeypatch: pytest.MonkeyPatch) -> None:
    saved: list[dict[str, object]] = []

    class _FakeUsecase:
        async def save_prefs(self, body):  # type: ignore[no-untyped-def]
            saved.append(dict(body))

    request = SimpleNamespace(json=AsyncMock(return_value={"ui_density": "compact"}))
    monkeypatch.setattr(routes_ui, "get_admin_user", lambda _request: "admin")
    monkeypatch.setattr(routes_ui, "get_ui_prefs_usecase", lambda: _FakeUsecase())

    result = await routes_ui.api_save_ui_prefs(request)

    assert result == {"ok": True}
    assert saved == [{"ui_density": "compact"}]
