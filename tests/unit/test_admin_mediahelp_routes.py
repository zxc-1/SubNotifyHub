from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import admin.routes_mediahelp as routes_mediahelp


@pytest.mark.asyncio
async def test_mediahelp_login_rejects_invalid_json_without_login_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    async def _fake_login(payload):  # type: ignore[no-untyped-def]
        calls.append(payload)
        return {"ok": True}

    request = SimpleNamespace(json=AsyncMock(side_effect=ValueError("invalid json")))
    monkeypatch.setattr(routes_mediahelp.mediahelp_uc, "login", _fake_login)

    with pytest.raises(routes_mediahelp._routes_base.HTTPException) as exc:
        await routes_mediahelp.admin_mediahelp_login(request, user="admin")

    assert exc.value.status_code == 400
    assert exc.value.detail == "INVALID_JSON"
    assert calls == []


@pytest.mark.asyncio
async def test_mediahelp_login_rejects_non_object_json_without_login_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    async def _fake_login(payload):  # type: ignore[no-untyped-def]
        calls.append(payload)
        return {"ok": True}

    request = SimpleNamespace(json=AsyncMock(return_value=["not", "object"]))
    monkeypatch.setattr(routes_mediahelp.mediahelp_uc, "login", _fake_login)

    with pytest.raises(routes_mediahelp._routes_base.HTTPException) as exc:
        await routes_mediahelp.admin_mediahelp_login(request, user="admin")

    assert exc.value.status_code == 400
    assert exc.value.detail == "JSON_OBJECT_REQUIRED"
    assert calls == []


@pytest.mark.asyncio
async def test_mediahelp_login_passes_valid_json_object(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    async def _fake_login(payload):  # type: ignore[no-untyped-def]
        calls.append(payload)
        return {"ok": True}

    request = SimpleNamespace(json=AsyncMock(return_value={"username": "u", "password": "p"}))
    monkeypatch.setattr(routes_mediahelp.mediahelp_uc, "login", _fake_login)

    result = await routes_mediahelp.admin_mediahelp_login(request, user="admin")

    assert result == {"ok": True}
    assert calls == [{"username": "u", "password": "p"}]
