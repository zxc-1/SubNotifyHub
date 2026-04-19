from __future__ import annotations

from typing import Any

import pytest

import services.crawler.usecases as uc_mod
from services.crawler.usecases import CrawlerAdminUsecase
from tests.unit.test_crawler_admin_handlers_pr10 import _make_request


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
