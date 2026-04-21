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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("wrapper_name", "kwargs", "legacy_keys"),
    [
        ("run_once", {"request": object(), "resp_ok": object()}, ["request", "resp_ok"]),
        ("run_plan_once", {"plan_id": "plan-1", "request": object(), "resp_err": object()}, ["request", "resp_err"]),
        ("validate_cron", {"expr": "*/5 * * * *", "resp_ok": object()}, ["resp_ok"]),
        ("test_115", {"cookie": "cookie-1", "request": object()}, ["request"]),
        ("test_cd2", {"cfg": {"base_url": "https://cd2.example"}, "resp_err": object()}, ["resp_err"]),
        ("cleanup", {"days": 7, "get_pool": object(), "resp_ok": object()}, ["get_pool", "resp_ok"]),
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
