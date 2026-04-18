from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import services.crawler.usecases as uc_mod
from services.crawler.query_service import CrawlerQueryService
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.status_service import CrawlerStatusService
from services.crawler.usecases import CrawlerAdminUsecase


def _make_request() -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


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


def test_crawler_usecases_delegates_service_builders_to_factory() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _status_service(" not in source
    assert "def _query_service(" not in source
    assert "def _run_service(" not in source


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler_name", "invoke", "expected"),
    [
        ("list_plans", lambda uc: uc.list_plans(), {}),
        ("create_plan", lambda uc: uc.create_plan({"name": "计划 A", "sources": ["sehuatang"]}), {"body": {"name": "计划 A", "sources": ["sehuatang"]}}),
        ("update_plan", lambda uc: uc.update_plan("plan-1", {"name": "计划 B"}), {"plan_id": "plan-1", "patch": {"name": "计划 B"}}),
        ("delete_plan", lambda uc: uc.delete_plan("plan-1"), {"plan_id": "plan-1"}),
        ("apply_plan", lambda uc: uc.apply_plan("plan-1"), {"plan_id": "plan-1"}),
    ],
)
async def test_plan_endpoints_delegate_typed_plan_service_to_plan_handler(
    monkeypatch: pytest.MonkeyPatch,
    handler_name: str,
    invoke: Any,
    expected: dict[str, Any],
) -> None:
    import services.crawler.plan_handlers as plan_handlers
    from services.crawler.plan_service import CrawlerPlanService

    request = _make_request()
    expected_overrides = {"ui": {"active_plan_id": "plan-active"}}
    seen: dict[str, Any] = {}

    def read_overrides_stub() -> dict[str, Any]:
        return expected_overrides

    def write_overrides_stub(_data: dict[str, Any]) -> None:
        return None

    def deep_merge_stub(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        return {**base, **patch}

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=read_overrides_stub,
        write_overrides=write_overrides_stub,
        deep_merge=deep_merge_stub,
    )

    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": handler_name}}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(plan_handlers, handler_name, _fake_handler)

    resp = await invoke(uc)

    assert resp is marker
    assert isinstance(seen["plan_service"], CrawlerPlanService)
    assert seen["plan_service"].context.request is request
    assert seen["plan_service"].read_overrides is read_overrides_stub
    assert seen["plan_service"].write_overrides is write_overrides_stub
    assert seen["plan_service"].deep_merge is deep_merge_stub
    assert "request" not in seen
    assert "get_pool" not in seen
    assert "read_overrides" not in seen
    assert "write_overrides" not in seen
    assert "deep_merge" not in seen
    assert "resp_ok" not in seen
    assert "resp_err" not in seen
    assert seen == {"plan_service": seen["plan_service"], **expected}


