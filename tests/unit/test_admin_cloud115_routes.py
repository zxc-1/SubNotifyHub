from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import admin.routes_cloud115 as routes_cloud115


@pytest.mark.asyncio
async def test_cloud115_qrcode_start_rejects_invalid_json_without_starting_login(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    async def _fake_qrcode_start(payload):  # type: ignore[no-untyped-def]
        calls.append(payload)
        return {"ok": True, "qid": "started"}

    request = SimpleNamespace(json=AsyncMock(side_effect=ValueError("invalid json")))
    monkeypatch.setattr(routes_cloud115.cloud115_uc, "qrcode_start", _fake_qrcode_start)

    with pytest.raises(routes_cloud115._routes_base.HTTPException) as exc:
        await routes_cloud115.admin_cloud115_qrcode_start(request, user="admin")

    assert exc.value.status_code == 400
    assert exc.value.detail == "INVALID_JSON"
    assert calls == []


@pytest.mark.asyncio
async def test_cloud115_qrcode_start_rejects_non_object_json_without_starting_login(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    async def _fake_qrcode_start(payload):  # type: ignore[no-untyped-def]
        calls.append(payload)
        return {"ok": True, "qid": "started"}

    request = SimpleNamespace(json=AsyncMock(return_value=["not", "object"]))
    monkeypatch.setattr(routes_cloud115.cloud115_uc, "qrcode_start", _fake_qrcode_start)

    with pytest.raises(routes_cloud115._routes_base.HTTPException) as exc:
        await routes_cloud115.admin_cloud115_qrcode_start(request, user="admin")

    assert exc.value.status_code == 400
    assert exc.value.detail == "JSON_OBJECT_REQUIRED"
    assert calls == []


@pytest.mark.asyncio
async def test_cloud115_qrcode_start_passes_valid_json_object(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    async def _fake_qrcode_start(payload):  # type: ignore[no-untyped-def]
        calls.append(payload)
        return {"ok": True, "qid": "started"}

    request = SimpleNamespace(json=AsyncMock(return_value={"app": "web"}))
    monkeypatch.setattr(routes_cloud115.cloud115_uc, "qrcode_start", _fake_qrcode_start)

    result = await routes_cloud115.admin_cloud115_qrcode_start(request, user="admin")

    assert result == {"ok": True, "qid": "started"}
    assert calls == [{"app": "web"}]
