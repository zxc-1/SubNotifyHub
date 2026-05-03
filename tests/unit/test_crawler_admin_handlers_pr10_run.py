from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import services.crawler.usecases as uc_mod
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.usecases import CrawlerAdminUsecase
from tests.unit.test_crawler_admin_handlers_pr10 import _make_request, _patch_public_runtime_boundary


def test_run_handlers_no_longer_keep_raw_kwargs_coercion_shim() -> None:
    source = Path("services/crawler/run_handlers.py").read_text(encoding="utf-8")

    assert "def _coerce_run_service" not in source
    assert "request: Any | None = None" not in source
    assert "get_pool: Any | None = None" not in source
    assert "read_overrides: Any | None = None" not in source
    assert "resp_ok: Any | None = None" not in source
    assert "resp_err: Any | None = None" not in source
    assert "**_unused" not in source
    assert "async def list_runs(" not in source


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs", "legacy_keys"),
    [
        ("run_plan_once", {"plan_id": "plan-1", "request": object(), "resp_err": object()}, ["request", "resp_err"]),
        ("test_115", {"cookie": "cookie-1", "request": object()}, ["request"]),
        ("test_cd2", {"cfg": {"base_url": "https://cd2.example"}, "resp_err": object()}, ["resp_err"]),
    ],
)
async def test_run_handler_wrappers_reject_legacy_raw_kwargs_with_migration_error(
    wrapper_name: str,
    kwargs: dict[str, Any],
    legacy_keys: list[str],
) -> None:
    import services.crawler.run_handlers as run_handlers

    wrapper = getattr(run_handlers, wrapper_name)

    with pytest.raises(TypeError) as exc_info:
        await wrapper(**kwargs)

    message = str(exc_info.value)
    assert f"{wrapper_name}()" in message
    assert "run_service" in message
    assert "CrawlerRunService" in message
    for key in legacy_keys:
        assert key in message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handler_name", "invoke", "expected"),
    [
        ("run_plan_once", lambda uc: uc.run_plan_once(plan_id="plan-1"), {"plan_id": "plan-1"}),
        ("test_115", lambda uc: uc.test_115("cookie-1"), {"cookie": "cookie-1"}),
        ("test_cd2", lambda uc: uc.test_cd2({"base_url": "https://cd2.example"}), {"cfg": {"base_url": "https://cd2.example"}}),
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
    _patch_public_runtime_boundary(
        monkeypatch,
        build_ui_config=lambda: {"planner": {"enabled": True, "cron": "9 10 * * *"}},
    )
    uc = CrawlerAdminUsecase(request)
    marker = {"ok": True, "data": {"delegated": handler_name}}
    seen: dict[str, Any] = {}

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

    strict_handlers = {
        "run_plan_once": _run_plan_once,
        "list_runs": _list_runs,
        "test_115": _test_115,
        "test_cd2": _test_cd2,
    }

    monkeypatch.setattr(run_handlers, handler_name, strict_handlers[handler_name])

    resp = await invoke(uc)

    assert resp is marker
    assert isinstance(seen["run_service"], CrawlerRunService)
    assert seen["run_service"].context.request is request
    assert not hasattr(seen["run_service"], "read_overrides")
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
    ) -> dict[str, Any]:
        seen["request"] = request
        seen["get_pool"] = get_pool
        seen["resp_ok"] = resp_ok
        seen["plan_id"] = plan_id
        seen["limit"] = limit
        seen["offset"] = offset
        return marker

    strict_handlers = {
        "list_runs": _list_runs,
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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs"),
    [
        ("run_plan_once", {"plan_id": "plan-1"}),
        ("test_115", {"cookie": "cookie-1"}),
        ("test_cd2", {"cfg": {"base_url": "https://cd2.example"}}),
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
        async def run_plan_once(self, *, plan_id: str) -> dict[str, Any]:
            seen["call"] = ("run_plan_once", {"plan_id": plan_id})
            return marker

        async def test_115(self, *, cookie: str) -> dict[str, Any]:
            seen["call"] = ("test_115", {"cookie": cookie})
            return marker

        async def test_cd2(self, *, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
            seen["call"] = ("test_cd2", {"cfg": cfg})
            return marker

    wrapper = getattr(run_handlers, wrapper_name)
    resp = await wrapper(run_service=StubRunService(), **kwargs)

    assert resp is marker
    assert seen["call"] == (wrapper_name, kwargs)
