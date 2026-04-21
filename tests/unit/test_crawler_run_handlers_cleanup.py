from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.crawler import run_handlers
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.usecases import _resp_ok

DELETE_OLD_ARTICLES_SQL = "DELETE FROM public.article WHERE create_time < datetime('now', '-' || $1 || ' days')"


class FakePool:
    def __init__(self, *, execute_outcomes: list[BaseException | None] | None = None) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._execute_outcomes = list(execute_outcomes or [])

    async def execute(self, query: str, *args: Any) -> None:
        self.calls.append((query, args))
        outcome = self._execute_outcomes[len(self.calls) - 1] if len(self.calls) <= len(self._execute_outcomes) else None
        if outcome is not None:
            raise outcome


def _make_request() -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


def _build_run_service(
    *,
    request: Any,
    get_pool: Any,
    resp_ok: Any = _resp_ok,
) -> CrawlerRunService:
    return CrawlerRunService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=get_pool,
            resp_ok=resp_ok,
            resp_err=lambda code, message="", *, meta=None, details=None: {
                "ok": False,
                "data": None,
                "meta": meta or {},
                "error": {"code": code, "message": message or code, "details": details},
            },
        ),
        read_overrides=lambda: {},
    )


@pytest.mark.asyncio
async def test_cleanup_happy_path_calls_get_pool_and_keeps_delete_then_probe_order() -> None:
    request = _make_request()
    pool = FakePool()
    seen: dict[str, Any] = {}

    async def _fake_get_pool(req: Any) -> FakePool:
        seen["request"] = req
        return pool

    resp = await run_handlers.cleanup(
        run_service=_build_run_service(request=request, get_pool=_fake_get_pool, resp_ok=_resp_ok),
        days=7,
    )

    assert resp == _resp_ok()
    assert seen["request"] is request
    assert pool.calls == [
        (DELETE_OLD_ARTICLES_SQL, (7,)),
        ("SELECT 1", ()),
    ]


@pytest.mark.asyncio
async def test_cleanup_calls_io_helpers_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _make_request()
    pool = FakePool()
    seen: list[tuple[str, Any]] = []

    async def _fake_get_pool(req: Any) -> FakePool:
        seen.append(("get_pool", req))
        return pool

    async def _fake_delete_old_articles(*, pool: Any, days: int) -> None:
        seen.append(("delete", pool, days))

    async def _fake_probe_pool(*, pool: Any) -> None:
        seen.append(("probe", pool))

    monkeypatch.setattr(run_handlers, "_delete_old_articles", _fake_delete_old_articles, raising=False)
    monkeypatch.setattr(run_handlers, "_probe_pool", _fake_probe_pool, raising=False)

    resp = await run_handlers.cleanup(
        run_service=_build_run_service(request=request, get_pool=_fake_get_pool, resp_ok=_resp_ok),
        days=11,
    )

    assert resp == _resp_ok()
    assert seen == [
        ("get_pool", request),
        ("delete", pool, 11),
        ("probe", pool),
    ]


@pytest.mark.asyncio
async def test_cleanup_delete_failure_is_suppressed_and_probe_still_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _make_request()
    pool = FakePool(execute_outcomes=[RuntimeError("delete boom"), None])
    suppressed: list[tuple[str, str]] = []

    async def _fake_get_pool(_req: Any) -> FakePool:
        return pool

    def _fake_suppress(*, site: str, exc: BaseException | None = None, logger: Any | None = None, fallback: Any = None) -> Any:
        suppressed.append((site, type(exc).__name__ if exc is not None else ""))
        return fallback

    monkeypatch.setattr(run_handlers, "suppress", _fake_suppress)

    resp = await run_handlers.cleanup(
        run_service=_build_run_service(request=request, get_pool=_fake_get_pool, resp_ok=_resp_ok),
        days=30,
    )

    assert resp == _resp_ok()
    assert pool.calls == [
        (DELETE_OLD_ARTICLES_SQL, (30,)),
        ("SELECT 1", ()),
    ]
    assert suppressed == [("services/crawler/usecases:cleanup:delete_articles", "RuntimeError")]


@pytest.mark.asyncio
async def test_cleanup_probe_failure_is_suppressed_but_overall_still_success(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _make_request()
    pool = FakePool(execute_outcomes=[None, RuntimeError("probe boom")])
    suppressed: list[tuple[str, str]] = []

    async def _fake_get_pool(_req: Any) -> FakePool:
        return pool

    def _fake_suppress(*, site: str, exc: BaseException | None = None, logger: Any | None = None, fallback: Any = None) -> Any:
        suppressed.append((site, type(exc).__name__ if exc is not None else ""))
        return fallback

    monkeypatch.setattr(run_handlers, "suppress", _fake_suppress)

    resp = await run_handlers.cleanup(
        run_service=_build_run_service(request=request, get_pool=_fake_get_pool, resp_ok=_resp_ok),
        days=3,
    )

    assert resp == _resp_ok()
    assert pool.calls == [
        (DELETE_OLD_ARTICLES_SQL, (3,)),
        ("SELECT 1", ()),
    ]
    assert suppressed == [("services/crawler/usecases:cleanup:pool_probe", "RuntimeError")]


@pytest.mark.asyncio
async def test_cleanup_propagates_get_pool_failure_without_suppress(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _make_request()
    suppressed: list[tuple[str, str]] = []

    async def _fake_get_pool(_req: Any) -> Any:
        raise RuntimeError("pool boom")

    def _fake_suppress(*, site: str, exc: BaseException | None = None, logger: Any | None = None, fallback: Any = None) -> Any:
        suppressed.append((site, type(exc).__name__ if exc is not None else ""))
        return fallback

    monkeypatch.setattr(run_handlers, "suppress", _fake_suppress)

    with pytest.raises(RuntimeError, match="pool boom"):
        await run_handlers.cleanup(
            run_service=_build_run_service(request=request, get_pool=_fake_get_pool, resp_ok=_resp_ok),
            days=5,
        )

    assert suppressed == []
