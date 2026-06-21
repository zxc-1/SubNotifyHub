from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

import crawler.scheduler.planner as planner


@pytest.mark.asyncio
async def test_plan_tick_injects_keywords_into_discover_params(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def _insert_job_for_run(_pool: Any, **kwargs: Any) -> None:
        seen.append(kwargs)

    monkeypatch.setattr(planner, "_insert_job_for_run", _insert_job_for_run)

    attempted = await planner.plan_tick(
        object(),
        plan={
            "id": "plan-1",
            "name": "计划 A",
            "sources": ["sehuatang"],
            "sections": {"sehuatang": ["高清中文字幕"]},
            "keywords": ["中字", "无码"],
            "discover_mode": "stop_tid",
            "page_limit": 9,
        },
        run_id="run-1",
    )

    assert attempted == 1
    assert seen[0]["params"]["keywords"] == ["中字", "无码"]


@pytest.mark.asyncio
async def test_plan_tick_injects_t66y_section_into_discover_params(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def _insert_job_for_run(_pool: Any, **kwargs: Any) -> None:
        seen.append(kwargs)

    monkeypatch.setattr(planner, "_insert_job_for_run", _insert_job_for_run)

    attempted = await planner.plan_tick(
        object(),
        plan={
            "id": "plan-t66y",
            "name": "计划 T66Y",
            "sources": ["t66y"],
            "sections": {"t66y": ["高清中文字幕"]},
            "keywords": [],
            "discover_mode": "stop_tid",
            "page_limit": 1,
        },
        run_id="run-t66y",
    )

    assert attempted == 2
    assert all(job["params"]["section"] == "高清中文字幕" for job in seen)


@pytest.mark.asyncio
async def test_planner_loop_parses_string_false_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = SimpleNamespace(planner_run_on_start="false", planner_enabled="false", enabled=True)
    stop_event = asyncio.Event()

    async def _sleep(event: asyncio.Event, _delay: float) -> None:
        event.set()

    async def _boom_list_enabled_cron_plans(_pool: Any) -> list[Any]:
        raise AssertionError("planner tick should stay disabled")

    monkeypatch.setattr(planner, "load_crawler_config", lambda: cfg)
    monkeypatch.setattr(planner, "_planner_sleep", _sleep)
    monkeypatch.setattr(planner, "list_enabled_cron_plans", _boom_list_enabled_cron_plans)

    await planner.planner_loop(object(), cfg, {}, stop_event=stop_event)
