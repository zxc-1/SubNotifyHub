from __future__ import annotations

import builtins
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from services.crawler import run_handlers
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.usecases import _resp_ok


def _make_request() -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


def _build_run_service(
    *,
    request: Any,
    resp_ok: Any = _resp_ok,
) -> CrawlerRunService:
    async def _unexpected_get_pool(_request: Any) -> Any:
        raise AssertionError("run_plan_once 不该直接请求 pool")

    return CrawlerRunService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_unexpected_get_pool,
            resp_ok=resp_ok,
            resp_err=lambda code, message="", *, meta=None, details=None: {
                "ok": False,
                "data": None,
                "meta": meta or {},
                "error": {"code": code, "message": message or code, "details": details},
            },
        ),
    )


@pytest.mark.asyncio
async def test_run_plan_once_returns_resp_ok_when_runtime_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.runtime as crawler_runtime

    payload = {"run_id": "run-1", "plan_id": "plan-1"}
    seen: dict[str, Any] = {}

    async def _fake_run_plan_once(app_state: Any, *, plan_id: str) -> dict[str, Any]:
        seen["app_state"] = app_state
        seen["plan_id"] = plan_id
        return payload

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _fake_run_plan_once)

    request = _make_request()
    resp = await run_handlers.run_plan_once(
        run_service=_build_run_service(request=request, resp_ok=_resp_ok),
        plan_id="plan-1",
    )

    assert resp == _resp_ok(payload)
    assert seen == {
        "app_state": request.app.state,
        "plan_id": "plan-1",
    }


