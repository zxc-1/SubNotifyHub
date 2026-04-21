from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import services.crawler.usecases as uc_mod
from services.crawler.usecases import CrawlerAdminUsecase
from tests.helpers.share_resolver_builders import build_crawler_admin_request


def _make_request() -> SimpleNamespace:
    return build_crawler_admin_request()


def _patch_public_runtime_boundary(
    monkeypatch: pytest.MonkeyPatch,
    *,
    read_overrides=lambda: {},
    write_overrides=lambda _data: None,
    deep_merge=lambda base, patch: {**base, **patch},
    build_ui_config=lambda: {},
) -> None:
    monkeypatch.setattr(
        uc_mod,
        "overrides_store",
        lambda: SimpleNamespace(
            read=read_overrides,
            write=write_overrides,
            deep_merge=deep_merge,
            sanitize_ui_config_tree=lambda cfg: cfg,
            default_config_from_env=lambda: {},
            build_ui_config=build_ui_config,
        ),
    )


@pytest.mark.asyncio
async def test_deliver_item_delegates_typed_delivery_service_to_delivery_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.delivery_handlers as delivery_handlers
    from services.crawler.delivery_handlers import CrawlerDeliveryService

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    body = {"deliver_to": "115", "save_path": "/AV/demo"}
    marker = {"ok": True, "data": {"delegated": "deliver_item"}}
    seen: dict[str, Any] = {}

    async def _deliver_item(*, delivery_service: CrawlerDeliveryService, item_id: int | str, body: dict[str, Any]) -> dict[str, Any]:
        seen["delivery_service"] = delivery_service
        seen["item_id"] = item_id
        seen["body"] = body
        return marker

    monkeypatch.setattr(delivery_handlers, "deliver_item", _deliver_item)

    resp = await uc.deliver_item(item_id="101", body=body)

    assert resp is marker
    assert isinstance(seen["delivery_service"], CrawlerDeliveryService)
    assert seen["delivery_service"].context.request is request
    assert "request" not in seen
    assert "get_pool" not in seen
    assert "delivery_tasks_table_exists" not in seen
    assert "parse_item_id" not in seen
    assert seen == {"delivery_service": seen["delivery_service"], "item_id": "101", "body": body}


def test_item_handlers_no_longer_exports_legacy_delivery_retry_side_doors() -> None:
    import services.crawler.item_handlers as item_handlers

    assert not hasattr(item_handlers, "retry_task")
    assert not hasattr(item_handlers, "retry_failed")


def test_item_and_config_handlers_no_longer_keep_dual_service_name_shims() -> None:
    item_source = Path("services/crawler/item_handlers.py").read_text(encoding="utf-8")
    config_source = Path("services/crawler/config_handlers.py").read_text(encoding="utf-8")

    assert "def _resolve_query_service" not in item_source
    assert "service: Any = None" not in item_source
    assert "service: CrawlerConfigService | None = None" not in config_source
    assert "def _resolve_config_service" not in config_source


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler_name", "invoke", "expected"),
    [
        ("retry_task", lambda uc: uc.retry_task("task-1"), {"task_id": "task-1"}),
        ("retry_failed", lambda uc: uc.retry_failed(limit=9), {"limit": 9}),
    ],
)
async def test_delivery_retry_endpoints_delegate_typed_delivery_service_to_delivery_handler(
    monkeypatch: pytest.MonkeyPatch,
    handler_name: str,
    invoke: Any,
    expected: dict[str, Any],
) -> None:
    import services.crawler.delivery_handlers as delivery_handlers
    from services.crawler.delivery_handlers import CrawlerDeliveryService

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": handler_name}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(delivery_handlers, handler_name, _fake_handler)

    resp = await invoke(uc)

    assert resp is marker
    assert isinstance(seen["delivery_service"], CrawlerDeliveryService)
    assert seen["delivery_service"].context.request is request
    assert "request" not in seen
    assert "get_pool" not in seen
    assert "resp_ok" not in seen
    assert "delivery_tasks_table_exists" not in seen
    assert "parse_item_id" not in seen
    assert seen == {"delivery_service": seen["delivery_service"], **expected}