@pytest.mark.parametrize(
    ("factory_name", "factory"),
    [
        ("usecase._plan_service", lambda uc: uc._plan_service()),
    ],
)
def test_plan_service_factories_wire_request_and_override_helpers(
    monkeypatch: pytest.MonkeyPatch,
    factory_name: str,
    factory: Any,
) -> None:
    from services.crawler.plan_service import CrawlerPlanService

    request = _make_request()
    expected_overrides = {"ui": {"active_plan_id": "plan-2"}}

    def read_overrides_stub() -> dict[str, Any]:
        return expected_overrides

    def write_overrides_stub(_data: dict[str, Any]) -> None:
        return None

    def deep_merge_stub(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        return {**base, **patch}

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=read_overrides_stub,
        write_overrides=write_overrides_stub,
        deep_merge=deep_merge_stub,
    )

    uc = CrawlerAdminUsecase(request)
    plan_service = factory(uc)

    assert isinstance(plan_service, CrawlerPlanService), factory_name
    assert plan_service.context.request is request, factory_name
    assert plan_service.read_overrides is read_overrides_stub, factory_name
    assert plan_service.write_overrides is write_overrides_stub, factory_name
    assert plan_service.deep_merge is deep_merge_stub, factory_name


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler_name", "invoke", "expected"),
    [
        (
            "subscribe",
            lambda uc: uc.subscribe(user="dala", body={"name": "订阅 A", "save_path": "/AV/A"}),
            {"user": "dala", "body": {"name": "订阅 A", "save_path": "/AV/A"}},
        ),
        ("list_subscriptions", lambda uc: uc.list_subscriptions(), {}),
        ("delete_subscription", lambda uc: uc.delete_subscription("sub-1"), {"sub_id": "sub-1"}),
        (
            "update_subscription",
            lambda uc: uc.update_subscription(
                "sub-1",
                name="订阅 B",
                deliver_to="115",
                save_path="/AV/B",
                deliver_targets=["115"],
                save_paths={"115": "/AV/B"},
                notify_enabled=True,
                rule={"keyword": "abc"},
                enabled=False,
            ),
            {
                "sub_id": "sub-1",
                "name": "订阅 B",
                "deliver_to": "115",
                "save_path": "/AV/B",
                "deliver_targets": ["115"],
                "save_paths": {"115": "/AV/B"},
                "notify_enabled": True,
                "rule": {"keyword": "abc"},
                "enabled": False,
            },
        ),
        ("subscription_scan_status", lambda uc: uc.subscription_scan_status(), {}),
        ("subscription_scan_now", lambda uc: uc.subscription_scan_now(), {}),
        ("subscription_run_now", lambda uc: uc.subscription_run_now(sub_id="sub-2"), {"sub_id": "sub-2"}),
        (
            "list_subscription_scans",
            lambda uc: uc.list_subscription_scans(subscription_id="sub-3", limit=10, offset=4),
            {"subscription_id": "sub-3", "limit": 10, "offset": 4},
        ),
        ("get_subscription_scan", lambda uc: uc.get_subscription_scan(scan_id="scan-1"), {"scan_id": "scan-1"}),
        (
            "list_subscription_scan_tasks",
            lambda uc: uc.list_subscription_scan_tasks(scan_id="scan-2", limit=9, offset=1),
            {"scan_id": "scan-2", "limit": 9, "offset": 1},
        ),
    ],
)
async def test_subscription_endpoints_delegate_typed_subscription_service_to_subscription_handler(
    monkeypatch: pytest.MonkeyPatch,
    handler_name: str,
    invoke: Any,
    expected: dict[str, Any],
) -> None:
    import services.crawler.subscription_handlers as subscription_handlers
    from services.crawler.subscription_handlers import CrawlerSubscriptionService

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": handler_name}}
    seen: dict[str, Any] = {}

    async def _subscribe(*, subscription_service: CrawlerSubscriptionService, user: str, body: dict[str, Any]) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        seen["user"] = user
        seen["body"] = body
        return marker

    async def _list_subscriptions(*, subscription_service: CrawlerSubscriptionService) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        return marker

    async def _delete_subscription(*, subscription_service: CrawlerSubscriptionService, sub_id: str) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        seen["sub_id"] = sub_id
        return marker

    async def _update_subscription(
        *,
        subscription_service: CrawlerSubscriptionService,
        sub_id: str,
        name: str | None = None,
        deliver_to: str | None = None,
        save_path: str | None = None,
        deliver_targets: list[str] | None = None,
        save_paths: dict[str, str] | None = None,
        notify_enabled: bool | None = None,
        rule: dict[str, Any] | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        seen["sub_id"] = sub_id
        seen["name"] = name
        seen["deliver_to"] = deliver_to
        seen["save_path"] = save_path
        seen["deliver_targets"] = deliver_targets
        seen["save_paths"] = save_paths
        seen["notify_enabled"] = notify_enabled
        seen["rule"] = rule
        seen["enabled"] = enabled
        return marker

    async def _subscription_scan_status(*, subscription_service: CrawlerSubscriptionService) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        return marker

    async def _subscription_scan_now(*, subscription_service: CrawlerSubscriptionService) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        return marker

    async def _subscription_run_now(*, subscription_service: CrawlerSubscriptionService, sub_id: str) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        seen["sub_id"] = sub_id
        return marker

    async def _list_subscription_scans(
        *,
        subscription_service: CrawlerSubscriptionService,
        subscription_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        seen["subscription_id"] = subscription_id
        seen["limit"] = limit
        seen["offset"] = offset
        return marker

    async def _get_subscription_scan(*, subscription_service: CrawlerSubscriptionService, scan_id: str) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        seen["scan_id"] = scan_id
        return marker

    async def _list_subscription_scan_tasks(
        *,
        subscription_service: CrawlerSubscriptionService,
        scan_id: str,
        limit: int = 200,
        offset: int = 0,
    ) -> dict[str, Any]:
        seen["subscription_service"] = subscription_service
        seen["scan_id"] = scan_id
        seen["limit"] = limit
        seen["offset"] = offset
        return marker

    strict_handlers = {
        "subscribe": _subscribe,
        "list_subscriptions": _list_subscriptions,
        "delete_subscription": _delete_subscription,
        "update_subscription": _update_subscription,
        "subscription_scan_status": _subscription_scan_status,
        "subscription_scan_now": _subscription_scan_now,
        "subscription_run_now": _subscription_run_now,
        "list_subscription_scans": _list_subscription_scans,
        "get_subscription_scan": _get_subscription_scan,
        "list_subscription_scan_tasks": _list_subscription_scan_tasks,
    }

    monkeypatch.setattr(subscription_handlers, handler_name, strict_handlers[handler_name])

    resp = await invoke(uc)

    assert resp is marker
    assert isinstance(seen["subscription_service"], CrawlerSubscriptionService)
    assert seen["subscription_service"].context.request is request
    assert "request" not in seen
    assert "get_pool" not in seen
    assert "resp_ok" not in seen
    assert "resp_err" not in seen
    assert seen == {"subscription_service": seen["subscription_service"], **expected}


@pytest.mark.parametrize(
    ("factory_name", "factory"),
    [
        ("usecase._subscription_service", lambda uc: uc._subscription_service()),
    ],
)
def test_subscription_service_factories_wire_request_context(
    factory_name: str,
    factory: Any,
) -> None:
    from services.crawler.subscription_handlers import CrawlerSubscriptionService

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    subscription_service = factory(uc)

    assert isinstance(subscription_service, CrawlerSubscriptionService), factory_name
    assert subscription_service.context.request is request, factory_name
    assert subscription_service.context.get_pool is uc_mod._get_pool, factory_name
    assert subscription_service.context.resp_ok is uc_mod._resp_ok, factory_name
    assert subscription_service.context.resp_err is uc_mod._resp_err, factory_name


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs"),
    [
        ("subscribe", {"user": "dala", "body": {"name": "订阅 A", "save_path": "/AV/A"}}),
        ("list_subscriptions", {}),
        ("delete_subscription", {"sub_id": "sub-1"}),
        (
            "update_subscription",
            {
                "sub_id": "sub-1",
                "name": "订阅 B",
                "deliver_to": "115",
                "save_path": "/AV/B",
                "deliver_targets": ["115"],
                "save_paths": {"115": "/AV/B"},
                "notify_enabled": True,
                "rule": {"keyword": "abc"},
                "enabled": False,
            },
        ),
        ("subscription_scan_status", {}),
        ("subscription_scan_now", {}),
        ("subscription_run_now", {"sub_id": "sub-2"}),
        ("list_subscription_scans", {"subscription_id": "sub-3", "limit": 10, "offset": 4}),
        ("get_subscription_scan", {"scan_id": "scan-1"}),
        ("list_subscription_scan_tasks", {"scan_id": "scan-2", "limit": 9, "offset": 1}),
    ],
)
async def test_subscription_handler_wrappers_delegate_to_matching_service_method(
    wrapper_name: str,
    kwargs: dict[str, Any],
) -> None:
    import services.crawler.subscription_handlers as subscription_handlers

    marker = {"ok": True, "data": {"delegated": wrapper_name}}
    seen: dict[str, Any] = {}

    class StubSubscriptionService:
        async def subscribe(self, *, user: str, body: dict[str, Any]) -> dict[str, Any]:
            seen["call"] = ("subscribe", {"user": user, "body": body})
            return marker

        async def list_subscriptions(self) -> dict[str, Any]:
            seen["call"] = ("list_subscriptions", {})
            return marker

        async def delete_subscription(self, *, sub_id: str) -> dict[str, Any]:
            seen["call"] = ("delete_subscription", {"sub_id": sub_id})
            return marker

        async def update_subscription(
            self,
            *,
            sub_id: str,
            name: str | None = None,
            deliver_to: str | None = None,
            save_path: str | None = None,
            deliver_targets: list[str] | None = None,
            save_paths: dict[str, str] | None = None,
            notify_enabled: bool | None = None,
            rule: dict[str, Any] | None = None,
            enabled: bool | None = None,
        ) -> dict[str, Any]:
            seen["call"] = (
                "update_subscription",
                {
                    "sub_id": sub_id,
                    "name": name,
                    "deliver_to": deliver_to,
                    "save_path": save_path,
                    "deliver_targets": deliver_targets,
                    "save_paths": save_paths,
                    "notify_enabled": notify_enabled,
                    "rule": rule,
                    "enabled": enabled,
                },
            )
            return marker

        async def subscription_scan_status(self) -> dict[str, Any]:
            seen["call"] = ("subscription_scan_status", {})
            return marker

        async def subscription_scan_now(self) -> dict[str, Any]:
            seen["call"] = ("subscription_scan_now", {})
            return marker

        async def subscription_run_now(self, *, sub_id: str) -> dict[str, Any]:
            seen["call"] = ("subscription_run_now", {"sub_id": sub_id})
            return marker

        async def list_subscription_scans(
            self,
            *,
            subscription_id: str | None = None,
            limit: int = 50,
            offset: int = 0,
        ) -> dict[str, Any]:
            seen["call"] = ("list_subscription_scans", {"subscription_id": subscription_id, "limit": limit, "offset": offset})
            return marker

        async def get_subscription_scan(self, *, scan_id: str) -> dict[str, Any]:
            seen["call"] = ("get_subscription_scan", {"scan_id": scan_id})
            return marker

        async def list_subscription_scan_tasks(
            self,
            *,
            scan_id: str,
            limit: int = 200,
            offset: int = 0,
        ) -> dict[str, Any]:
            seen["call"] = ("list_subscription_scan_tasks", {"scan_id": scan_id, "limit": limit, "offset": offset})
            return marker

    wrapper = getattr(subscription_handlers, wrapper_name)
    resp = await wrapper(subscription_service=StubSubscriptionService(), **kwargs)

    assert resp is marker
    assert seen["call"] == (wrapper_name, kwargs)


@pytest.mark.asyncio
async def test_deliver_item_delegates_typed_delivery_service_to_delivery_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.delivery_handlers as delivery_handlers
    from services.crawler.delivery_handlers import CrawlerDeliveryService

    request = _make_request()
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

    request = _make_request()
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

    request = _make_request()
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

    request = _make_request()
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

    request = _make_request()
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

    request = _make_request()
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

    request = _make_request()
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
    ("handler_name", "invoke", "expected"),
    [
        ("run_once", lambda uc: uc.run_once(), {}),
        ("run_plan_once", lambda uc: uc.run_plan_once(plan_id="plan-1"), {"plan_id": "plan-1"}),
        ("validate_cron", lambda uc: uc.validate_cron("*/5 * * * *"), {"expr": "*/5 * * * *"}),
        ("test_115", lambda uc: uc.test_115("cookie-1"), {"cookie": "cookie-1"}),
        ("test_cd2", lambda uc: uc.test_cd2({"base_url": "https://cd2.example"}), {"cfg": {"base_url": "https://cd2.example"}}),
        ("cleanup", lambda uc: uc.cleanup(days=7), {"days": 7}),
    ],
)
async def test_run_endpoints_delegate_typed_run_service_to_run_handler(
    monkeypatch: pytest.MonkeyPatch,
    handler_name: str,
    invoke: Any,
    expected: dict[str, Any],
) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    expected_overrides = {"ui": {"active_plan_id": "plan-active"}}

    def read_overrides_stub() -> dict[str, Any]:
        return expected_overrides

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=read_overrides_stub,
        build_ui_config=lambda: {"planner": {"enabled": True, "cron": "9 10 * * *"}},
    )
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": handler_name}}
    seen: dict[str, Any] = {}

    async def _run_once(*, run_service: CrawlerRunService) -> dict[str, Any]:
        seen["run_service"] = run_service
        return marker

    async def _run_plan_once(*, run_service: CrawlerRunService, plan_id: str) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["plan_id"] = plan_id
        return marker

    async def _list_runs(
        *,
        run_service: CrawlerRunService,
        plan_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["plan_id"] = plan_id
        seen["limit"] = limit
        seen["offset"] = offset
        return marker

    async def _get_run(*, run_service: CrawlerRunService, run_id: str) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["run_id"] = run_id
        return marker

    async def _list_run_jobs(
        *,
        run_service: CrawlerRunService,
        run_id: str,
        limit: int = 200,
        offset: int = 0,
    ) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["run_id"] = run_id
        seen["limit"] = limit
        seen["offset"] = offset
        return marker

    async def _validate_cron(*, run_service: CrawlerRunService, expr: str) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["expr"] = expr
        return marker

    async def _test_115(*, run_service: CrawlerRunService, cookie: str) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["cookie"] = cookie
        return marker

    async def _test_cd2(
        *,
        run_service: CrawlerRunService,
        cfg: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["cfg"] = cfg
        return marker

    async def _cleanup(*, run_service: CrawlerRunService, days: int = 30) -> dict[str, Any]:
        seen["run_service"] = run_service
        seen["days"] = days
        return marker

    strict_handlers = {
        "run_once": _run_once,
        "run_plan_once": _run_plan_once,
        "list_runs": _list_runs,
        "get_run": _get_run,
        "list_run_jobs": _list_run_jobs,
        "validate_cron": _validate_cron,
        "test_115": _test_115,
        "test_cd2": _test_cd2,
        "cleanup": _cleanup,
    }

    monkeypatch.setattr(run_handlers, handler_name, strict_handlers[handler_name])

    resp = await invoke(uc)

    assert resp is marker
    assert isinstance(seen["run_service"], CrawlerRunService)
    assert seen["run_service"].context.request is request
    assert seen["run_service"].read_overrides is read_overrides_stub
    assert "request" not in seen
    assert "get_pool" not in seen
    assert "read_overrides" not in seen
    assert "resp_ok" not in seen
    assert "resp_err" not in seen
    assert seen == {"run_service": seen["run_service"], **expected}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler_name", "invoke", "expected"),
    [
        ("list_runs", lambda uc: uc.list_runs(plan_id="plan-1", limit=20, offset=5), {"plan_id": "plan-1", "limit": 20, "offset": 5}),
        ("get_run", lambda uc: uc.get_run(run_id="run-1"), {"run_id": "run-1"}),
        ("list_run_jobs", lambda uc: uc.list_run_jobs(run_id="run-1", limit=30, offset=2), {"run_id": "run-1", "limit": 30, "offset": 2}),
    ],
)
async def test_run_query_endpoints_delegate_to_run_query_handlers(
    monkeypatch: pytest.MonkeyPatch,
    handler_name: str,
    invoke: Any,
    expected: dict[str, Any],
) -> None:
    import services.crawler.run_query_handlers as run_query_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": handler_name}}
    seen: dict[str, Any] = {}

    async def _list_runs(
        *,
        request: Any,
        get_pool: Any,
        resp_ok: Any,
        plan_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
        **_unused: Any,
    ) -> dict[str, Any]:
        seen["request"] = request
        seen["get_pool"] = get_pool
        seen["resp_ok"] = resp_ok
        seen["plan_id"] = plan_id
        seen["limit"] = limit
        seen["offset"] = offset
        return marker

    async def _get_run(
        *,
        request: Any,
        get_pool: Any,
        resp_ok: Any,
        run_id: str,
        **_unused: Any,
    ) -> dict[str, Any]:
        seen["request"] = request
        seen["get_pool"] = get_pool
        seen["resp_ok"] = resp_ok
        seen["run_id"] = run_id
        return marker

    async def _list_run_jobs(
        *,
        request: Any,
        get_pool: Any,
        resp_ok: Any,
        run_id: str,
        limit: int = 200,
        offset: int = 0,
        **_unused: Any,
    ) -> dict[str, Any]:
        seen["request"] = request
        seen["get_pool"] = get_pool
        seen["resp_ok"] = resp_ok
        seen["run_id"] = run_id
        seen["limit"] = limit
        seen["offset"] = offset
        return marker

    strict_handlers = {
        "list_runs": _list_runs,
        "get_run": _get_run,
        "list_run_jobs": _list_run_jobs,
    }

    monkeypatch.setattr(run_query_handlers, handler_name, strict_handlers[handler_name])

    resp = await invoke(uc)

    assert resp is marker
    assert seen["request"] is request
    assert seen["get_pool"] is uc_mod._get_pool
    assert seen["resp_ok"] is uc_mod._resp_ok
    assert seen == {
        "request": request,
        "get_pool": uc_mod._get_pool,
        "resp_ok": uc_mod._resp_ok,
        **expected,
    }


@pytest.mark.parametrize(
    ("factory_name", "factory", "expected_type"),
    [
        ("usecase._service_factory().status_service", lambda uc: uc._service_factory().status_service(), CrawlerStatusService),
        ("usecase._service_factory().query_service", lambda uc: uc._service_factory().query_service(), CrawlerQueryService),
        ("usecase._service_factory().run_service", lambda uc: uc._service_factory().run_service(), CrawlerRunService),
    ],
)
def test_admin_service_factory_wires_core_services(
    monkeypatch: pytest.MonkeyPatch,
    factory_name: str,
    factory: Any,
    expected_type: type[Any],
) -> None:
    request = _make_request()
    expected_overrides = {"ui": {"active_plan_id": "plan-2"}}

    def read_overrides_stub() -> dict[str, Any]:
        return expected_overrides

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=read_overrides_stub,
        build_ui_config=lambda: {"planner": {"enabled": True, "cron": "9 10 * * *"}},
    )

    uc = CrawlerAdminUsecase(request)
    service = factory(uc)

    assert isinstance(service, expected_type), factory_name
    assert service.context.request is request, factory_name

    if expected_type is CrawlerStatusService:
        assert service.load_crawler_config_snapshot()["cron_expr"] == "9 10 * * *", factory_name
        assert service.query_db_health is uc_mod.query_db_health, factory_name
        return

    if expected_type is CrawlerQueryService:
        assert service.items_query_error_cls is uc_mod.ItemsQueryError, factory_name
        assert service.build_items_response is uc_mod.build_items_response, factory_name
        return

    assert service.read_overrides is read_overrides_stub, factory_name


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs"),
    [
        ("run_once", {}),
        ("run_plan_once", {"plan_id": "plan-1"}),
        ("list_runs", {"plan_id": "plan-1", "limit": 20, "offset": 5}),
        ("get_run", {"run_id": "run-1"}),
        ("list_run_jobs", {"run_id": "run-1", "limit": 30, "offset": 2}),
        ("validate_cron", {"expr": "*/5 * * * *"}),
        ("test_115", {"cookie": "cookie-1"}),
        ("test_cd2", {"cfg": {"base_url": "https://cd2.example"}}),
        ("cleanup", {"days": 7}),
    ],
)
async def test_run_handler_wrappers_delegate_to_matching_service_method(
    wrapper_name: str,
    kwargs: dict[str, Any],
) -> None:
    import services.crawler.run_handlers as run_handlers

    marker = {"ok": True, "data": {"delegated": wrapper_name}}
    seen: dict[str, Any] = {}

    class StubRunService:
        async def run_once(self) -> dict[str, Any]:
            seen["call"] = ("run_once", {})
            return marker

        async def run_plan_once(self, *, plan_id: str) -> dict[str, Any]:
            seen["call"] = ("run_plan_once", {"plan_id": plan_id})
            return marker

        async def list_runs(self, *, plan_id: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
            seen["call"] = ("list_runs", {"plan_id": plan_id, "limit": limit, "offset": offset})
            return marker

        async def get_run(self, *, run_id: str) -> dict[str, Any]:
            seen["call"] = ("get_run", {"run_id": run_id})
            return marker

        async def list_run_jobs(self, *, run_id: str, limit: int = 200, offset: int = 0) -> dict[str, Any]:
            seen["call"] = ("list_run_jobs", {"run_id": run_id, "limit": limit, "offset": offset})
            return marker

        async def validate_cron(self, *, expr: str) -> dict[str, Any]:
            seen["call"] = ("validate_cron", {"expr": expr})
            return marker

        async def test_115(self, *, cookie: str) -> dict[str, Any]:
            seen["call"] = ("test_115", {"cookie": cookie})
            return marker

        async def test_cd2(self, *, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
            seen["call"] = ("test_cd2", {"cfg": cfg})
            return marker

        async def cleanup(self, *, days: int = 30) -> dict[str, Any]:
            seen["call"] = ("cleanup", {"days": days})
            return marker

    wrapper = getattr(run_handlers, wrapper_name)
    resp = await wrapper(run_service=StubRunService(), **kwargs)

    assert resp is marker
    assert seen["call"] == (wrapper_name, kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs"),
    [
        ("list_plans", {}),
        ("create_plan", {"body": {"name": "计划 A", "sources": ["sehuatang"]}}),
        ("update_plan", {"plan_id": "plan-1", "patch": {"name": "计划 B"}}),
        ("delete_plan", {"plan_id": "plan-1"}),
        ("apply_plan", {"plan_id": "plan-1"}),
    ],
)
async def test_plan_handler_wrappers_delegate_to_matching_service_method(
    wrapper_name: str,
    kwargs: dict[str, Any],
) -> None:
    import services.crawler.plan_handlers as plan_handlers

    marker = {"ok": True, "data": {"delegated": wrapper_name}}
    seen: dict[str, Any] = {}

    class StubPlanService:
        async def list_plans(self) -> dict[str, Any]:
            seen["call"] = ("list_plans", {})
            return marker

        async def create_plan(self, *, body: dict[str, Any]) -> dict[str, Any]:
            seen["call"] = ("create_plan", {"body": body})
            return marker

        async def update_plan(self, *, plan_id: str, patch: dict[str, Any]) -> dict[str, Any]:
            seen["call"] = ("update_plan", {"plan_id": plan_id, "patch": patch})
            return marker

        async def delete_plan(self, *, plan_id: str) -> dict[str, Any]:
            seen["call"] = ("delete_plan", {"plan_id": plan_id})
            return marker

        async def apply_plan(self, *, plan_id: str) -> dict[str, Any]:
            seen["call"] = ("apply_plan", {"plan_id": plan_id})
            return marker

    wrapper = getattr(plan_handlers, wrapper_name)
    resp = await wrapper(plan_service=StubPlanService(), **kwargs)

    assert resp is marker
    assert seen["call"] == (wrapper_name, kwargs)


@pytest.mark.asyncio
async def test_meta_delegates_typed_query_service_to_item_handler(monkeypatch: pytest.MonkeyPatch) -> None:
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
    assert hasattr(seen["query_service"], "meta")
    assert hasattr(seen["query_service"], "items")


@pytest.mark.asyncio
async def test_items_delegates_typed_query_service_to_item_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.item_handlers as item_handlers

    request = _make_request()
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

    request = _make_request()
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
    assert hasattr(seen["config_service"], "config_get")
    assert hasattr(seen["config_service"], "config_update")
    assert "read_overrides" not in seen
    assert "write_overrides" not in seen
    assert "deep_merge" not in seen
    assert "sanitize_ui_config_tree" not in seen
