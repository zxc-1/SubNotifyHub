from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.crawler import usecases as crawler_usecases
from services.crawler.config_service import CrawlerConfigService
from services.crawler.handler_context import CrawlerConfigHandlerContext
from services.crawler.usecases import CrawlerAdminUsecase


def _make_request() -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


@pytest.mark.asyncio
async def test_list_plans_delegates_to_plan_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.plan_handlers as plan_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "list_plans"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(plan_handlers, "list_plans", _fake_handler)

    resp = await uc.list_plans()

    assert resp is marker
    assert seen["request"] is request
    assert callable(seen["get_pool"])
    assert callable(seen["read_overrides"])


@pytest.mark.asyncio
async def test_create_plan_delegates_to_plan_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.plan_handlers as plan_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    body = {"name": "计划 A", "sources": ["sehuatang"]}
    marker = {"ok": True, "data": {"delegated": "create_plan"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(plan_handlers, "create_plan", _fake_handler)

    resp = await uc.create_plan(body)

    assert resp is marker
    assert seen["request"] is request
    assert seen["body"] == body
    assert callable(seen["get_pool"])
    assert callable(seen["resp_ok"])


@pytest.mark.asyncio
async def test_apply_plan_delegates_to_plan_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.plan_handlers as plan_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "apply_plan"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(plan_handlers, "apply_plan", _fake_handler)

    resp = await uc.apply_plan("plan-1")

    assert resp is marker
    assert seen["request"] is request
    assert seen["plan_id"] == "plan-1"
    assert callable(seen["read_overrides"])
    assert callable(seen["write_overrides"])
    assert callable(seen["deep_merge"])


@pytest.mark.asyncio
async def test_subscribe_delegates_to_subscription_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.subscription_handlers as subscription_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    body = {"name": "订阅 A", "save_path": "/AV/A"}
    marker = {"ok": True, "data": {"delegated": "subscribe"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(subscription_handlers, "subscribe", _fake_handler)

    resp = await uc.subscribe(user="dala", body=body)

    assert resp is marker
    assert seen["request"] is request
    assert seen["user"] == "dala"
    assert seen["body"] == body
    assert callable(seen["get_pool"])


@pytest.mark.asyncio
async def test_deliver_item_delegates_to_delivery_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.delivery_handlers as delivery_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    body = {"deliver_to": "115", "save_path": "/AV/demo"}
    marker = {"ok": True, "data": {"delegated": "deliver_item"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(delivery_handlers, "deliver_item", _fake_handler)

    resp = await uc.deliver_item(item_id="101", body=body)

    assert resp is marker
    assert seen["request"] is request
    assert seen["item_id"] == "101"
    assert seen["body"] == body
    assert callable(seen["get_pool"])
    assert callable(seen["delivery_tasks_table_exists"])
    assert callable(seen["parse_item_id"])


@pytest.mark.asyncio
async def test_run_once_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "run_once"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_handlers, "run_once", _fake_handler)

    resp = await uc.run_once()

    assert resp is marker
    assert seen["request"] is request
    assert callable(seen["get_pool"])
    assert callable(seen["read_overrides"])


@pytest.mark.asyncio
async def test_run_plan_once_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "run_plan_once"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_handlers, "run_plan_once", _fake_handler)

    resp = await uc.run_plan_once(plan_id="plan-404")

    assert resp is marker
    assert seen["request"] is request
    assert seen["plan_id"] == "plan-404"
    assert callable(seen["resp_ok"])


@pytest.mark.asyncio
async def test_test_115_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "test_115"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_handlers, "test_115", _fake_handler)

    resp = await uc.test_115("cookie-1")

    assert resp is marker
    assert seen["request"] is request
    assert seen["cookie"] == "cookie-1"
    assert callable(seen["resp_err"])


@pytest.mark.asyncio
async def test_test_cd2_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    cfg = {"base_url": "https://cd2.example", "token": "token-1"}
    marker = {"ok": True, "data": {"delegated": "test_cd2"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_handlers, "test_cd2", _fake_handler)

    resp = await uc.test_cd2(cfg=cfg)

    assert resp is marker
    assert seen["request"] is request
    assert seen["cfg"] is cfg
    assert callable(seen["get_pool"])
    assert callable(seen["read_overrides"])
    assert callable(seen["resp_ok"])
    assert callable(seen["resp_err"])


@pytest.mark.asyncio
async def test_validate_cron_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "validate_cron"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_handlers, "validate_cron", _fake_handler)

    resp = await uc.validate_cron(expr="*/10 * * * *")

    assert resp is marker
    assert seen["request"] is request
    assert seen["expr"] == "*/10 * * * *"
    assert callable(seen["resp_ok"])
    assert callable(seen["resp_err"])


@pytest.mark.asyncio
async def test_cleanup_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "cleanup"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_handlers, "cleanup", _fake_handler)

    resp = await uc.cleanup(days=17)

    assert resp is marker
    assert seen["request"] is request
    assert seen["days"] == 17
    assert seen["get_pool"] is crawler_usecases._get_pool
    assert seen["resp_ok"] is crawler_usecases._resp_ok
    assert "read_overrides" not in seen


@pytest.mark.asyncio
async def test_list_runs_delegates_to_run_query_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_query_handlers as run_query_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "list_runs"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(run_query_handlers, "list_runs", _fake_handler)

    resp = await uc.list_runs(plan_id="plan-1", limit=20, offset=5)

    assert resp is marker
    assert seen["request"] is request
    assert seen["plan_id"] == "plan-1"
    assert seen["limit"] == 20
    assert seen["offset"] == 5


@pytest.mark.asyncio
async def test_meta_delegates_to_item_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.item_handlers as item_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "meta"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(item_handlers, "meta", _fake_handler)

    resp = await uc.meta()

    assert resp is marker
    assert seen["request"] is request


@pytest.mark.asyncio
async def test_items_delegates_to_typed_query_service(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "items"}}
    seen: dict[str, Any] = {}

    class FakeQueryService:
        async def items(self, *, request, limit, offset, cursor, q, source, section, status, range, sort) -> dict[str, Any]:
            seen.update(
                {
                    "request": request,
                    "limit": limit,
                    "offset": offset,
                    "cursor": cursor,
                    "q": q,
                    "source": source,
                    "section": section,
                    "status": status,
                    "range": range,
                    "sort": sort,
                }
            )
            return marker

    monkeypatch.setattr(CrawlerAdminUsecase, "_query_service", lambda self: FakeQueryService(), raising=False)

    resp = await uc.items(limit=10, offset=3, cursor="next", q="hello", source="sehuatang", section="高清", status="delivered", range="7d", sort="oldest")

    assert resp is marker
    assert seen["request"] is request
    assert seen["limit"] == 10
    assert seen["offset"] == 3
    assert seen["cursor"] == "next"
    assert seen["q"] == "hello"
    assert seen["source"] == "sehuatang"
    assert seen["section"] == "高清"
    assert seen["status"] == "delivered"
    assert seen["range"] == "7d"
    assert seen["sort"] == "oldest"


@pytest.mark.asyncio
async def test_item_handler_items_wraps_passed_service() -> None:
    import services.crawler.item_handlers as item_handlers

    marker = {"ok": True, "data": {"delegated": "wrapper"}}
    seen: dict[str, Any] = {}

    class FakeQueryService:
        async def items(self, **kwargs: Any) -> dict[str, Any]:
            seen["items_kwargs"] = kwargs
            return marker

    resp = await item_handlers.items(
        request=_make_request(),
        service=FakeQueryService(),
        limit=10,
        offset=2,
        cursor="next",
        q="hello",
        source="sehuatang",
        section="高清",
        status="delivered",
        range="7d",
        sort="oldest",
    )

    assert resp is marker
    assert seen["items_kwargs"]["request"].app.state is not None
    assert seen["items_kwargs"]["limit"] == 10
    assert seen["items_kwargs"]["offset"] == 2
    assert seen["items_kwargs"]["cursor"] == "next"
    assert seen["items_kwargs"]["range"] == "7d"


@pytest.mark.asyncio
async def test_config_update_delegates_to_config_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.config_handlers as config_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    patch = {"browser": {"type": "firefox"}}
    marker = {"ok": True, "data": {"delegated": "config_update"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(config_handlers, "config_update", _fake_handler)

    resp = await uc.config_update(patch)

    assert resp is marker
    assert seen["patch"] == patch
    assert isinstance(seen["context"], CrawlerConfigHandlerContext)
    assert isinstance(seen["service"], CrawlerConfigService)
    assert "read_overrides" not in seen
    assert "write_overrides" not in seen
    assert "deep_merge" not in seen
    assert "sanitize_ui_config_tree" not in seen