@pytest.mark.parametrize(
    ("factory_name", "factory"),
    [
        ("usecase._delivery_service", lambda uc: uc._delivery_service()),
    ],
)
def test_delivery_service_factories_wire_request_context_and_helpers(
    factory_name: str,
    factory: Any,
) -> None:
    from services.crawler.delivery_handlers import CrawlerDeliveryService

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    delivery_service = factory(uc)

    assert isinstance(delivery_service, CrawlerDeliveryService), factory_name
    assert delivery_service.context.request is request, factory_name
    assert delivery_service.context.get_pool is uc_mod._get_pool, factory_name
    assert delivery_service.context.resp_ok is uc_mod._resp_ok, factory_name
    assert delivery_service.context.resp_err is uc_mod._resp_err, factory_name
    assert delivery_service.parse_item_id("101") == 101, factory_name
    assert delivery_service.delivery_tasks_table_exists.__self__ is uc, factory_name
    assert delivery_service.delivery_tasks_table_exists.__func__ is CrawlerAdminUsecase._delivery_tasks_table_exists, factory_name


@pytest.mark.asyncio
async def test_delivery_service_retry_task_uses_request_pool_store_and_ok_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import crawler.subscriptions.store as subscription_store
    from services.crawler.delivery_handlers import CrawlerDeliveryService
    from services.crawler.handler_context import CrawlerHandlerContext

    request = build_crawler_admin_request()
    pool = object()
    seen: dict[str, Any] = {}

    async def _fake_get_pool(actual_request: Any) -> Any:
        seen["request"] = actual_request
        return pool

    async def _fake_retry_delivery_task(actual_pool: Any, *, task_id: str) -> None:
        seen["pool"] = actual_pool
        seen["task_id"] = task_id

    monkeypatch.setattr(subscription_store, "retry_delivery_task", _fake_retry_delivery_task)

    delivery_service = CrawlerDeliveryService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_fake_get_pool,
            resp_ok=uc_mod._resp_ok,
            resp_err=uc_mod._resp_err,
        ),
        delivery_tasks_table_exists=lambda _pool: True,
        parse_item_id=int,
    )

    resp = await delivery_service.retry_task(task_id="task-1")

    assert seen == {"request": request, "pool": pool, "task_id": "task-1"}
    assert resp == uc_mod._resp_ok()
    assert resp["data"] is None


@pytest.mark.asyncio
async def test_delivery_service_retry_task_translates_store_exception_to_resp_err(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import crawler.subscriptions.store as subscription_store
    from services.crawler.delivery_handlers import CrawlerDeliveryService
    from services.crawler.handler_context import CrawlerHandlerContext

    request = build_crawler_admin_request()
    pool = object()
    seen: dict[str, Any] = {}

    async def _fake_get_pool(actual_request: Any) -> Any:
        seen["request"] = actual_request
        return pool

    async def _boom_retry_delivery_task(actual_pool: Any, *, task_id: str) -> None:
        seen["pool"] = actual_pool
        seen["task_id"] = task_id
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(subscription_store, "retry_delivery_task", _boom_retry_delivery_task)

    delivery_service = CrawlerDeliveryService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_fake_get_pool,
            resp_ok=uc_mod._resp_ok,
            resp_err=uc_mod._resp_err,
        ),
        delivery_tasks_table_exists=lambda _pool: True,
        parse_item_id=int,
    )

    resp = await delivery_service.retry_task(task_id="task-1")

    assert seen == {"request": request, "pool": pool, "task_id": "task-1"}
    assert resp == uc_mod._resp_err(
        "DB_ERROR",
        "retry_delivery_task_failed",
        meta={"hint": "Check DB schema/permissions and ensure crawler.crawler_delivery_tasks exists."},
        details="database is locked",
    )


@pytest.mark.asyncio
async def test_delivery_service_retry_failed_uses_request_pool_store_and_ok_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import crawler.subscriptions.store as subscription_store
    from services.crawler.delivery_handlers import CrawlerDeliveryService
    from services.crawler.handler_context import CrawlerHandlerContext

    request = build_crawler_admin_request()
    pool = object()
    seen: dict[str, Any] = {}

    async def _fake_get_pool(actual_request: Any) -> Any:
        seen["request"] = actual_request
        return pool

    async def _fake_retry_failed_tasks(actual_pool: Any, *, limit: int = 200) -> int:
        seen["pool"] = actual_pool
        seen["limit"] = limit
        return 3

    monkeypatch.setattr(subscription_store, "retry_failed_tasks", _fake_retry_failed_tasks)

    delivery_service = CrawlerDeliveryService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_fake_get_pool,
            resp_ok=uc_mod._resp_ok,
            resp_err=uc_mod._resp_err,
        ),
        delivery_tasks_table_exists=lambda _pool: True,
        parse_item_id=int,
    )

    resp = await delivery_service.retry_failed(limit=9)

    assert seen == {"request": request, "pool": pool, "limit": 9}
    assert resp == uc_mod._resp_ok({"retried": 3})
    assert resp["data"] == {"retried": 3}


