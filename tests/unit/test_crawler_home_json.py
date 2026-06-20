from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from services.crawler.item_handlers import home_json

pytestmark = pytest.mark.asyncio


def _resp_ok(data: dict[str, Any], meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": dict(meta or {})}


def _resp_err(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message, "details": details or {}}}


async def test_home_json_does_not_cache_error_fallback() -> None:
    calls: list[str] = []
    cache: dict[str, tuple[float, dict[str, Any]]] = {}

    class _Pool:
        async def fetchall(self, *_args: Any) -> list[dict[str, Any]]:
            calls.append("fetchall")
            return [{"name": "高清中文字幕", "count": 3}]

    async def get_pool(_request: object) -> _Pool:
        calls.append("get_pool")
        if calls.count("get_pool") == 1:
            raise RuntimeError("pool unavailable")
        return _Pool()

    first = await home_json(
        request=object(),
        range="all",
        source="",
        get_pool=get_pool,
        resp_ok=_resp_ok,
        resp_err=_resp_err,
        now_ts=lambda: 1000.0,
        home_cache=cache,
        home_cache_ttl_s=60.0,
        utc_now=lambda: datetime(2026, 6, 8, tzinfo=timezone.utc),
    )
    second = await home_json(
        request=object(),
        range="all",
        source="",
        get_pool=get_pool,
        resp_ok=_resp_ok,
        resp_err=_resp_err,
        now_ts=lambda: 1001.0,
        home_cache=cache,
        home_cache_ttl_s=60.0,
        utc_now=lambda: datetime(2026, 6, 8, tzinfo=timezone.utc),
    )

    assert first["data"]["sections"] == []
    assert second["data"]["sections"] == [{"name": "高清中文字幕", "count": 3}]
    assert calls == ["get_pool", "get_pool", "fetchall"]


async def test_home_json_cache_is_scoped_per_app_context() -> None:
    cache: dict[str, tuple[float, dict[str, Any]]] = {}
    calls: list[str] = []

    class _Pool:
        def __init__(self, section: str) -> None:
            self.section = section

        async def fetchall(self, *_args: Any) -> list[dict[str, Any]]:
            calls.append(self.section)
            return [{"name": self.section, "count": 1}]

    request_a = type("Request", (), {"app": object()})()
    request_b = type("Request", (), {"app": object()})()

    async def get_pool(request: object) -> _Pool:
        if request is request_a:
            return _Pool("A区")
        return _Pool("B区")

    first = await home_json(
        request=request_a,
        range="all",
        source="sehuatang",
        get_pool=get_pool,
        resp_ok=_resp_ok,
        resp_err=_resp_err,
        now_ts=lambda: 1000.0,
        home_cache=cache,
        home_cache_ttl_s=60.0,
        utc_now=lambda: datetime(2026, 6, 8, tzinfo=timezone.utc),
    )
    second = await home_json(
        request=request_b,
        range="all",
        source="sehuatang",
        get_pool=get_pool,
        resp_ok=_resp_ok,
        resp_err=_resp_err,
        now_ts=lambda: 1001.0,
        home_cache=cache,
        home_cache_ttl_s=60.0,
        utc_now=lambda: datetime(2026, 6, 8, tzinfo=timezone.utc),
    )

    assert first["data"]["sections"] == [{"name": "A区", "count": 1}]
    assert second["data"]["sections"] == [{"name": "B区", "count": 1}]
    assert calls == ["A区", "B区"]
