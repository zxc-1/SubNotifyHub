"""「补抓」接口如实返回结果：成功带范围与新建 / 失败 / 跳过数，失败按原因返回 4xx / 5xx。

douban_hotlist/backfill_flow.run_backfill_next_page 会返回 {ok:False, reason} 或带汇总的 {ok:True, ...}；
之前 usecase 把结果丢掉、一律回 {ok:true}，页面上订阅不存在 / 全局关了建订阅 / 抓取失败也提示「补抓已触发」。
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

import douban_hotlist.backfill as hotlist_backfill
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.hotlist.usecases import HotlistUsecase


def _fake_backfill(result: dict[str, Any]):
    calls: list[dict[str, Any]] = []

    async def _run(*, chat_id: int, list_key: str, explicit_start: int | None = None) -> dict[str, Any]:
        calls.append({"chat_id": chat_id, "list_key": list_key})
        return dict(result)

    return _run, calls


@pytest.mark.asyncio
async def test_backfill_next_returns_page_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    run, calls = _fake_backfill(
        {
            "ok": True,
            "list_key": "movie_weekly_best",
            "list_title": "一周口碑电影榜",
            "start": 20,
            "page_size": 20,
            "fetched": 20,
            "candidates": 18,
            "attempted": 5,
            "created_ok": 3,
            "created_fail": 2,
            "skipped": 13,
            "next_cursor": 40,
        }
    )
    monkeypatch.setattr(hotlist_backfill, "backfill_next_page", run)

    result = await HotlistUsecase().backfill_next(chat_id=42, list_key="movie_weekly_best")

    assert calls == [{"chat_id": 42, "list_key": "movie_weekly_best"}]
    assert "ok" not in result
    assert result["start"] == 20
    assert result["fetched"] == 20
    assert (result["created_ok"], result["created_fail"], result["skipped"]) == (3, 2, 13)
    assert result["next_cursor"] == 40


@pytest.mark.asyncio
async def test_backfill_next_reports_empty_page(monkeypatch: pytest.MonkeyPatch) -> None:
    run, _calls = _fake_backfill({"ok": True, "empty": True, "start": 240, "count": 0})
    monkeypatch.setattr(hotlist_backfill, "backfill_next_page", run)

    result = await HotlistUsecase().backfill_next(chat_id=42, list_key="movie_top250")

    assert result == {"empty": True, "start": 240, "count": 0}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reason", "status_code", "hint"),
    [
        ("SUB_NOT_FOUND", 404, "订阅不存在"),
        ("AUTO_CREATE_GLOBAL_OFF", 409, "HOTLIST_AUTO_CREATE_SUBS"),
        ("FETCH_FAILED", 502, "抓取榜单失败"),
        ("SOMETHING_NEW", 500, "SOMETHING_NEW"),
    ],
)
async def test_backfill_next_maps_failure_reason_to_http_error(monkeypatch: pytest.MonkeyPatch, reason: str, status_code: int, hint: str) -> None:
    run, _calls = _fake_backfill({"ok": False, "reason": reason})
    monkeypatch.setattr(hotlist_backfill, "backfill_next_page", run)

    with pytest.raises(HTTPException) as exc:
        await HotlistUsecase().backfill_next(chat_id=42, list_key="movie_weekly_best")

    assert exc.value.status_code == status_code
    assert hint in str(exc.value.detail)


@pytest.mark.asyncio
async def test_backfill_next_wraps_unexpected_error_as_500(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(**_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("db locked")

    monkeypatch.setattr(hotlist_backfill, "backfill_next_page", _boom)

    with pytest.raises(HTTPException) as exc:
        await HotlistUsecase().backfill_next(chat_id=42, list_key="movie_weekly_best")

    assert exc.value.status_code == 500


def test_backfill_next_route_returns_summary_and_error_envelopes(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    results = iter(
        [
            {"ok": True, "start": 0, "page_size": 20, "fetched": 20, "created_ok": 1, "created_fail": 0, "skipped": 19, "next_cursor": 20},
            {"ok": False, "reason": "AUTO_CREATE_GLOBAL_OFF"},
        ]
    )

    async def _run(**_kwargs: Any) -> dict[str, Any]:
        return next(results)

    monkeypatch.setattr(hotlist_backfill, "backfill_next_page", _run)

    with TestClient(app, raise_server_exceptions=False) as client:
        ok = client.post("/admin/api/hotlist/backfill-next", json={"chat_id": 42, "list_key": "movie_weekly_best"})
        off = client.post("/admin/api/hotlist/backfill-next", json={"chat_id": 42, "list_key": "movie_weekly_best"})

    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["created_ok"] == 1
    assert data["next_cursor"] == 20

    assert off.status_code == 409, off.text
    body = off.json()
    assert body["success"] is False
    assert "HOTLIST_AUTO_CREATE_SUBS" in body["error"]["message"]
