from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from crawler import runtime as crawler_runtime
from crawler.models.types import CrawlJob


def _build_runtime_cfg() -> SimpleNamespace:
    return SimpleNamespace(
        sources=["demo"],
        planner_enabled=True,
        db_path="ignored.sqlite3",
        http_concurrency=1,
        t66y_sections=(),
        x1080x_sections=(),
        x1080x_base_url="https://example.com/x1080x",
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
    )


@dataclass
class _FakeCrawlerPorts:
    jobs: list[CrawlJob]
    run_job_error: Exception | None = None
    stage_events: list[str] = field(default_factory=list)
    heartbeat_calls: list[tuple[str, int, int]] = field(default_factory=list)
    failed_records: list[dict[str, Any]] = field(default_factory=list)
    done_records: list[dict[str, Any]] = field(default_factory=list)
    planner_calls: int = 0
    backoff_inputs: list[int] = field(default_factory=list)

    async def ensure_pool(self, app_state: Any | None = None) -> object:
        del app_state
        return object()

    async def planner_tick(self, pool: object, cfg: Any) -> int:
        del pool, cfg
        self.planner_calls += 1
        return 1

    async def pick_one_job(self, pool: object, queue: str, worker_id: str):  # type: ignore[no-untyped-def]
        del pool, worker_id
        assert queue == "http"
        self.stage_events.append("pick_job")
        if self.jobs:
            return self.jobs.pop(0)
        return None

    async def mark_heartbeat(self, pool: object, job_id: str, progress_done: int = 0, progress_total: int = 0) -> None:
        del pool
        self.heartbeat_calls.append((job_id, progress_done, progress_total))

    async def run_job(self, pool: object, job: CrawlJob, ctx: dict[str, Any]) -> dict[str, Any]:
        del pool, ctx
        self.stage_events.append("run_job")
        if self.run_job_error is not None:
            raise self.run_job_error
        return {"ok": True, "job_id": job.id}

    async def mark_done(self, pool: object, job_id: str, result: dict[str, Any]) -> None:
        del pool
        self.stage_events.append("mark_done")
        self.done_records.append({"job_id": job_id, "result": result})

    def next_backoff_sec(self, attempt: int) -> int:
        self.backoff_inputs.append(attempt)
        return 42

    async def mark_failed(
        self,
        pool: object,
        job_id: str,
        *,
        attempt: int,
        next_delay_sec: int,
        error: str,
        error_code: str | None = None,
        error_category: str | None = None,
        error_class: str | None = None,
        handling_semantics: str | None = None,
        failure_stage: str | None = None,
    ) -> None:
        del pool
        self.stage_events.extend(["mark_failed", "schedule_retry"])
        self.failed_records.append(
            {
                "job_id": job_id,
                "attempt": attempt,
                "next_delay_sec": next_delay_sec,
                "error": error,
                "error_code": error_code,
                "error_category": error_category,
                "error_class": error_class,
                "handling_semantics": handling_semantics,
                "failure_stage": failure_stage,
            }
        )


@pytest.mark.asyncio
async def test_crawler_run_once_uses_default_budget_when_env_values_are_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_ports = _FakeCrawlerPorts(jobs=[])

    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_JOBS", "not-an-int")
    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_SECONDS", "not-a-float")
    monkeypatch.setattr(crawler_runtime, "load_crawler_config", _build_runtime_cfg)
    monkeypatch.setattr(crawler_runtime, "ensure_pool", fake_ports.ensure_pool)
    monkeypatch.setattr(crawler_runtime, "planner_tick", fake_ports.planner_tick)

    summary = await crawler_runtime.run_once(
        runtime_dependencies={
            "pick_one_job": fake_ports.pick_one_job,
            "mark_heartbeat": fake_ports.mark_heartbeat,
            "run_job": fake_ports.run_job,
            "mark_done": fake_ports.mark_done,
            "mark_failed": fake_ports.mark_failed,
            "next_backoff_sec": fake_ports.next_backoff_sec,
        }
    )

    assert summary["max_jobs"] == 60
    assert summary["max_seconds"] == 120.0
    assert summary["stop_reason"] == "queue_empty"
    assert fake_ports.stage_events == ["pick_job"]


