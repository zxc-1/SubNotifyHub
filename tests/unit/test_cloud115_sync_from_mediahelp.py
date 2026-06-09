from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.cloud115 import usecases as cloud115_usecases


@pytest.mark.asyncio
async def test_sync_cookie_from_mediahelp_returns_cookie_for_form(monkeypatch: pytest.MonkeyPatch) -> None:
    """成功路径：取到 cookie → 探活通过 → 返回 cookie 给前端填表单（不直接写 env）。"""
    seen: dict[str, Any] = {}

    async def fake_fetch() -> dict[str, Any]:
        return {"ok": True, "cookie": "UID=ok;CID=ok;SEID=ok", "external_id": "a2", "account_name": "115主号"}

    async def fake_probe(*, cookie: str) -> dict[str, Any]:
        seen["probed_cookie"] = cookie
        return {"ok": True, "uid": "ok"}

    monkeypatch.setattr(cloud115_usecases, "get_settings", lambda: SimpleNamespace(MEDIAHELP_BASE="http://mh.local", MEDIAHELP_TOKEN="t"))
    monkeypatch.setattr(cloud115_usecases, "mh_fetch_default_115_cookie", fake_fetch)
    monkeypatch.setattr(cloud115_usecases, "_test_cookie_with_cookie", fake_probe)

    result = await cloud115_usecases.sync_cookie_from_mediahelp()

    assert result["ok"] is True
    assert result["cookie"] == "UID=ok;CID=ok;SEID=ok"
    assert result.get("account_name") == "115主号"
    assert seen["probed_cookie"] == "UID=ok;CID=ok;SEID=ok"


@pytest.mark.asyncio
async def test_sync_cookie_from_mediahelp_missing_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cloud115_usecases, "get_settings", lambda: SimpleNamespace(MEDIAHELP_BASE="http://mh.local", MEDIAHELP_TOKEN=""))

    result = await cloud115_usecases.sync_cookie_from_mediahelp()

    assert result["ok"] is False
    assert "MEDIAHELP" in (result.get("detail") or "").upper()


@pytest.mark.asyncio
async def test_sync_cookie_from_mediahelp_missing_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cloud115_usecases, "get_settings", lambda: SimpleNamespace(MEDIAHELP_BASE="", MEDIAHELP_TOKEN="t"))

    result = await cloud115_usecases.sync_cookie_from_mediahelp()

    assert result["ok"] is False
    assert "MEDIAHELP" in (result.get("detail") or "").upper()


@pytest.mark.asyncio
async def test_sync_cookie_from_mediahelp_fetch_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_fetch() -> dict[str, Any]:
        return {"ok": False, "detail": "未找到 115 账号"}

    monkeypatch.setattr(cloud115_usecases, "get_settings", lambda: SimpleNamespace(MEDIAHELP_BASE="http://mh.local", MEDIAHELP_TOKEN="t"))
    monkeypatch.setattr(cloud115_usecases, "mh_fetch_default_115_cookie", fake_fetch)

    result = await cloud115_usecases.sync_cookie_from_mediahelp()

    assert result["ok"] is False
    assert "115" in (result.get("detail") or "")


@pytest.mark.asyncio
async def test_sync_cookie_from_mediahelp_probe_failed_does_not_return_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    """探活失败：不把 cookie 返回给前端，避免填入一个无效 cookie。"""

    async def fake_fetch() -> dict[str, Any]:
        return {"ok": True, "cookie": "UID=bad;CID=bad;SEID=bad", "external_id": "a1", "account_name": "失效号"}

    async def fake_probe(*, cookie: str) -> dict[str, Any]:
        return {"ok": False, "detail": "cookie 已失效"}

    monkeypatch.setattr(cloud115_usecases, "get_settings", lambda: SimpleNamespace(MEDIAHELP_BASE="http://mh.local", MEDIAHELP_TOKEN="t"))
    monkeypatch.setattr(cloud115_usecases, "mh_fetch_default_115_cookie", fake_fetch)
    monkeypatch.setattr(cloud115_usecases, "_test_cookie_with_cookie", fake_probe)

    result = await cloud115_usecases.sync_cookie_from_mediahelp()

    assert result["ok"] is False
    assert "cookie" not in result
