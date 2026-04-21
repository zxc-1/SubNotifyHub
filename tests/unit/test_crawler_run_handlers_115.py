from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.crawler import run_handlers
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.usecases import _resp_err


def _make_request() -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


def _build_run_service(
    *,
    request: Any,
    resp_err: Any = _resp_err,
) -> CrawlerRunService:
    async def _unexpected_get_pool(_request: Any) -> Any:
        raise AssertionError("test_115 不该请求 pool")

    return CrawlerRunService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_unexpected_get_pool,
            resp_ok=lambda data=None, *, meta=None: {"ok": True, "data": data, "meta": meta or {}, "error": None},
            resp_err=resp_err,
        ),
        read_overrides=lambda: {},
    )


def test_resolve_test_115_cookie_prefers_explicit_cookie_over_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUD115_COOKIE", "env-cookie")

    assert run_handlers._resolve_test_115_cookie(" explicit-cookie ") == "explicit-cookie"


def test_resolve_test_115_cookie_uses_env_fallback_when_explicit_cookie_is_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUD115_COOKIE", " env-cookie ")

    assert run_handlers._resolve_test_115_cookie("   ") == "env-cookie"


@pytest.mark.asyncio
async def test_test_115_returns_missing_cookie_when_no_cookie_is_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLOUD115_COOKIE", raising=False)

    resp = await run_handlers.test_115(
        run_service=_build_run_service(request=_make_request(), resp_err=_resp_err),
        cookie="   ",
    )

    assert resp == _resp_err("MISSING_COOKIE", "未配置 115 cookie：请设置环境变量 CLOUD115_COOKIE")


@pytest.mark.asyncio
async def test_test_115_returns_probe_result_with_resolved_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.cloud115.usecases as cloud115_usecases

    request = _make_request()
    seen: dict[str, Any] = {}
    marker = {"ok": True, "data": {"probe": "ok"}}

    class DummyUsecase:
        def __init__(self, current_request: Any) -> None:
            seen["request"] = current_request

        async def test_cookie(self, *, cookie: str) -> dict[str, Any]:
            seen["cookie"] = cookie
            return marker

    monkeypatch.setattr(cloud115_usecases, "Cloud115Usecase", DummyUsecase)
    monkeypatch.setenv("CLOUD115_COOKIE", " env-cookie ")

    resp = await run_handlers.test_115(
        run_service=_build_run_service(request=request, resp_err=_resp_err),
        cookie="   ",
    )

    assert resp is marker
    assert seen == {
        "request": request,
        "cookie": "env-cookie",
    }
