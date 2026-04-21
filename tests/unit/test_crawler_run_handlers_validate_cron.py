from __future__ import annotations

from typing import Any

import pytest

from services.crawler import run_handlers
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.usecases import _resp_err, _resp_ok


def _build_run_service(
    *,
    resp_ok: Any = _resp_ok,
    resp_err: Any = _resp_err,
) -> CrawlerRunService:
    async def _unexpected_get_pool(_request: Any) -> Any:
        raise AssertionError("validate_cron 不该请求 pool")

    return CrawlerRunService(
        context=CrawlerHandlerContext(
            request=None,
            get_pool=_unexpected_get_pool,
            resp_ok=resp_ok,
            resp_err=resp_err,
        ),
        read_overrides=lambda: {},
    )


@pytest.mark.asyncio
async def test_validate_cron_returns_next_runs_when_preview_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: None)
    monkeypatch.setattr(
        run_handlers,
        "_preview_next_runs",
        lambda expr, *, count=5, now_fn=None: ["2026-04-05T03:00:00", "2026-04-06T03:00:00"],
    )

    resp = await run_handlers.validate_cron(
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        expr="0 3 * * *",
    )

    assert resp == _resp_ok({"next_runs": ["2026-04-05T03:00:00", "2026-04-06T03:00:00"]})


@pytest.mark.asyncio
async def test_validate_cron_returns_invalid_cron_error_when_expr_check_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: "bad cron")
    monkeypatch.setattr(
        run_handlers,
        "_preview_next_runs",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("非法表达式时不该继续预览")),
    )

    resp = await run_handlers.validate_cron(
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        expr="bad",
    )

    assert resp == _resp_err("INVALID_CRON", "bad cron")


@pytest.mark.asyncio
async def test_validate_cron_propagates_unexpected_preview_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: None)

    def _boom(expr: str, *, count: int = 5, now_fn=None) -> list[str]:
        raise RuntimeError("unexpected preview failure")

    monkeypatch.setattr(run_handlers, "_preview_next_runs", _boom)

    with pytest.raises(RuntimeError, match="unexpected preview failure"):
        await run_handlers.validate_cron(
            run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
            expr="*/5 * * * *",
        )


@pytest.mark.asyncio
async def test_validate_cron_returns_empty_next_runs_when_preview_value_error_is_degraded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(run_handlers, "_validate_cron_expr_message", lambda expr: None)

    def _value_error(expr: str, *, count: int = 5, now_fn=None) -> list[str]:
        raise ValueError("preview parse failed")

    monkeypatch.setattr(run_handlers, "_preview_next_runs", _value_error)

    resp = await run_handlers.validate_cron(
        run_service=_build_run_service(resp_ok=_resp_ok, resp_err=_resp_err),
        expr="*/5 * * * *",
    )

    assert resp == _resp_ok({"next_runs": []})
