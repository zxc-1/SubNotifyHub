from __future__ import annotations

from types import SimpleNamespace

import pytest

from crawler import runtime as crawler_runtime
from crawler.models.types import Candidate, CrawlJob
from crawler.pipeline import run_job as run_job_module


class _RunOnceHttpOnlyHarness:
    def __init__(self) -> None:
        self.jobs = [CrawlJob(id="job-http-only-1", queue="http", source="x1080x", kind="discover", params={"section": "中文字幕"})]
        self.seen: list[str] = []

    @staticmethod
    async def ensure_pool(app_state=None):  # type: ignore[no-untyped-def]
        del app_state
        return object()

    @staticmethod
    async def planner_tick(pool, cfg):  # type: ignore[no-untyped-def]
        del pool, cfg
        return 0

    async def pick_one_job(self, pool, queue, worker_id):  # type: ignore[no-untyped-def]
        del pool, queue, worker_id
        return self.jobs.pop(0) if self.jobs else None

    async def mark_heartbeat(self, pool, job_id, *, progress_done=0, progress_total=0):  # type: ignore[no-untyped-def]
        del pool, progress_done, progress_total
        self.seen.append(f"heartbeat:{job_id}")

    async def mark_done(self, pool, job_id, result):  # type: ignore[no-untyped-def]
        del pool, result
        self.seen.append(f"done:{job_id}")

    async def mark_failed(self, pool, job_id, **kwargs):  # type: ignore[no-untyped-def]
        del pool, kwargs
        self.seen.append(f"failed:{job_id}")

    async def prepare_discover_job(self, pool, job, ctx):  # type: ignore[no-untyped-def]
        del pool
        assert ctx["web_access_enabled"] is True

        class _Plugin:
            async def discover(self, plugin_ctx):  # type: ignore[no-untyped-def]
                del plugin_ctx
                return [
                    Candidate(
                        external_id="cand-1",
                        detail_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1",
                        meta={"title": "demo", "publish_date": "2026-05-20"},
                    )
                ]

        plugin_ctx = dict(ctx)
        plugin_ctx["job"] = job
        plugin_ctx["params"] = dict(job.params or {})
        plugin_ctx["enqueue_job"] = lambda **kwargs: None
        return run_job_module.DiscoverJobContext(
            pool=object(),
            job=job,
            ctx=ctx,
            plugin=_Plugin(),
            params=dict(job.params or {}),
            discover_mode="stop_tid",
            scope="section:中文字幕",
            plugin_ctx=plugin_ctx,
        )

    @staticmethod
    async def persist_discovered_candidates(context, state):  # type: ignore[no-untyped-def]
        del context
        state.saved = len(state.candidates)

    @staticmethod
    async def schedule_detail_jobs(context, state):  # type: ignore[no-untyped-def]
        del context, state

    async def build_discover_result(self, context, state):  # type: ignore[no-untyped-def]
        self.seen.append(f"run:{context.job.id}:{context.job.source}:{context.job.kind}")
        return {"ok": True, "saved": state.saved, "mode": "http", "stealth_backend": None}

    @staticmethod
    def load_crawler_config() -> SimpleNamespace:
        return SimpleNamespace(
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
        )

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(crawler_runtime, "ensure_pool", self.ensure_pool)
        monkeypatch.setattr(crawler_runtime, "planner_tick", self.planner_tick)
        monkeypatch.setattr(crawler_runtime, "pick_one_job", self.pick_one_job)
        monkeypatch.setattr(crawler_runtime, "mark_heartbeat", self.mark_heartbeat)
        monkeypatch.setattr(crawler_runtime, "mark_done", self.mark_done)
        monkeypatch.setattr(crawler_runtime, "mark_failed", self.mark_failed)
        monkeypatch.setattr(run_job_module, "prepare_discover_job", self.prepare_discover_job)
        monkeypatch.setattr(run_job_module, "persist_discovered_candidates", self.persist_discovered_candidates)
        monkeypatch.setattr(run_job_module, "schedule_detail_jobs", self.schedule_detail_jobs)
        monkeypatch.setattr(run_job_module, "build_discover_result", self.build_discover_result)
        monkeypatch.setattr(crawler_runtime, "load_crawler_config", self.load_crawler_config)


@pytest.mark.asyncio
async def test_run_once_stays_on_web_access_only_path(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _RunOnceHttpOnlyHarness()
    harness.install(monkeypatch)

    def fail_if_stealth_backend_is_built(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"HTTP-only run_once must not build stealth backend: args={args}, kwargs={kwargs}")

    async def fail_if_stealth_executor_runs(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"HTTP-only run_once must not execute stealth backend: args={args}, kwargs={kwargs}")

    import web_access.executors.manager as executor_manager
    import web_access.executors.stealth_backends as stealth_backends

    monkeypatch.setattr(executor_manager, "build_stealth_backend", fail_if_stealth_backend_is_built)
    monkeypatch.setattr(stealth_backends, "build_stealth_backend", fail_if_stealth_backend_is_built)
    monkeypatch.setattr("web_access.executors.stealth_executor.StealthExecutor.run", fail_if_stealth_executor_runs)

    result = await crawler_runtime.run_once()

    assert result["ok"] is True
    assert result["processed"] == 1
    assert result["stop_reason"] == "queue_empty"
    assert harness.seen == [
        "heartbeat:job-http-only-1",
        "run:job-http-only-1:x1080x:discover",
        "done:job-http-only-1",
    ]
