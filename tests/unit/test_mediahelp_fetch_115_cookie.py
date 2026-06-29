from __future__ import annotations

from typing import Any

import pytest

from forward_bridge import mh_api


def _envelope(accounts: list[dict[str, Any]]) -> dict[str, Any]:
    return {"code": 0, "message": "success", "data": {"accounts": accounts, "total": len(accounts)}}


@pytest.mark.asyncio
async def test_fetch_default_115_cookie_prefers_default_active_drive115(monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = [
        {"external_id": "q1", "cloud_type": "quark", "cookie": "__pus=zzz", "is_default": True, "is_active": True, "name": "夸克1"},
        {"external_id": "a1", "cloud_type": "drive115", "cookie": "UID=aaa;CID=bbb;SEID=ccc", "is_default": False, "is_active": True, "name": "115备用"},
        {"external_id": "a2", "cloud_type": "drive115", "cookie": "UID=ddd;CID=eee;SEID=fff", "is_default": True, "is_active": True, "name": "115主号"},
    ]

    async def fake_request(method: str, url: str, **kwargs: Any) -> tuple[int, Any, Any, str]:
        assert method == "GET"
        assert url.endswith("/api/v1/cloud-accounts")
        return 200, _envelope(accounts), None, ""

    monkeypatch.setattr(mh_api, "mh_request_json", fake_request)
    monkeypatch.setattr(mh_api, "get_mediahelp_base", lambda: "http://mh.local")

    result = await mh_api.mh_fetch_default_115_cookie()

    assert result["ok"] is True
    assert result["cookie"] == "UID=ddd;CID=eee;SEID=fff"
    assert result["external_id"] == "a2"
    assert result["account_name"] == "115主号"


@pytest.mark.asyncio
async def test_fetch_default_115_cookie_falls_back_to_first_active_when_no_default(monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = [
        {"external_id": "a1", "cloud_type": "drive115", "cookie": "UID=aaa;CID=bbb;SEID=ccc", "is_default": False, "is_active": True, "name": "115号A"},
    ]

    async def fake_request(method: str, url: str, **kwargs: Any) -> tuple[int, Any, Any, str]:
        return 200, _envelope(accounts), None, ""

    monkeypatch.setattr(mh_api, "mh_request_json", fake_request)
    monkeypatch.setattr(mh_api, "get_mediahelp_base", lambda: "http://mh.local")

    result = await mh_api.mh_fetch_default_115_cookie()

    assert result["ok"] is True
    assert result["cookie"] == "UID=aaa;CID=bbb;SEID=ccc"
    assert result["external_id"] == "a1"


@pytest.mark.asyncio
async def test_fetch_default_115_cookie_fetches_detail_when_list_omits_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = [
        {"external_id": "a2", "cloud_type": "drive115", "is_default": True, "is_active": True, "name": "115主号"},
    ]
    calls: list[str] = []

    async def fake_request(method: str, url: str, **kwargs: Any) -> tuple[int, Any, Any, str]:
        calls.append(url)
        if url.endswith("/api/v1/cloud-accounts"):
            return 200, _envelope(accounts), None, ""
        if url.endswith("/api/v1/cloud-accounts/a2"):
            return 200, {"data": {"cookie": "UID=detail;CID=detail;SEID=detail"}}, None, ""
        return 404, {}, "HTTP 404", ""

    monkeypatch.setattr(mh_api, "mh_request_json", fake_request)
    monkeypatch.setattr(mh_api, "get_mediahelp_base", lambda: "http://mh.local")

    result = await mh_api.mh_fetch_default_115_cookie()

    assert result["ok"] is True
    assert result["cookie"] == "UID=detail;CID=detail;SEID=detail"
    assert result["external_id"] == "a2"
    assert calls == [
        "http://mh.local/api/v1/cloud-accounts",
        "http://mh.local/api/v1/cloud-accounts/a2",
    ]


@pytest.mark.asyncio
async def test_fetch_default_115_cookie_no_drive115_account(monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = [
        {"external_id": "q1", "cloud_type": "quark", "cookie": "__pus=zzz", "is_default": True, "is_active": True, "name": "夸克1"},
    ]

    async def fake_request(method: str, url: str, **kwargs: Any) -> tuple[int, Any, Any, str]:
        return 200, _envelope(accounts), None, ""

    monkeypatch.setattr(mh_api, "mh_request_json", fake_request)
    monkeypatch.setattr(mh_api, "get_mediahelp_base", lambda: "http://mh.local")

    result = await mh_api.mh_fetch_default_115_cookie()

    assert result["ok"] is False
    assert "115" in (result.get("detail") or "")


@pytest.mark.asyncio
async def test_fetch_default_115_cookie_skips_inactive_and_empty_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = [
        {"external_id": "a0", "cloud_type": "drive115", "cookie": "", "is_default": True, "is_active": True, "name": "空cookie"},
        {"external_id": "a1", "cloud_type": "drive115", "cookie": "UID=x;CID=y;SEID=z", "is_default": False, "is_active": False, "name": "停用"},
        {"external_id": "a2", "cloud_type": "drive115", "cookie": "UID=ok;CID=ok;SEID=ok", "is_default": False, "is_active": True, "name": "可用号"},
    ]

    async def fake_request(method: str, url: str, **kwargs: Any) -> tuple[int, Any, Any, str]:
        return 200, _envelope(accounts), None, ""

    monkeypatch.setattr(mh_api, "mh_request_json", fake_request)
    monkeypatch.setattr(mh_api, "get_mediahelp_base", lambda: "http://mh.local")

    result = await mh_api.mh_fetch_default_115_cookie()

    assert result["ok"] is True
    assert result["external_id"] == "a2"
    assert result["cookie"] == "UID=ok;CID=ok;SEID=ok"


@pytest.mark.asyncio
async def test_fetch_default_115_cookie_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_request(method: str, url: str, **kwargs: Any) -> tuple[int, Any, Any, str]:
        return 401, None, None, "unauthorized"

    monkeypatch.setattr(mh_api, "mh_request_json", fake_request)
    monkeypatch.setattr(mh_api, "get_mediahelp_base", lambda: "http://mh.local")

    result = await mh_api.mh_fetch_default_115_cookie()

    assert result["ok"] is False


@pytest.mark.asyncio
async def test_fetch_default_115_cookie_missing_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mh_api, "get_mediahelp_base", lambda: "")

    result = await mh_api.mh_fetch_default_115_cookie()

    assert result["ok"] is False
    assert "BASE" in (result.get("detail") or "").upper()