@pytest.mark.asyncio
async def test_crawler_main_loop_processes_job_through_public_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ports = _FakeCrawlerPorts(jobs=[CrawlJob(id="job-1", queue="http", source="demo", kind="discover", params={"section": "main"})])

    monkeypatch.setattr(crawler_runtime, "load_crawler_config", _build_runtime_cfg)
    monkeypatch.setattr(crawler_runtime, "ensure_pool", fake_ports.ensure_pool)
    monkeypatch.setattr(crawler_runtime, "planner_tick", fake_ports.planner_tick)

    summary = await crawler_runtime.run_once(
        runtime_dependencies={
            "pick_one_job": fake_ports.pick_one_job,
            "mark_heartbeat": fake_ports.mark_heartbeat,
            "run_job": fake_ports.run_job,
            "mark_done": fake_ports.mark_done,
            "mark_failed": fake_ports.mark_failed,
            "next_backoff_sec": fake_ports.next_backoff_sec,
        }
    )

    assert summary["processed"] == 1
    assert summary["failed"] == 0
    assert summary["stop_reason"] == "queue_empty"
    assert fake_ports.planner_calls == 1
    assert fake_ports.stage_events == ["pick_job", "run_job", "mark_done", "pick_job"]
    assert fake_ports.heartbeat_calls == [("job-1", 0, 0)]
    assert fake_ports.done_records == [{"job_id": "job-1", "result": {"ok": True, "job_id": "job-1"}}]
    assert fake_ports.failed_records == []


@pytest.mark.asyncio
async def test_crawler_main_loop_marks_failed_and_schedules_retry_on_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ports = _FakeCrawlerPorts(
        jobs=[CrawlJob(id="job-2", queue="http", source="demo", kind="discover", params={"section": "main"}, attempt=2)],
        run_job_error=RuntimeError("plugin boom"),
    )

    monkeypatch.setattr(crawler_runtime, "load_crawler_config", _build_runtime_cfg)
    monkeypatch.setattr(crawler_runtime, "ensure_pool", fake_ports.ensure_pool)
    monkeypatch.setattr(crawler_runtime, "planner_tick", fake_ports.planner_tick)

    summary = await crawler_runtime.run_once(
        runtime_dependencies={
            "pick_one_job": fake_ports.pick_one_job,
            "mark_heartbeat": fake_ports.mark_heartbeat,
            "run_job": fake_ports.run_job,
            "mark_done": fake_ports.mark_done,
            "mark_failed": fake_ports.mark_failed,
            "next_backoff_sec": fake_ports.next_backoff_sec,
        }
    )

    assert summary["processed"] == 0
    assert summary["failed"] == 1
    assert summary["stop_reason"] in {"job_failed", "retry_scheduled", "queue_empty"}
    assert fake_ports.planner_calls == 1
    assert fake_ports.stage_events == ["pick_job", "run_job", "mark_failed", "schedule_retry", "pick_job"]
    assert fake_ports.heartbeat_calls == [("job-2", 0, 0)]
    assert fake_ports.backoff_inputs == [2]
    assert fake_ports.done_records == []
    assert fake_ports.failed_records == [
        {
            "job_id": "job-2",
            "attempt": 2,
            "next_delay_sec": 42,
            "error": "plugin boom",
            "error_code": "crawler.job.runtime_failed",
            "error_category": "integration",
            "error_class": "真故障异常",
            "handling_semantics": "fail-fast",
            "failure_stage": "crawler_main_loop",
        }
    ]


