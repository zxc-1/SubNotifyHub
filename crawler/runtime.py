from __future__ import annotations

import asyncio
import json
import os
import socket
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from core.bool_flags import parse_bool_flag
from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_bool, env_float, env_int
from core.exceptions.policy import build_runtime_policy_details
from core.logging import get_biz_logger, get_trace_id
from core.loop_local import loop_local
from core.suppress import suppress
from crawler.config import load_crawler_config
from crawler.db.migrations import ensure_crawler_plan_keywords_column, run_crawler_migrations
from crawler.db.sqlite import SQLitePool, SQLiteUnavailable, create_sqlite_pool, run_ddl
from crawler.pipeline.run_job import next_backoff_sec, run_job
from crawler.plans.store import get_plan
from crawler.queue.jobs import mark_done, mark_failed, mark_heartbeat, pick_one_job, pick_one_job_for_run
from crawler.runs.store import create_run, expedite_retry_waits, find_live_run, get_run, run_creation_lock, try_finalize_run
from crawler.scheduler.planner import plan_tick
from web_access.asset_service import get_or_create_asset_service
from web_access.service import get_or_create_page_service

biz = get_biz_logger(__name__)

# 兼容：run_once 可能在没有 FastAPI app_state 的场景被调用（例如 TG bot）。
# 这里提供一个进程级的共享连接池兜底，避免每次交互都创建新连接。
_GLOBAL_POOL: SQLitePool | None = None


def _get_global_pool_lock() -> asyncio.Lock:
    return loop_local("crawler:runtime:global_pool_lock", asyncio.Lock)


class PlanNotFoundError(RuntimeError):
    """`run_plan_once` 在采集计划不存在时抛出的显式异常。"""


def busy_run_owner(trigger: str) -> str:
    """挡住「立即运行」的那一轮怎么称呼：上一次立即运行（trigger=manual，剩下的作业还在后台跑）或定时抓取。"""
    return "上一轮立即运行" if trigger == "manual" else "定时抓取"


class PlanRunBusyError(RuntimeError):
    """该计划还有一轮在抓（定时的，或上一次立即运行留在后台的作业），「立即运行」没有启动（不会再建一个 run 一起抓同一批版块）。

    那一轮只在等重试时，retry_jobs 是等重试的作业数，expedited_jobs 是这次提前了重试的个数，
    retry_in_s 是最早的重试还要等几秒；它确实在抓时 retry_jobs=0、retry_in_s=None。"""

    def __init__(
        self,
        *,
        plan_id: str,
        run_id: str,
        trigger: str,
        retry_jobs: int = 0,
        expedited_jobs: int = 0,
        retry_in_s: int | None = None,
    ) -> None:
        super().__init__(f"plan {plan_id} 的{busy_run_owner(trigger)}还在进行（run {run_id}，trigger={trigger}），本次立即运行未启动")
        self.plan_id = plan_id
        self.run_id = run_id
        self.trigger = trigger
        self.retry_jobs = retry_jobs
        self.expedited_jobs = expedited_jobs
        self.retry_in_s = retry_in_s

    def details(self) -> dict[str, Any]:
        out: dict[str, Any] = {"run_id": self.run_id, "trigger": self.trigger}
        if self.retry_jobs:
            out.update(retry_jobs=self.retry_jobs, expedited_jobs=self.expedited_jobs, retry_in_s=self.retry_in_s)
        return out

    def user_message(self) -> str:
        owner = busy_run_owner(self.trigger)
        if not self.retry_jobs:
            doing = "还在后台抓取" if self.trigger == "manual" else "还在进行"
            return f"该计划的{owner}{doing}，本次立即运行没有启动（不会重复抓取）"
        wait = int(self.retry_in_s or 0)
        when = "马上重试" if wait <= 5 else f"约 {_wait_text(wait)}后重试"
        if self.expedited_jobs:
            when = "已改为马上重试" if wait <= 5 else f"已提前到{when}"
        return f"该计划的{owner}有 {self.retry_jobs} 个页面抓失败在等重试，{when}；本次立即运行没有另起一轮（不会重复抓取）"