@pytest.mark.asyncio
async def test_delivery_service_retry_failed_translates_store_exception_to_resp_err(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import crawler.subscriptions.store as subscription_store
    from crawler.db.sqlite import SQLiteUnavailable
    from services.crawler.delivery_handlers import CrawlerDeliveryService
    from services.crawler.handler_context import CrawlerHandlerContext

    request = build_crawler_admin_request()
    pool = object()
    seen: dict[str, Any] = {}

    async def _fake_get_pool(actual_request: Any) -> Any:
        seen["request"] = actual_request
        return pool

    async def _boom_retry_failed_tasks(actual_pool: Any, *, limit: int = 200) -> int:
        seen["pool"] = actual_pool
        seen["limit"] = limit
        raise SQLiteUnavailable("sqlite unavailable")

    monkeypatch.setattr(subscription_store, "retry_failed_tasks", _boom_retry_failed_tasks)

    delivery_service = CrawlerDeliveryService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_fake_get_pool,
            resp_ok=uc_mod._resp_ok,
            resp_err=uc_mod._resp_err,
        ),
        delivery_tasks_table_exists=lambda _pool: True,
        parse_item_id=int,
    )

    resp = await delivery_service.retry_failed(limit=9)

    assert seen == {"request": request, "pool": pool, "limit": 9}
    assert resp == uc_mod._resp_err(
        "DB_ERROR",
        "retry_failed_tasks_failed",
        meta={"hint": "Check DB schema/permissions and ensure crawler.crawler_delivery_tasks exists."},
        details="sqlite unavailable",
    )


@pytest.mark.asyncio
async def test_delivery_handler_wrapper_delegates_to_matching_service_method() -> None:
    import services.crawler.delivery_handlers as delivery_handlers

    marker = {"ok": True, "data": {"delegated": "deliver_item"}}
    seen: dict[str, Any] = {}

    class StubDeliveryService:
        async def deliver_item(self, *, item_id: int | str, body: dict[str, Any]) -> dict[str, Any]:
            seen["call"] = ("deliver_item", {"item_id": item_id, "body": body})
            return marker

    kwargs = {"item_id": "101", "body": {"deliver_to": "115", "save_path": "/AV/demo"}}
    resp = await delivery_handlers.deliver_item(delivery_service=StubDeliveryService(), **kwargs)

    assert resp is marker
    assert seen["call"] == ("deliver_item", kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs"),
    [
        ("retry_task", {"task_id": "task-1"}),
        ("retry_failed", {"limit": 9}),
    ],
)
async def test_delivery_retry_wrappers_delegate_to_matching_service_method(
    wrapper_name: str,
    kwargs: dict[str, Any],
) -> None:
    import services.crawler.delivery_handlers as delivery_handlers

    marker = {"ok": True, "data": {"delegated": wrapper_name}}
    seen: dict[str, Any] = {}

    class StubDeliveryService:
        async def retry_task(self, *, task_id: str) -> dict[str, Any]:
            seen["call"] = ("retry_task", {"task_id": task_id})
            return marker

        async def retry_failed(self, *, limit: int = 200) -> dict[str, Any]:
            seen["call"] = ("retry_failed", {"limit": limit})
            return marker

    wrapper = getattr(delivery_handlers, wrapper_name)
    resp = await wrapper(delivery_service=StubDeliveryService(), **kwargs)

    assert resp is marker
    assert seen["call"] == (wrapper_name, kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs"),
    [
        ("run_once", {"request": object(), "get_pool": object()}),
        ("run_plan_once", {"plan_id": "plan-1", "request": object(), "get_pool": object()}),
        ("validate_cron", {"expr": "*/5 * * * *", "request": object()}),
        ("test_115", {"cookie": "cookie-live", "request": object()}),
        ("test_cd2", {"cfg": {"mode": "cloudapi"}, "request": object()}),
        ("cleanup", {"days": 7, "request": object()}),
    ],
)
async def test_run_handler_wrappers_reject_legacy_kwargs_with_migration_hint(
    wrapper_name: str,
    kwargs: dict[str, Any],
) -> None:
    import services.crawler.run_handlers as run_handlers

    wrapper = getattr(run_handlers, wrapper_name)

    with pytest.raises(TypeError) as exc_info:
        await wrapper(**kwargs)

    message = str(exc_info.value)
    assert f"{wrapper_name}() 仅接受 run_service" in message
    for key in kwargs:
        if key not in {"plan_id", "expr", "cookie", "cfg", "days"}:
            assert key in message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs"),
    [
        ("run_once", {}),
        ("run_plan_once", {"plan_id": "plan-1"}),
        ("validate_cron", {"expr": "*/5 * * * *"}),
        ("test_115", {"cookie": "cookie-live"}),
        ("test_cd2", {"cfg": {"mode": "cloudapi"}}),
        ("cleanup", {"days": 7}),
    ],
)
async def test_run_handler_wrappers_reject_missing_run_service_with_explicit_hint(
    wrapper_name: str,
    kwargs: dict[str, Any],
) -> None:
    import services.crawler.run_handlers as run_handlers

    wrapper = getattr(run_handlers, wrapper_name)

    with pytest.raises(TypeError) as exc_info:
        await wrapper(**kwargs)

    assert str(exc_info.value) == f"{wrapper_name}() 缺少必需参数 run_service；请先构造 CrawlerRunService 再调用。"