class _DelayedRetryPool:
    def __init__(self) -> None:
        self.snapshot_calls = 0

    async def fetchone_optional(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        self.snapshot_calls += 1
        if self.snapshot_calls == 1:
            return {
                "pending_count": 1,
                "ready_count": 0,
                "next_run_after": datetime.now(timezone.utc) + timedelta(seconds=30),
            }
        return {"pending_count": 0, "ready_count": 0, "next_run_after": None}


@dataclass
class _RunPlanOnceDelayedRetryHarness:
    pool: _DelayedRetryPool = field(default_factory=_DelayedRetryPool)
    pick_results: list[CrawlJob | None] = field(
        default_factory=lambda: [
            CrawlJob(id="job-retry", queue="http", source="demo", kind="discover", params={"section": "main"}, attempt=0),
            None,
            CrawlJob(id="job-retry", queue="http", source="demo", kind="discover", params={"section": "main"}, attempt=1),
            None,
        ]
    )
    events: list[str] = field(default_factory=list)
    sleeps: list[float] = field(default_factory=list)

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(crawler_runtime, "load_crawler_config", _build_runtime_cfg)
        monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_JOBS", "4")
        monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_SECONDS", "120")
        monkeypatch.setattr(crawler_runtime, "ensure_pool", self.ensure_pool)
        monkeypatch.setattr(crawler_runtime, "get_plan", self.get_plan)
        monkeypatch.setattr(crawler_runtime, "create_run", self.create_run)
        monkeypatch.setattr(crawler_runtime, "plan_tick", self.plan_tick)
        monkeypatch.setattr(crawler_runtime, "pick_one_job_for_run", self.pick_one_job_for_run)
        monkeypatch.setattr(crawler_runtime, "run_job", self.run_job)
        monkeypatch.setattr(crawler_runtime, "mark_failed", self.mark_failed)
        monkeypatch.setattr(crawler_runtime, "mark_done", self.mark_done)
        monkeypatch.setattr(crawler_runtime, "mark_heartbeat", self.mark_heartbeat)
        monkeypatch.setattr(crawler_runtime, "try_finalize_run", self.try_finalize_run)
        monkeypatch.setattr(crawler_runtime, "next_backoff_sec", lambda attempt: 30)
        monkeypatch.setattr(crawler_runtime.asyncio, "sleep", self.sleep)

    async def ensure_pool(self, app_state: Any | None = None) -> _DelayedRetryPool:
        del app_state
        return self.pool

    async def get_plan(self, _pool: _DelayedRetryPool, *, plan_id: str) -> dict[str, Any]:
        return {
            "id": plan_id,
            "name": "retry-plan",
            "enabled": True,
            "sources": ["demo"],
            "sections": {"demo": ["main"]},
            "keywords": [],
            "discover_mode": "stop_tid",
            "page_limit": 1,
            "cron_enabled": False,
            "cron_expr": "",
        }

    async def create_run(self, _pool: _DelayedRetryPool, *, plan: dict[str, Any], trigger: str, scheduled_for: Any, trace_id: str) -> str:
        del plan, trigger, scheduled_for, trace_id
        return "00000000-0000-0000-0000-000000000001"

    async def plan_tick(self, _pool: _DelayedRetryPool, *, plan: dict[str, Any], run_id: str) -> int:
        del plan, run_id
        return 1

    async def pick_one_job_for_run(self, _pool: _DelayedRetryPool, *, queue: str, worker_id: str, run_id: str) -> CrawlJob | None:
        del _pool, worker_id, run_id
        assert queue == "http"
        self.events.append("pick")
        return self.pick_results.pop(0)

    async def run_job(self, _pool: _DelayedRetryPool, job: CrawlJob, ctx: dict[str, Any]) -> dict[str, Any]:
        del _pool, ctx
        self.events.append(f"run:{job.attempt}")
        if job.attempt == 0:
            raise RuntimeError("transient transport_error")
        return {"ok": True, "job_id": job.id}

    async def mark_failed(self, _pool: _DelayedRetryPool, job_id: str, *, attempt: int, next_delay_sec: int, error: str, **_kwargs: Any) -> None:
        del _pool, job_id, error
        self.events.append(f"failed:{attempt}:{next_delay_sec}")

    async def mark_done(self, _pool: _DelayedRetryPool, job_id: str, result: dict[str, Any]) -> None:
        del _pool, result
        self.events.append(f"done:{job_id}")

    async def mark_heartbeat(self, _pool: _DelayedRetryPool, job_id: str, *, progress_done: int, progress_total: int) -> None:
        del _pool, progress_done, progress_total
        self.events.append(f"heartbeat:{job_id}")

    async def try_finalize_run(self, _pool: _DelayedRetryPool, *, run_id: str) -> None:
        del _pool, run_id

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)


@pytest.mark.asyncio
async def test_run_plan_once_waits_for_delayed_retry_before_declaring_queue_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _RunPlanOnceDelayedRetryHarness()
    harness.install(monkeypatch)

    result = await crawler_runtime.run_plan_once(plan_id="plan-1")

    assert result["processed"] == 1
    assert result["failed"] == 1
    assert result["stop_reason"] == "queue_empty"
    assert harness.sleeps
    assert harness.events == [
        "pick",
        "heartbeat:job-retry",
        "run:0",
        "failed:0:30",
        "pick",
        "pick",
        "heartbeat:job-retry",
        "run:1",
        "done:job-retry",
        "pick",
    ]
