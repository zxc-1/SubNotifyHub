from __future__ import annotations

from typing import Any

import pytest

from services.crawler.usecases import CrawlerAdminUsecase
from tests.unit.test_crawler_admin_handlers_pr10 import _make_request, _patch_public_runtime_boundary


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