@pytest.mark.asyncio
async def test_meta_delegates_typed_query_service_to_item_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.item_handlers as item_handlers

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "meta"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(item_handlers, "meta", _fake_handler)

    resp = await uc.meta()

    assert resp is marker
    assert hasattr(seen["query_service"], "meta")
    assert hasattr(seen["query_service"], "items")


@pytest.mark.asyncio
async def test_meta_delegates_canonical_query_service_kwargs_only(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.item_handlers as item_handlers

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "meta"}}
    seen: dict[str, Any] = {}

    async def _strict_handler(*, request: Any, query_service: Any) -> dict[str, Any]:
        seen["request"] = request
        seen["query_service"] = query_service
        return marker

    monkeypatch.setattr(item_handlers, "meta", _strict_handler)

    resp = await uc.meta()

    assert resp is marker
    assert seen["request"] is request
    assert hasattr(seen["query_service"], "meta")


@pytest.mark.asyncio
async def test_items_delegates_typed_query_service_to_item_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.item_handlers as item_handlers

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "items"}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(item_handlers, "items", _fake_handler)

    resp = await uc.items(limit=10, offset=3, cursor="next", q="hello", source="sehuatang", section="高清", status="delivered", range="7d", sort="oldest")

    assert resp is marker
    assert seen["limit"] == 10
    assert seen["offset"] == 3
    assert seen["cursor"] == "next"
    assert seen["q"] == "hello"
    assert hasattr(seen["query_service"], "items")
    assert hasattr(seen["query_service"], "item_detail")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler_name", "invoke"),
    [
        ("item_detail", lambda uc: uc.item_detail("101")),
        ("cover", lambda uc: uc.cover("101")),
        ("tasks", lambda uc: uc.tasks(limit=10, offset=2, status="failed", deliver_to="115")),
        ("logs", lambda uc: uc.logs(limit=20)),
    ],
)
async def test_query_endpoints_delegate_typed_query_service_to_item_handler(
    monkeypatch: pytest.MonkeyPatch,
    handler_name: str,
    invoke: Any,
) -> None:
    import services.crawler.item_handlers as item_handlers

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": handler_name}}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(item_handlers, handler_name, _fake_handler)

    resp = await invoke(uc)

    assert resp is marker
    assert hasattr(seen["query_service"], "item_detail")
    assert hasattr(seen["query_service"], "cover")
    assert hasattr(seen["query_service"], "tasks")
    assert hasattr(seen["query_service"], "logs")


@pytest.mark.asyncio
async def test_config_update_delegates_to_config_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.config_handlers as config_handlers

    request = build_crawler_admin_request()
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
    assert hasattr(seen["config_service"], "config_get")
    assert hasattr(seen["config_service"], "config_update")
    assert "read_overrides" not in seen
    assert "write_overrides" not in seen
    assert "deep_merge" not in seen
    assert "sanitize_ui_config_tree" not in seen


@pytest.mark.asyncio
async def test_config_update_delegates_canonical_config_service_kwargs_only(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.config_handlers as config_handlers

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    patch = {"browser": {"type": "firefox"}}
    marker = {"ok": True, "data": {"delegated": "config_update"}}
    seen: dict[str, Any] = {}

    async def _strict_handler(*, patch: dict[str, Any], config_service: Any) -> dict[str, Any]:
        seen["patch"] = patch
        seen["config_service"] = config_service
        return marker

    monkeypatch.setattr(config_handlers, "config_update", _strict_handler)

    resp = await uc.config_update(patch)

    assert resp is marker
    assert seen["patch"] == patch
    assert hasattr(seen["config_service"], "config_get")