@pytest.mark.asyncio
async def test_run_plan_once_propagates_http_exception_without_wrapping(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.runtime as crawler_runtime

    detail = {"error": "upstream_http", "message": "plan rejected"}

    async def _fake_run_plan_once(_app_state: Any, *, plan_id: str) -> dict[str, Any]:
        raise HTTPException(status_code=409, detail=detail)

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _fake_run_plan_once)

    with pytest.raises(HTTPException) as exc_info:
        await run_handlers.run_plan_once(
            run_service=_build_run_service(request=_make_request(), resp_ok=_resp_ok),
            plan_id="plan-409",
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == detail


@pytest.mark.asyncio
async def test_run_plan_once_maps_plan_not_found_to_404(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.runtime as crawler_runtime

    request = _make_request()
    pool = object()
    seen: dict[str, Any] = {}

    async def _fake_ensure_pool(app_state: Any) -> Any:
        seen["app_state"] = app_state
        return pool

    async def _fake_get_plan(current_pool: Any, *, plan_id: str) -> Any:
        seen["pool"] = current_pool
        seen["plan_id"] = plan_id
        return None

    monkeypatch.setattr(crawler_runtime, "load_crawler_config", lambda: SimpleNamespace())
    monkeypatch.setattr(crawler_runtime, "ensure_pool", _fake_ensure_pool)
    monkeypatch.setattr(crawler_runtime, "get_plan", _fake_get_plan)

    with pytest.raises(HTTPException) as exc_info:
        await run_handlers.run_plan_once(
            run_service=_build_run_service(request=request, resp_ok=_resp_ok),
            plan_id="missing-plan",
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["error"] == "plan_not_found"
    assert "missing-plan" in str(exc_info.value.detail.get("message") or "")
    assert seen == {
        "app_state": request.app.state,
        "pool": pool,
        "plan_id": "missing-plan",
    }


@pytest.mark.asyncio
async def test_run_plan_once_reports_busy_scheduled_run_without_error_or_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    # 定时 run 还在抓时「立即运行」没有启动：是正常结果（不是 500），也不发「采集完成」通知
    import crawler.notify as crawler_notify
    import crawler.runtime as crawler_runtime

    sent: list[str] = []

    async def _busy(_app_state: Any, *, plan_id: str) -> dict[str, Any]:
        raise crawler_runtime.PlanRunBusyError(plan_id=plan_id, run_id="run-cron-1", trigger="cron")

    async def _fake_send_tg(text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _busy)
    monkeypatch.setattr(crawler_notify, "send_tg", _fake_send_tg)

    resp = await run_handlers.run_plan_once(
        run_service=_build_run_service(request=_make_request(), resp_ok=_resp_ok),
        plan_id="plan-busy",
    )

    assert resp["ok"] is False
    assert resp["error"]["code"] == "PLAN_RUN_BUSY"
    assert "定时抓取还在进行" in resp["error"]["message"]
    assert resp["error"]["details"] == {"run_id": "run-cron-1", "trigger": "cron"}
    assert sent == []


@pytest.mark.asyncio
async def test_run_plan_once_reports_scheduled_retries_pulled_forward(monkeypatch: pytest.MonkeyPatch) -> None:
    # 定时 run 只在等重试：没有另起一轮，但重试已提前；提示要说清几个页面、多久后重试，前端据此提示
    import crawler.runtime as crawler_runtime

    async def _busy(_app_state: Any, *, plan_id: str) -> dict[str, Any]:
        raise crawler_runtime.PlanRunBusyError(plan_id=plan_id, run_id="run-cron-1", trigger="cron", retry_jobs=3, expedited_jobs=3, retry_in_s=0)

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _busy)

    resp = await run_handlers.run_plan_once(
        run_service=_build_run_service(request=_make_request(), resp_ok=_resp_ok),
        plan_id="plan-busy",
    )

    assert resp["error"]["code"] == "PLAN_RUN_BUSY"
    assert resp["error"]["details"] == {"run_id": "run-cron-1", "trigger": "cron", "retry_jobs": 3, "expedited_jobs": 3, "retry_in_s": 0}
    assert "3 个页面" in resp["error"]["message"] and "马上重试" in resp["error"]["message"]


@pytest.mark.asyncio
async def test_run_plan_once_maps_runtime_import_failure_to_500(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import = builtins.__import__

    def _broken_import(name: str, globals=None, locals=None, fromlist=(), level: int = 0):
        if name == "crawler" and tuple(fromlist or ()) == ("runtime",):
            raise ImportError("runtime import boom")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _broken_import)

    with pytest.raises(HTTPException) as exc_info:
        await run_handlers.run_plan_once(
            run_service=_build_run_service(request=_make_request(), resp_ok=_resp_ok),
            plan_id="plan-import",
        )

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail["error"] == "plan_run_once_failed"
    assert "runtime import boom" in exc_info.value.detail["message"]


@pytest.mark.asyncio
async def test_run_plan_once_maps_unexpected_errors_to_500(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.runtime as crawler_runtime

    async def _fake_run_plan_once(_app_state: Any, *, plan_id: str) -> dict[str, Any]:
        raise RuntimeError("unexpected boom")

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _fake_run_plan_once)

    with pytest.raises(HTTPException) as exc_info:
        await run_handlers.run_plan_once(
            run_service=_build_run_service(request=_make_request(), resp_ok=_resp_ok),
            plan_id="plan-500",
        )

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail["error"] == "plan_run_once_failed"
    assert exc_info.value.detail["message"] == "unexpected boom"


@pytest.mark.asyncio
async def test_run_plan_once_sends_formatted_crawl_notification_after_success(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.notify as crawler_notify
    import crawler.runtime as crawler_runtime

    payload = {
        "run_id": "run-notify-1",
        "plan_id": "plan-notify-1",
        "planned": 3,
        "processed": 2,
        "failed": 1,
        "duration_s": 1.25,
        "stop_reason": "queue_empty",
    }
    formatted_inputs: list[dict[str, Any]] = []
    sent: list[str] = []

    async def _fake_run_plan_once(app_state: Any, *, plan_id: str) -> dict[str, Any]:
        return payload

    async def _fake_plan_for_notification(app_state: Any, plan_id: str) -> dict[str, Any]:
        assert plan_id == "plan-notify-1"
        return {
            "id": plan_id,
            "name": "通知计划",
            "sources": ["sehuatang", "t66y"],
            "sections": {"sehuatang": ["亚洲无码"], "t66y": []},
        }

    def _fake_format(summary: dict[str, Any]) -> str:
        formatted_inputs.append(summary)
        return f"formatted:{summary['tail_hint']}"

    async def _fake_send_tg(text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _fake_run_plan_once)
    monkeypatch.setattr(run_handlers, "_get_plan_for_run_notification", _fake_plan_for_notification, raising=False)
    monkeypatch.setattr(crawler_notify, "format_crawl_message", _fake_format)
    monkeypatch.setattr(crawler_notify, "send_tg", _fake_send_tg)

    request = _make_request()
    resp = await run_handlers.run_plan_once(
        run_service=_build_run_service(request=request, resp_ok=_resp_ok),
        plan_id="plan-notify-1",
    )

    assert resp == _resp_ok(payload)
    assert formatted_inputs == [
        {
            "sources": "sehuatang, t66y",
            "duration": 1.25,
            "new": 2,
            "updated": 0,
            "skipped": 0,
            "failed": 1,
            "section_rows": "- sehuatang：亚洲无码\n- t66y：默认",
            "tail_hint": "plan=通知计划 / run_id=run-notify-1 / stop=queue_empty",
        }
    ]
    assert sent == ["formatted:plan=通知计划 / run_id=run-notify-1 / stop=queue_empty"]


@pytest.mark.asyncio
async def test_run_plan_once_notification_failure_is_best_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.notify as crawler_notify
    import crawler.runtime as crawler_runtime

    payload = {"run_id": "run-notify-fail", "plan_id": "plan-1", "planned": 1, "processed": 1, "failed": 0, "duration_s": 0.1}

    async def _fake_run_plan_once(app_state: Any, *, plan_id: str) -> dict[str, Any]:
        return payload

    async def _fake_plan_for_notification(app_state: Any, plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "通知失败计划", "sources": ["sehuatang"], "sections": {}}

    def _fake_format(summary: dict[str, Any]) -> str:
        return "formatted"

    async def _fake_send_tg(text: str) -> None:
        raise RuntimeError("telegram down")

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _fake_run_plan_once)
    monkeypatch.setattr(run_handlers, "_get_plan_for_run_notification", _fake_plan_for_notification, raising=False)
    monkeypatch.setattr(crawler_notify, "format_crawl_message", _fake_format)
    monkeypatch.setattr(crawler_notify, "send_tg", _fake_send_tg)

    resp = await run_handlers.run_plan_once(
        run_service=_build_run_service(request=_make_request(), resp_ok=_resp_ok),
        plan_id="plan-1",
    )

    assert resp == _resp_ok(payload)
