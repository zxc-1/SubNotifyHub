from __future__ import annotations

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
