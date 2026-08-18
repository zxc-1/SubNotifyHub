from __future__ import annotations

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


def test_resolve_delivery_target_rejects_unknown_target() -> None:
    from services.crawler.delivery_handlers import _resolve_delivery_target

    errors: list[tuple[str, str]] = []

    def _resp_err(code: str, message: str, **_kwargs: Any) -> dict[str, Any]:
        errors.append((code, message))
        return {"ok": False, "error": {"code": code, "message": message}}

    target, _notify_enabled, _global_notify, early_resp = _resolve_delivery_target(
        body={"provider": "aria2", "save_path": "/downloads"},
        cfg=SimpleNamespace(deliver_115_enabled=True, deliver_cd2_enabled=True),
        resp_err=_resp_err,
    )

    assert target is None
    assert early_resp == {"ok": False, "error": {"code": "INVALID_DELIVERY_TARGET", "message": "unknown_delivery_target"}}
    assert errors == [("INVALID_DELIVERY_TARGET", "unknown_delivery_target")]


def test_resolve_delivery_target_parses_string_false_notify_enabled() -> None:
    from services.crawler.delivery_handlers import _resolve_delivery_target
    from services.crawler.delivery_target import DeliveryTarget

    target, notify_enabled, global_notify, early_resp = _resolve_delivery_target(
        body={"provider": "115", "directory_cid": None, "notify_enabled": "false"},
        cfg=SimpleNamespace(deliver_115_enabled=True, deliver_cd2_enabled=True, deliver_notify_enabled=True),
        resp_err=lambda code, message, **_kwargs: {"ok": False, "error": {"code": code, "message": message}},
    )

    assert early_resp is None
    assert target == DeliveryTarget(provider="115", directory_cid=None, save_path=None)
    assert notify_enabled is False
    assert global_notify is True


def test_resolve_delivery_target_rejects_disabled_provider_without_fallback() -> None:
    from services.crawler.delivery_handlers import _resolve_delivery_target

    target, _notify_enabled, _global_notify, early_resp = _resolve_delivery_target(
        body={"provider": "115"},
        cfg=SimpleNamespace(deliver_115_enabled=False, deliver_cd2_enabled=True, deliver_notify_enabled=True),
        resp_err=lambda code, message, **_kwargs: {"ok": False, "error": {"code": code, "message": message}},
    )

    assert target is None
    assert early_resp == {"ok": False, "error": {"code": "DELIVER_TARGET_DISABLED", "message": "115_disabled"}}


def test_resolve_delivery_target_requires_cd2_path() -> None:
    from services.crawler.delivery_handlers import _resolve_delivery_target

    target, _notify_enabled, _global_notify, early_resp = _resolve_delivery_target(
        body={"provider": "cd2", "save_path": ""},
        cfg=SimpleNamespace(deliver_115_enabled=True, deliver_cd2_enabled=True, deliver_notify_enabled=True),
        resp_err=lambda code, message, **_kwargs: {"ok": False, "error": {"code": code, "message": message}},
    )

    assert target is None
    assert early_resp == {"ok": False, "error": {"code": "SAVE_PATH_REQUIRED", "message": "cd2_save_path_required"}}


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


def test_crawler_frontend_helpers_no_longer_export_dead_source_map_or_sync_error_helpers() -> None:
    """SPA 迁移完成后, 旧 static/admin_crawler/ 已删除。"""
    assert not Path("static/admin_crawler/src/utils/sourceMap.js").exists()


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


def test_delivery_service_no_longer_exposes_retry_side_doors() -> None:
    from services.crawler.delivery_handlers import CrawlerDeliveryService

    assert not hasattr(CrawlerDeliveryService, "retry_task")
    assert not hasattr(CrawlerDeliveryService, "retry_failed")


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
async def test_home_json_delegates_canonical_home_handler_kwargs_only(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.item_handlers as item_handlers

    request = build_crawler_admin_request()
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": "home_json"}}
    seen: dict[str, Any] = {}

    async def _strict_handler(
        *,
        request: Any,
        range: str,
        source: str,
        get_pool: Any,
        resp_ok: Any,
        resp_err: Any,
        now_ts: Any,
        home_cache: dict[str, tuple[float, dict[str, Any]]],
        home_cache_ttl_s: float,
        utc_now: Any,
    ) -> dict[str, Any]:
        seen["request"] = request
        seen["range"] = range
        seen["source"] = source
        seen["get_pool"] = get_pool
        seen["resp_ok"] = resp_ok
        seen["resp_err"] = resp_err
        seen["now_ts"] = now_ts
        seen["home_cache"] = home_cache
        seen["home_cache_ttl_s"] = home_cache_ttl_s
        seen["utc_now"] = utc_now
        return marker

    monkeypatch.setattr(item_handlers, "home_json", _strict_handler)

    resp = await uc.home_json(range="7d", source="sehuatang")

    assert resp is marker
    assert seen["request"] is request
    assert seen["range"] == "7d"
    assert seen["source"] == "sehuatang"
    assert seen["get_pool"] is uc_mod._get_pool
    assert seen["resp_ok"] is uc_mod._resp_ok
    assert seen["resp_err"] is uc_mod._resp_err
    assert callable(seen["now_ts"])
    assert isinstance(seen["home_cache"], dict)
    assert seen["home_cache_ttl_s"] == 60
    assert seen["utc_now"] is uc_mod.utc_now
    assert "context" not in seen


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
