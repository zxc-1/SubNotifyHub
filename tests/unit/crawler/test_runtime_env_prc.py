from __future__ import annotations

from types import SimpleNamespace

import pytest

from crawler import runtime as crawler_runtime


def _cfg() -> SimpleNamespace:
    return SimpleNamespace(
        sources=["x1080x"],
        planner_enabled=True,
        db_path="ignored.sqlite3",
        http_concurrency=1,
        t66y_sections=(),
        x1080x_sections=("中文字幕",),
        x1080x_base_url="https://example.test",
        x1080x_fid=244,
        x1080x_page_limit=9,
        web_access_enabled=False,
        web_access_timeout_s=25.0,
        web_access_max_attempts=2,
        web_access_session_ttl_s=3600.0,
        web_access_preheat_enabled=False,
        web_access_preheat_interval_s=900.0,
        circuit_fail_threshold=3,
        circuit_cool_down_s=120.0,
        circuit_cool_down_jitter_s=0.0,
        network_user_agent="UA/1.0",
        network_proxy_url="",
        network_timeout_s=20,
        network_locale="zh-CN",
        network_timezone_id="Asia/Shanghai",
        browser_type="chromium",
        heartbeat_interval_s=20,
        job_stale_timeout_s=120,
        delivery_stale_timeout_s=120,
        reaper_interval_s=60,
        sehuatang_page_limit=9,
        sehuatang_discover_mode="stop_tid",
        poll_interval_ms=100,
    )


@pytest.mark.asyncio
async def test_run_once_defaults_corrupt_budget_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_JOBS", "oops")
    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_SECONDS", "bad")
    monkeypatch.setattr(crawler_runtime, "load_crawler_config", _cfg)
    monkeypatch.setattr(crawler_runtime, "ensure_pool", lambda app_state=None: _async_value(object()))

    async def _pick_one_job(pool, queue, worker_id):  # noqa: ANN001
        return None

    result = await crawler_runtime.run_once(runtime_dependencies={"pick_one_job": _pick_one_job})

    assert result["ok"] is True
    assert result["max_jobs"] == 60
    assert result["max_seconds"] == 120.0
    assert result["stop_reason"] == "queue_empty"


@pytest.mark.asyncio
async def test_run_plan_once_defaults_corrupt_budget_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_JOBS", "oops")
    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_SECONDS", "bad")
    monkeypatch.setattr(crawler_runtime, "load_crawler_config", _cfg)
    monkeypatch.setattr(crawler_runtime, "ensure_pool", lambda app_state=None: _async_value(object()))
    monkeypatch.setattr(crawler_runtime, "get_plan", lambda pool, *, plan_id: _async_value({"id": plan_id, "name": "P", "sources": ["x1080x"]}))
    monkeypatch.setattr(crawler_runtime, "find_live_scheduled_run", lambda pool, *, plan_id, workers_active, stale_after_s: _async_value(None))
    monkeypatch.setattr(crawler_runtime, "create_run", lambda pool, *, plan, trigger, scheduled_for, trace_id: _async_value("run-1"))
    monkeypatch.setattr(crawler_runtime, "plan_tick", lambda pool, *, plan, run_id: _async_value(0))
    monkeypatch.setattr(crawler_runtime, "pick_one_job_for_run", lambda pool, *, queue, worker_id, run_id: _async_value(None))
    monkeypatch.setattr(crawler_runtime, "_wait_for_delayed_run_job", lambda pool, *, run_id, queue, start_ts, max_seconds: _async_value("queue_empty"))
    monkeypatch.setattr(crawler_runtime, "_try_finalize_run_snapshot", lambda pool, *, run_id, final=False: _async_value(None))

    result = await crawler_runtime.run_plan_once(plan_id="plan-1")

    assert result["ok"] is True
    assert result["max_jobs"] == 60
    assert result["max_seconds"] == 120.0
    assert result["stop_reason"] == "queue_empty"


@pytest.mark.asyncio
async def test_wait_for_delayed_job_defaults_corrupt_retry_poll_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRAWLER_RUN_ONCE_RETRY_POLL_MAX_SECONDS", "oops")
    sleeps: list[float] = []

    async def _snapshot(pool, *, run_id: str, queue: str):  # noqa: ANN001
        return {"pending_count": 1, "ready_count": 0, "next_run_after": None}

    async def _sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(crawler_runtime, "_run_pending_job_snapshot", _snapshot)
    monkeypatch.setattr(crawler_runtime.asyncio, "sleep", _sleep)

    result = await crawler_runtime._wait_for_delayed_run_job(
        object(),
        run_id="run-1",
        queue="http",
        start_ts=crawler_runtime.asyncio.get_event_loop().time(),
        max_seconds=120.0,
    )

    assert result is None
    assert sleeps == [0.1]


async def _async_value(value):  # noqa: ANN001
    return value


def test_build_ctx_respects_cover_download_env_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRAWLER_COVER_DOWNLOAD", "false")
    monkeypatch.setattr(crawler_runtime, "get_or_create_page_service", lambda ctx: object())
    monkeypatch.setattr(crawler_runtime, "get_or_create_asset_service", lambda ctx: object())

    ctx = crawler_runtime._build_ctx(_cfg())

    assert ctx["cover_download_enabled"] is False