def _wait_text(seconds: int) -> str:
    return f"{seconds} 秒" if seconds < 60 else f"{(seconds + 59) // 60} 分钟"


def _parse_run_after(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _seconds_until_run_after(value: Any, *, now: datetime | None = None) -> float:
    run_after = _parse_run_after(value)
    if run_after is None:
        return 0.0
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return max(0.0, (run_after - now_utc).total_seconds())


async def _run_pending_job_snapshot(pool: SQLitePool, *, run_id: str, queue: str) -> dict[str, Any]:
    row = await pool.fetchone_optional(
        """
        SELECT
          COUNT(*) AS pending_count,
          SUM(CASE WHEN run_after <= now() THEN 1 ELSE 0 END) AS ready_count,
          MIN(run_after) AS next_run_after
        FROM crawler.crawler_jobs
        WHERE run_id=$1::uuid
          AND queue=$2
          AND status='pending'
        """,
        run_id,
        queue,
    )
    return row or {}


async def _wait_for_delayed_run_job(
    pool: SQLitePool,
    *,
    run_id: str,
    queue: str,
    start_ts: float,
    max_seconds: float,
) -> str | None:
    pending_snapshot = await _run_pending_job_snapshot(pool, run_id=run_id, queue=queue)
    pending_count = int(pending_snapshot.get("pending_count") or 0)
    if pending_count <= 0:
        return "queue_empty"

    elapsed = asyncio.get_event_loop().time() - start_ts
    remaining = max(0.0, max_seconds - elapsed)
    if remaining <= 0:
        return "budget_time"

    delay = _seconds_until_run_after(pending_snapshot.get("next_run_after"))
    poll_cap = env_float("CRAWLER_RUN_ONCE_RETRY_POLL_MAX_SECONDS", 30.0, min_value=0.1)
    sleep_s = min(max(0.1, delay), remaining, poll_cap)
    biz.detail(
        "当前无 ready job，但本 run 仍有延迟重试任务；等待后继续轮询。",
        run_id=run_id,
        pending_count=pending_count,
        ready_count=int(pending_snapshot.get("ready_count") or 0),
        next_run_after=str(pending_snapshot.get("next_run_after") or ""),
        sleep_s=round(sleep_s, 3),
    )
    await asyncio.sleep(sleep_s)
    return None


async def _try_finalize_run_snapshot(pool: SQLitePool, *, run_id: str, final: bool = False) -> None:
    try:
        await try_finalize_run(pool, run_id=run_id)
    except Exception as e:
        if final:
            biz.warn(
                "⚠️ Run 最终汇总更新失败：已忽略该异常，不影响本次执行结果返回。建议：检查 DB 连接/权限或稍后重试。",
                run_id=run_id,
                reason=str(e),
                exc_info=True,
            )
        else:
            biz.warn(
                "⚠️ Run 汇总更新失败：不影响采集结果，但会影响运行记录展示。",
                run_id=run_id,
                reason=str(e),
                exc_info=True,
            )


# 立即运行返回时这一轮不一定跑完了：时间上限先到、或剩下的作业被后台 worker 领走。等它跑完时多久查一次，
# 作业表连续多久没变化就不等了（退避单次最长 640 秒、一个作业抓一页几分钟，30 分钟没动静说明没人在推进）
_RUN_END_POLL_S = 5.0
_RUN_END_STALL_S = 1800.0
_RUN_PROGRESS_KEYS = ("jobs_done", "jobs_failed", "jobs_running", "jobs_pending", "saved")


def _summary_dict(value: Any) -> dict[str, Any]:
    """run 记录里的 summary：SQLite 里是 JSON 文本。"""
    if isinstance(value, dict):
        return value
    try:
        loaded = json.loads(value) if isinstance(value, str) and value.strip() else {}
    except ValueError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _run_elapsed_s(started_at: Any, finished_at: Any) -> float | None:
    """这一轮从开始到结束（没结束就到现在）的秒数；库里不带时区的时间是 UTC。"""
    start = _parse_run_after(started_at)
    if start is None:
        return None
    end = _parse_run_after(finished_at) or datetime.now(timezone.utc)
    return round(max(0.0, (end - start).total_seconds()), 3)


async def _run_progress(pool: SQLitePool, *, run_id: str, refresh: bool = True) -> dict[str, Any] | None:
    """这一轮现在的状态和汇总。refresh 时先按作业表刷新汇总（作业全部结束就收尾），再读 run 记录。"""
    if refresh:
        await _try_finalize_run_snapshot(pool, run_id=run_id)
    run = await get_run(pool, run_id)
    if run is None:
        return None
    return {
        "run_status": str(run.get("status") or ""),
        "run_summary": _summary_dict(run.get("summary")),
        "run_duration_s": _run_elapsed_s(run.get("started_at"), run.get("finished_at")),
    }


async def _final_run_progress(pool: SQLitePool, *, run_id: str) -> dict[str, Any]:
    """立即运行收尾后这一轮的真实状态（run_status 为 running 表示还有作业没跑完）；读失败时不带这几个字段。"""
    await _try_finalize_run_snapshot(pool, run_id=run_id, final=True)
    try:
        return await _run_progress(pool, run_id=run_id, refresh=False) or {}
    except Exception as exc:
        biz.warn(
            "⚠️ 立即运行结束后读取这一轮的汇总失败：结果里只有立即执行这部分的数字。建议：检查 SQLite 连接，到任务页看这一轮的结果。",
            run_id=run_id,
            exc=exc,
        )
        return {}


async def _report_run_progress(on_progress: Callable[[dict[str, Any]], Awaitable[None]] | None, progress: dict[str, Any], *, run_id: str) -> None:
    if on_progress is None:
        return
    try:
        await on_progress(progress)
    except Exception as exc:
        biz.warn_once(
            "⚠️ 等立即运行跑完时更新进度失败：已忽略，继续等这一轮跑完。建议：查看错误字段。",
            key=f"run_end_progress:{type(exc).__name__}",
            run_id=run_id,
            exc=exc,
        )


async def wait_for_run_end(
    app_state: Any | None,
    *,
    run_id: str,
    on_progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    poll_s: float = _RUN_END_POLL_S,
    stall_s: float = _RUN_END_STALL_S,
) -> dict[str, Any]:
    """等立即运行没跑完的那一轮被后台 worker 跑完。

    返回最新的 run_status / run_summary / run_duration_s，外加 wait_result：finished（跑完了）、
    no_workers（本进程没有在跑的采集 worker，剩下的作业没人领，不等）、stalled（连续 stall_s 秒作业表没变化）、
    missing（run 记录没了）。还在等的每一轮都把最新状态交给 on_progress；它出错只记告警。
    """
    pool = await ensure_pool(app_state)
    last_key: tuple[int, ...] | None = None
    last_change = time.monotonic()
    while True:
        progress = await _run_progress(pool, run_id=run_id)
        if progress is None:
            return {"wait_result": "missing"}
        if progress["run_status"] != "running":
            return {**progress, "wait_result": "finished"}
        if not _queue_workers_active(app_state, load_crawler_config()):
            return {**progress, "wait_result": "no_workers"}
        key = tuple(int(progress["run_summary"].get(k) or 0) for k in _RUN_PROGRESS_KEYS)
        if key != last_key:
            last_key, last_change = key, time.monotonic()
        elif time.monotonic() - last_change >= stall_s:
            return {**progress, "wait_result": "stalled"}
        await _report_run_progress(on_progress, progress, run_id=run_id)
        await asyncio.sleep(poll_s)


async def _ensure_crawler_plan_keywords_column(pool: SQLitePool) -> None:
    await ensure_crawler_plan_keywords_column(pool)


async def ensure_pool(app_state: Any | None = None) -> SQLitePool:  # noqa: C901  # modularity: ignore
    """Ensure crawler DB pool.

    Priority:
    1) app_state.crawler_db_pool (if app_state provided)
    2) process-global shared pool

    This helper enables features (e.g. TG bot) to safely reuse the same DB pool
    even when a FastAPI Request/app_state is not available.
    """

    global _GLOBAL_POOL

    # 1) app_state
    if app_state is not None:
        pool0 = getattr(app_state, "crawler_db_pool", None)
        if pool0 is not None:
            return pool0

    # 2) global cache
    if _GLOBAL_POOL is not None:
        if app_state is not None:
            try:
                app_state.crawler_db_pool = _GLOBAL_POOL
            except Exception as e:
                suppress(site="crawler/runtime:expose_db_pool", exc=e, logger=biz, fallback=None)
        return _GLOBAL_POOL

    async with _get_global_pool_lock():
        # double-check
        if app_state is not None:
            pool1 = getattr(app_state, "crawler_db_pool", None)
            if pool1 is not None:
                return pool1
        if _GLOBAL_POOL is not None:
            return _GLOBAL_POOL

        cfg = load_crawler_config()
        db_path = str(getattr(cfg, "db_path", "") or "").strip()
        if not db_path:
            raise RuntimeError("CRAWLER_DB_PATH 为空：无法连接数据库")

        try:
            pool = await create_sqlite_pool(db_path, min_size=1, max_size=max(2, int(cfg.http_concurrency or 2)))
        except SQLiteUnavailable as e:
            raise RuntimeError(f"SQLite 不可用：{e}") from e

        ddl_path = os.path.join(os.path.dirname(__file__), "db", "ddl_sqlite.sql")
        await run_ddl(pool, ddl_path)
        await run_crawler_migrations(pool)

        _GLOBAL_POOL = pool
        if app_state is not None:
            try:
                app_state.crawler_db_pool = pool
            except Exception as e:
                suppress(site="crawler/runtime:expose_db_pool", exc=e, logger=biz, fallback=None)
        return pool


# Backward-compatible alias
async def _ensure_pool(app_state: Any) -> SQLitePool:
    return await ensure_pool(app_state)


async def close_global_pool(app_state: Any | None = None) -> None:
    """Close and forget the process-global crawler pool during app shutdown."""

    global _GLOBAL_POOL

    pool = _GLOBAL_POOL
    _GLOBAL_POOL = None
    if app_state is not None and getattr(app_state, "crawler_db_pool", None) is pool:
        delattr(app_state, "crawler_db_pool")
    if pool is not None:
        await pool.close()


def _default_cover_dir() -> str:
    resolved, _used_fallback = resolve_file_with_data_fallback("/data/crawler/covers", fallback_name="crawler/covers", managed_prefix="/data")
    return str(resolved)


def _build_ctx(cfg) -> dict[str, Any]:
    # Minimal runtime context for plugins/pipeline.
    ctx: dict[str, Any] = {
        "t66y_sections": cfg.t66y_sections,
        "x1080x_sections": cfg.x1080x_sections,
        "x1080x_base_url": cfg.x1080x_base_url,
        "x1080x_fid": cfg.x1080x_fid,
        "x1080x_page_limit": cfg.x1080x_page_limit,
        "web_access_enabled": bool(cfg.web_access_enabled),
        "web_access_timeout_s": float(cfg.web_access_timeout_s),
        "web_access_max_attempts": int(cfg.web_access_max_attempts),
        "web_access_session_ttl_s": float(cfg.web_access_session_ttl_s),
        "web_access_preheat_enabled": bool(cfg.web_access_preheat_enabled),
        "web_access_preheat_interval_s": float(cfg.web_access_preheat_interval_s),
        "crawler_circuit_fail_threshold": int(cfg.circuit_fail_threshold),
        "crawler_circuit_cool_down_s": float(cfg.circuit_cool_down_s),
        "crawler_circuit_cool_down_jitter_s": float(cfg.circuit_cool_down_jitter_s),
        "network_user_agent": cfg.network_user_agent,
        "network_proxy_url": cfg.network_proxy_url,
        "network_timeout_s": int(cfg.network_timeout_s),
        "network_locale": cfg.network_locale,
        "network_timezone_id": cfg.network_timezone_id,
        "browser_type": cfg.browser_type,
        "heartbeat_interval_s": int(cfg.heartbeat_interval_s),
        "job_stale_timeout_s": int(cfg.job_stale_timeout_s),
        "delivery_stale_timeout_s": int(cfg.delivery_stale_timeout_s),
        "reaper_interval_s": int(cfg.reaper_interval_s),
        "sehuatang_page_limit": int(cfg.sehuatang_page_limit),
        "sehuatang_discover_mode": str(cfg.sehuatang_discover_mode or "").strip() or "stop_tid",
        # cover download
        "cover_download_enabled": env_bool("CRAWLER_COVER_DOWNLOAD", True),
        "cover_dir": os.environ.get("CRAWLER_COVER_DIR", _default_cover_dir()),
        # base urls (can be overridden by env)
        "sehuatang_domain": os.environ.get("CRAWLER_SEHUATANG_DOMAIN", "https://sehuatang.org").strip(),
        "sehuatang_section_map": {},
        "t66y_base_url": os.environ.get("CRAWLER_T66Y_BASE_URL", "https://t66y.com").strip(),
    }
    get_or_create_page_service(ctx)
    get_or_create_asset_service(ctx)
    return ctx


async def run_once(
    app_state: Any | None = None,
    *,
    runtime_dependencies: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one crawler round immediately (admin UI button).

    Behavior:
    1) Do not create new discover jobs.
    2) Execute pending jobs until queues are empty or budget reached.

    This does NOT require the background CrawlerService to be running.
    """
    cfg = load_crawler_config()

    # ---- 0) entry ----
    worker_id = f"run_once:{socket.gethostname()}:{os.getpid()}"
    max_jobs = env_int("CRAWLER_RUN_ONCE_MAX_JOBS", 60, min_value=1)
    max_seconds = env_float("CRAWLER_RUN_ONCE_MAX_SECONDS", 120.0, min_value=0.1)
    start_ts = asyncio.get_event_loop().time()

    deps = runtime_dependencies or {}
    pick_one_job_fn = deps.get("pick_one_job", pick_one_job)
    mark_heartbeat_fn = deps.get("mark_heartbeat", mark_heartbeat)
    run_job_fn = deps.get("run_job", run_job)
    mark_done_fn = deps.get("mark_done", mark_done)
    mark_failed_fn = deps.get("mark_failed", mark_failed)
    next_backoff_sec_fn = deps.get("next_backoff_sec", next_backoff_sec)

    planned = 0
    processed = 0
    failed = 0
    stop_reason = "unknown"

    with biz.entry(
        domain="NSFW",
        action="立即执行",
        group_title="run_once",
        worker_id=worker_id,
        max_jobs=max_jobs,
        max_seconds=max_seconds,
    ):
        biz.step("加载配置")
        biz.detail(
            "当前立即执行参数",
            sources=list(getattr(cfg, "sources", []) or []),
            planner_enabled=bool(getattr(cfg, "planner_enabled", False)),
            db_path_configured=bool(str(getattr(cfg, "db_path", "") or "").strip()),
        )

        biz.step("连接数据库")
        pool = await ensure_pool(app_state)
        ctx = _build_ctx(cfg)

        # 1) No implicit discovery planning here. The current NSFW UI runs
        # concrete plans via run_plan_once(plan_id); this entry only drains
        # already queued work.
        biz.step("跳过全局采集规划")
        biz.info("立即执行只消费已有队列；需要新增采集任务请运行具体采集计划。")

        # 2) Execute jobs
        biz.step("开始执行队列任务")
        while processed < max_jobs and (asyncio.get_event_loop().time() - start_ts) < max_seconds:
            job = await pick_one_job_fn(pool, "http", worker_id)
            if job is None:
                stop_reason = "queue_empty"
                break

            # 对管理员来说：知道“我现在在跑哪个任务”很重要
            biz.step(
                "领取并执行任务",
                job_id=str(job.id),
                kind=str(job.kind),
                source=str(job.source),
                attempt=int(job.attempt or 0),
            )
            try:
                await mark_heartbeat_fn(pool, job.id, progress_done=0, progress_total=0)
                result = await run_job_fn(pool, job, ctx)
                await mark_done_fn(pool, job.id, result)
                processed += 1
                biz.ok("任务完成", job_id=str(job.id), kind=str(job.kind), source=str(job.source))
            except Exception as e:
                failed += 1
                try:
                    delay = next_backoff_sec_fn(int(job.attempt or 0))
                except Exception as backoff_error:
                    delay = 30
                    biz.warn(
                        "⚠️ 任务退避时间计算失败：已回退到 30 秒默认重试间隔，请检查 attempt 数据或 next_backoff_sec 入参。",
                        job_id=str(job.id),
                        尝试次数=int(job.attempt or 0),
                        默认秒数=delay,
                        影响="任务仍会继续重试，但本次不会使用预期的退避曲线。",
                        建议="请检查 attempt 数据是否异常，或排查 next_backoff_sec 的入参范围。",
                        exc=backoff_error,
                    )
                runtime_policy = build_runtime_policy_details("crawler.job.runtime_failed")
                storage_runtime_policy = {key: value for key, value in runtime_policy.items() if key != "trace_id"}
                failure_payload = {
                    "error": str(e),
                    **runtime_policy,
                }
                await mark_failed_fn(
                    pool,
                    job.id,
                    attempt=int(job.attempt or 0),
                    next_delay_sec=int(delay),
                    error=str(e),
                    **storage_runtime_policy,
                )
                biz.warn(
                    "任务失败（已回退重试）：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    job_id=str(job.id),
                    kind=str(job.kind),
                    source=str(job.source),
                    **failure_payload,
                    next_delay_sec=int(delay),
                )

        if stop_reason == "unknown":
            if processed >= max_jobs:
                stop_reason = "budget_jobs"
            elif (asyncio.get_event_loop().time() - start_ts) >= max_seconds:
                stop_reason = "budget_time"
            else:
                stop_reason = "stopped"

        duration_s = round(asyncio.get_event_loop().time() - start_ts, 3)
        biz.ok(
            "立即执行结束",
            planned=planned,
            processed=processed,
            failed=failed,
            duration_s=duration_s,
            stop_reason=stop_reason,
        )

    return {
        "ok": True,
        "planned": planned,
        "processed": processed,
        "failed": failed,
        "max_jobs": max_jobs,
        "max_seconds": max_seconds,
        "stop_reason": stop_reason,
        "duration_s": round(asyncio.get_event_loop().time() - start_ts, 3),
    }


class _ManualRunGate:
    """手动「立即运行」（网页、TG）在本进程里逐个跑：同时点多个任务时按到达顺序排队，不并发抓站。"""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.waiting = 0


def _manual_run_gate() -> _ManualRunGate:
    return loop_local("crawler:runtime:manual_run_gate", _ManualRunGate)


def manual_runs_waiting(_app_state: Any | None = None) -> int:
    """排队等着跑的手动运行个数（不含正在跑的那个），任务页「正在抓取」用。"""
    return _manual_run_gate().waiting


async def run_plan_once(app_state: Any | None = None, *, plan_id: str) -> dict[str, Any]:
    """对单个计划立即执行一次；同一进程里的手动运行排队逐个跑，预算从轮到它时才开始算。

    该计划还有一轮在抓（定时的，或上一次立即运行留在后台 worker 手里的作业）时不启动，抛 PlanRunBusyError。
    """
    gate = _manual_run_gate()
    gate.waiting += 1
    try:
        await gate.lock.acquire()
    finally:
        gate.waiting -= 1
    try:
        result = await _run_plan_once_unlocked(app_state, plan_id=plan_id)
    finally:
        gate.lock.release()
    # 在日志分组外抛：被拒是正常结果，不该在分组里记成带堆栈的失败
    busy = result.get("busy_run") if isinstance(result, dict) else None
    if busy:
        retry = busy.get("retry") or {}
        raise PlanRunBusyError(
            plan_id=str(plan_id),
            run_id=str(busy.get("id") or ""),
            trigger=str(busy.get("trigger") or ""),
            retry_jobs=int(retry.get("retry_jobs") or 0),
            expedited_jobs=int(retry.get("expedited_jobs") or 0),
            retry_in_s=retry.get("retry_in_s") if retry else None,
        )
    return result


def _queue_workers_active(app_state: Any | None, cfg: Any) -> bool:
    """本进程有在跑的采集 worker（会去领排队作业）：CrawlerService 起了 worker 循环且采集开关开着。"""
    return bool(getattr(app_state, "crawler_workers_running", False)) and parse_bool_flag(getattr(cfg, "enabled", False), default=False)


async def _create_manual_run(pool: SQLitePool, *, app_state: Any | None, plan: dict[str, Any], cfg: Any) -> tuple[str | None, dict[str, Any] | None]:
    """建手动 run，返回 (run_id, None)；该计划还有一轮在跑时不建，返回 (None, 那一轮)。

    那一轮可能是定时的，也可能是上一次立即运行：它跑完自己那段就放开排队锁，剩下的作业还在后台 worker 手里。
    和定时 run 共用建 run 的锁：查和建之间定时那边插不进来，定时那边也会看到这里刚建的 run 而跳过。
    """
    plan_id = str(plan.get("id") or "")
    workers_active = _queue_workers_active(app_state, cfg)
    async with run_creation_lock():
        busy = await find_live_run(
            pool,
            plan_id=plan_id,
            workers_active=workers_active,
            stale_after_s=int(getattr(cfg, "job_stale_timeout_s", 180) or 180),
        )
        if busy is not None:
            # 那一轮只在等重试时并没有在抓：不另起 run，把它的重试提前，worker 马上领走
            retry = await expedite_retry_waits(pool, run_id=busy["id"]) if workers_active else None
            return None, {**busy, "retry": retry}
        run_id = await create_run(pool, plan=plan, trigger="manual", scheduled_for=None, trace_id=get_trace_id() or "")
    return run_id, None


def _record_busy_run_result(busy_run: dict[str, Any]) -> None:
    """立即运行没有另起一轮时的日志分组结论：那一轮在等重试（已提前）和确实在抓分开说，定时的和上一次立即运行也分开说。"""
    retry = busy_run.get("retry") or {}
    owner = busy_run_owner(str(busy_run.get("trigger") or ""))
    if retry.get("retry_jobs"):
        biz.set_result(
            "warn",
            f"⚠️ 立即运行没有另起一轮：{owner}在等重试，已把重试提前",
            在跑run=busy_run["id"],
            触发=busy_run["trigger"],
            等重试=retry.get("retry_jobs"),
            提前=retry.get("expedited_jobs"),
            几秒后重试=retry.get("retry_in_s"),
        )
    else:
        biz.set_result("warn", f"⚠️ 立即运行未启动：该计划的{owner}还在进行", 在跑run=busy_run["id"], 触发=busy_run["trigger"])


async def _run_plan_once_unlocked(app_state: Any | None = None, *, plan_id: str) -> dict[str, Any]:
    """Step2 PR2: run one specific plan once.

    Behavior:
    1) Create a run record.
    2) Plan discover jobs for the plan (tagged with run_id).
    3) Execute pending jobs for that run until empty or budget reached.

    This does NOT require the background CrawlerService to be running.
    """

    cfg = load_crawler_config()

    worker_id = f"run_once:{socket.gethostname()}:{os.getpid()}"
    max_jobs = env_int("CRAWLER_RUN_ONCE_MAX_JOBS", 60, min_value=1)
    max_seconds = env_float("CRAWLER_RUN_ONCE_MAX_SECONDS", 120.0, min_value=0.1)
    start_ts = asyncio.get_event_loop().time()

    planned = 0
    processed = 0
    failed = 0
    stop_reason = "unknown"

    with biz.entry(domain="NSFW", action="计划立即执行(PR2)", plan_id=str(plan_id), worker_id=worker_id):
        biz.step("连接数据库")
        pool = await ensure_pool(app_state)

        biz.step("读取采集计划")
        plan = await get_plan(pool, plan_id=plan_id)
        if not plan:
            raise PlanNotFoundError(f"plan not found: {plan_id}")
        biz.detail(
            "计划信息",
            plan_name=str(plan.get("name") or ""),
            sources=list(plan.get("sources") or []),
            cron_enabled=bool(plan.get("cron_enabled")),
            cron_expr=str(plan.get("cron_expr") or ""),
        )

        ctx = _build_ctx(cfg)

        biz.step("创建 Run 记录")
        run_id, busy_run = await _create_manual_run(pool, app_state=app_state, plan=plan, cfg=cfg)
        if busy_run is not None:
            _record_busy_run_result(busy_run)
            return {"ok": False, "plan_id": str(plan_id), "busy_run": busy_run}
        if not run_id:
            raise RuntimeError("failed to create run")
        biz.ok("Run 已创建", run_id=run_id)

        # 1) Plan jobs
        biz.step("规划本轮任务(PR2)")
        planned = int(await plan_tick(pool, plan=plan, run_id=run_id) or 0)
        biz.ok("已规划发现任务(PR2)", planned=planned, run_id=run_id)

        # 2) Execute jobs
        biz.step("开始执行队列任务(PR2,按 run_id 过滤)")
        while processed < max_jobs and (asyncio.get_event_loop().time() - start_ts) < max_seconds:
            job = await pick_one_job_for_run(pool, queue="http", worker_id=worker_id, run_id=run_id)

            if job is None:
                delayed_stop = await _wait_for_delayed_run_job(
                    pool,
                    run_id=run_id,
                    queue="http",
                    start_ts=start_ts,
                    max_seconds=max_seconds,
                )
                if delayed_stop is None:
                    continue
                stop_reason = delayed_stop
                break

            biz.step(
                "领取并执行任务",
                job_id=str(job.id),
                kind=str(job.kind),
                source=str(job.source),
                attempt=int(job.attempt or 0),
                run_id=run_id,
            )
            try:
                await mark_heartbeat(pool, job.id, progress_done=0, progress_total=0)
                result = await run_job(pool, job, ctx)
                await mark_done(pool, job.id, result)
                processed += 1
                biz.ok("任务完成", job_id=str(job.id), kind=str(job.kind), source=str(job.source))
            except Exception as e:
                failed += 1
                try:
                    delay = next_backoff_sec(int(job.attempt or 0))
                except Exception as backoff_error:
                    delay = 30
                    biz.warn(
                        "⚠️ 任务退避时间计算失败：已回退到 30 秒默认重试间隔，请检查 attempt 数据或 next_backoff_sec 入参。",
                        job_id=str(job.id),
                        尝试次数=int(job.attempt or 0),
                        默认秒数=delay,
                        影响="任务仍会继续重试，但本次不会使用预期的退避曲线。",
                        建议="请检查 attempt 数据是否异常，或排查 next_backoff_sec 的入参范围。",
                        exc=backoff_error,
                    )
                await mark_failed(
                    pool,
                    job.id,
                    attempt=int(job.attempt or 0),
                    next_delay_sec=int(delay),
                    error=f"{type(e).__name__}: {e}",
                )
                biz.warn(
                    "任务失败（已回退重试）：详情见字段。建议：查看异常堆栈定位具体错误点。",
                    job_id=str(job.id),
                    kind=str(job.kind),
                    source=str(job.source),
                    error=str(e),
                    next_delay_sec=int(delay),
                    run_id=run_id,
                    exc_info=True,
                )

            await _try_finalize_run_snapshot(pool, run_id=run_id)

        if stop_reason == "unknown":
            if processed >= max_jobs:
                stop_reason = "budget_jobs"
            elif (asyncio.get_event_loop().time() - start_ts) >= max_seconds:
                stop_reason = "budget_time"
            else:
                stop_reason = "stopped"

        duration_s = round(asyncio.get_event_loop().time() - start_ts, 3)
        biz.ok(
            "计划立即执行结束(PR2)",
            run_id=run_id,
            planned=planned,
            processed=processed,
            failed=failed,
            duration_s=duration_s,
            stop_reason=stop_reason,
        )

        # processed 只是这里亲手跑完的作业数：其余作业可能被后台 worker 领走、还在跑，结果要看 run 本身
        progress = await _final_run_progress(pool, run_id=run_id)

        return {
            "ok": True,
            "plan_id": str(plan_id),
            "run_id": run_id,
            "planned": planned,
            "processed": processed,
            "failed": failed,
            "max_jobs": max_jobs,
            "max_seconds": max_seconds,
            "stop_reason": stop_reason,
            "duration_s": round(asyncio.get_event_loop().time() - start_ts, 3),
            # run_status 还是 running 时，剩下的作业有没有后台 worker 接着跑（没有的话要等采集服务运行）
            "workers_active": _queue_workers_active(app_state, cfg),
            **progress,
        }
