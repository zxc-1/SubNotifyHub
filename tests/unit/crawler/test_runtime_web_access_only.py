from __future__ import annotations

from types import SimpleNamespace

import pytest

from crawler import runtime as crawler_runtime


@pytest.mark.asyncio
async def test_run_once_stays_on_web_access_only_path(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_ensure_pool(app_state=None):  # type: ignore[no-untyped-def]
        del app_state
        return object()

    async def fake_planner_tick(pool, cfg):  # type: ignore[no-untyped-def]
        del pool, cfg
        return 0

    async def fake_pick_one_job(pool, queue, worker_id):  # type: ignore[no-untyped-def]
        del pool, queue, worker_id
        return None

    def fail_build_stealth_backend(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("HTTP-only runtime path must not build a stealth backend")

    async def fail_stealth_run(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("HTTP-only runtime path must not execute a stealth backend")

    monkeypatch.setattr(crawler_runtime, "ensure_pool", fake_ensure_pool)
    monkeypatch.setattr(crawler_runtime, "planner_tick", fake_planner_tick)
    monkeypatch.setattr(crawler_runtime, "pick_one_job", fake_pick_one_job)
    monkeypatch.setattr("web_access.executors.manager.build_stealth_backend", fail_build_stealth_backend)
    monkeypatch.setattr("web_access.executors.stealth_executor.StealthExecutor.run", fail_stealth_run)
    monkeypatch.setattr(
        crawler_runtime,
        "load_crawler_config",
        lambda: SimpleNamespace(
            sources=["x1080x"],
            planner_enabled=True,
            db_path="ignored.sqlite3",
            http_concurrency=1,
            t66y_sections=(),
            x1080x_sections=("中文字幕",),
            x1080x_base_url="https://agaghhh.cc",
            x1080x_fid=244,
            x1080x_page_limit=9,
            web_access_enabled=True,
            web_access_timeout_s=25.0,
            web_access_max_attempts=2,
            web_access_session_ttl_s=3600.0,
            web_access_preheat_enabled=True,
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
        ),
    )

    result = await crawler_runtime.run_once()

    assert result["ok"] is True
    assert result["stop_reason"] == "queue_empty"
    assert not any(name.startswith("ensure_browser_fetcher") for name in vars(crawler_runtime))
