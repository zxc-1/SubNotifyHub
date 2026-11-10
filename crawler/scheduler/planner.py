from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger, get_trace_id
from core.suppress import suppress
from crawler.config import CrawlerConfig, load_crawler_config
from crawler.db.sqlite import SQLitePool
from crawler.plans.store import _norm_keywords, list_enabled_cron_plans
from crawler.runs.store import create_run, has_running_run, run_creation_lock
from crawler.scheduler.cron import next_run_after

biz = get_biz_logger(__name__)


def _planner_days() -> list[date]:
    today = date.today()
    return [today, today - timedelta(days=1)]


# =====================
# Step2 PR2: plan-based planner (runs)
# =====================

_DEFAULT_SEHUATANG_SECTIONS = [
    "国产原创",
    "亚洲无码原创",
    "亚洲有码原创",
    "高清中文字幕",
    "素人有码系列",
    "4K原版",
    "VR视频区",
    "欧美无码",
]


def _dedup_key_run(queue: str, source: str, kind: str, params: dict[str, Any], *, run_id: str) -> str:
    payload = json.dumps(
        {"q": queue, "s": source, "k": kind, "p": params, "r": str(run_id or "")},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


async def _insert_job_for_run(
    pool: SQLitePool,
    *,
    queue: str,
    source: str,
    kind: str,
    params: dict[str, Any],
    plan_id: str,
    run_id: str,
    plan_name_snapshot: str,
) -> None:
    dk = _dedup_key_run(queue, source, kind, params, run_id=run_id)
    job_id = uuid.uuid4()
    await pool.execute(
        """
        INSERT INTO crawler.crawler_jobs (
          id, queue, source, kind, params, dedup_key, status, run_after,
          plan_id, run_id, plan_name_snapshot
        )
        VALUES (
          $1::uuid, $2::text, $3::text, $4::text, $5::jsonb, $6::text, 'pending', now(),
          $7::uuid, $8::uuid, $9::text
        )
        ON CONFLICT (dedup_key) DO NOTHING
        """,
        job_id,
        queue,
        source,
        kind,
        params,
        dk,
        plan_id,
        run_id,
        (plan_name_snapshot or "")[:200],
    )


def _normalize_source_sections(raw_value: Any, *, fallback: list[str] | None = None) -> list[str]:
    if not isinstance(raw_value, list):
        raw_value = []
    sections = [str(item).strip() for item in raw_value if str(item).strip()]
    return sections or list(fallback or [])


async def _plan_tick_t66y(
    pool: SQLitePool,
    *,
    source: str,
    days: list[date],
    sections_by_source: dict[str, Any],
    keywords: list[str],
    plan_id: str,
    run_id: str,
    plan_name: str,
) -> int:
    attempted = 0
    sections = _normalize_source_sections(sections_by_source.get("t66y"), fallback=[""])
    for current_day in days:
        for sec in sections:
            await _insert_job_for_run(
                pool,
                queue="http",
                source=source,
                kind="discover",
                params={"date": current_day.isoformat(), "section": sec, "keywords": keywords},
                plan_id=plan_id,
                run_id=run_id,
                plan_name_snapshot=plan_name,
            )
            attempted += 1
    return attempted


async def _plan_tick_sehuatang(
    pool: SQLitePool,
    *,
    source: str,
    days: list[date],
    sections_by_source: dict[str, Any],
    keywords: list[str],
    discover_mode: str,
    page_limit: int,
    plan_id: str,
    run_id: str,
    plan_name: str,
) -> int:
    sections = _normalize_source_sections(sections_by_source.get("sehuatang"))
    if not sections:
        biz.warn(
            "⚠️ 计划未配置 sehuatang 版块：将使用默认版块列表继续规划。建议：在“采集计划”里选择你真正需要的版块。",
            默认版块数=len(_DEFAULT_SEHUATANG_SECTIONS),
        )
        sections = list(_DEFAULT_SEHUATANG_SECTIONS)

    attempted = 0
    if discover_mode == "by_date":
        for current_day in days:
            for sec in sections:
                await _insert_job_for_run(
                    pool,
                    queue="http",
                    source=source,
                    kind="discover",
                    params={
                        "discover_mode": "by_date",
                        "date": current_day.isoformat(),
                        "section": sec,
                        "page_limit": page_limit,
                        "keywords": keywords,
                    },
                    plan_id=plan_id,
                    run_id=run_id,
                    plan_name_snapshot=plan_name,
                )
                attempted += 1
        return attempted

    for sec in sections:
        await _insert_job_for_run(
            pool,
            queue="http",
            source=source,
            kind="discover",
            params={
                "discover_mode": "stop_tid",
                "section": sec,
                "page_limit": page_limit,
                "keywords": keywords,
            },
            plan_id=plan_id,
            run_id=run_id,
            plan_name_snapshot=plan_name,
        )
        attempted += 1
    return attempted


async def _plan_tick_x1080x(
    pool: SQLitePool,
    *,
    source: str,
    sections_by_source: dict[str, Any],
    keywords: list[str],
    page_limit: int,
    plan_id: str,
    run_id: str,
    plan_name: str,
) -> int:
    attempted = 0
    sections = _normalize_source_sections(sections_by_source.get("x1080x"), fallback=[""])
    for sec in sections:
        await _insert_job_for_run(
            pool,
            queue="http",
            source=source,
            kind="discover",
            params={"section": sec, "page_limit": page_limit, "keywords": keywords},
            plan_id=plan_id,
            run_id=run_id,
            plan_name_snapshot=plan_name,
        )
        attempted += 1
    return attempted


async def _planner_sleep(stop_event: asyncio.Event, sec: float) -> None:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=max(1.0, sec))
    except asyncio.TimeoutError:
        return


def _plan_last_run_after(plan: dict[str, Any], *, now: datetime) -> tuple[str, str, datetime]:
    pid = str(plan.get("id") or "").strip()
    cron_expr = str(plan.get("cron_expr") or "").strip()
    after = now - timedelta(days=365)
    last_s = plan.get("last_run_at")
    if isinstance(last_s, str) and last_s.strip():
        try:
            after = datetime.fromisoformat(last_s.replace("Z", "+00:00"))
        except Exception as e:
            biz.warn(
                "⚠️ 解析计划 last_run_at 失败：将按一年前作为基准继续计算 cron。建议：检查 DB 字段格式或清理异常值。",
                plan_id=pid,
                last_run_at=last_s,
                exc=e,
            )
    return pid, cron_expr, after


async def _finalize_planner_run(pool: SQLitePool, run_id: str) -> None:
    from crawler.runs.store import try_finalize_run

    try:
        await try_finalize_run(pool, run_id=run_id)
    except Exception as e:
        biz.warn(
            "⚠️ Run 汇总更新失败：不影响采集执行，但会影响运行记录展示。建议：检查 crawler_runs/crawler_jobs 表结构与权限。",
            run_id=run_id,
            exc=e,
        )


async def _skip_running_plan(pool: SQLitePool, *, plan: dict[str, Any], pid: str) -> bool:
    if not await has_running_run(pool, plan_id=pid):
        return False
    biz.info("⏭️ 跳过：该计划已有运行中的 Run", plan_id=pid, plan_name=str(plan.get("name") or ""))
    return True


async def _process_due_plan(
    pool: SQLitePool,
    *,
    plan: dict[str, Any],
    now: datetime,
    trigger: str,
    force_all: bool,
) -> None:
    pid, cron_expr, after = _plan_last_run_after(plan, now=now)
    if not pid or not cron_expr:
        return
    if await _skip_running_plan(pool, plan=plan, pid=pid):
        return

    try:
        nxt = next_run_after(cron_expr, after=after)
    except Exception as e:
        biz.fail(
            "❌ 计划 cron 表达式无效：已跳过该计划的自动运行。建议：修正 plan.cron_expr（5 段 cron）或先禁用该计划。",
            plan_id=pid,
            plan_name=str(plan.get("name") or ""),
            cron_expr=cron_expr,
            exc=e,
        )
        return

    if not (force_all or (nxt <= now)):
        return

    # 和「立即运行」共用建 run 的锁，锁里再查一次：等锁期间那边可能刚建好 run
    async with run_creation_lock():
        if await _skip_running_plan(pool, plan=plan, pid=pid):
            return
        run_id = await create_run(
            pool,
            plan=plan,
            trigger=trigger,
            scheduled_for=(nxt if trigger == "cron" else None),
            trace_id=get_trace_id() or "",
        )
    if not run_id:
        biz.info(
            "⏭️ 跳过：该计划在同一 scheduled_for 已存在 Run（去重命中）。",
            plan_id=pid,
            plan_name=str(plan.get("name") or ""),
            scheduled_for=nxt.isoformat() if hasattr(nxt, "isoformat") else str(nxt),
        )
        return

    biz.ok(
        "🚀 已创建 Run：开始为该计划规划任务",
        plan_id=pid,
        plan_name=str(plan.get("name") or ""),
        run_id=run_id,
        scheduled_for=nxt.isoformat() if hasattr(nxt, "isoformat") else str(nxt),
    )
    try:
        await plan_tick(pool, plan=plan, run_id=run_id)
    except Exception as e:
        biz.fail(
            "❌ 计划任务规划失败：该 Run 已创建但未能成功规划任务。建议：查看异常栈定位是哪一步插入/参数构造失败。",
            plan_id=pid,
            plan_name=str(plan.get("name") or ""),
            run_id=run_id,
            exc=e,
        )
    await _finalize_planner_run(pool, run_id)


async def plan_tick(pool: SQLitePool, *, plan: dict[str, Any], run_id: str) -> int:
    """Plan discover jobs for a given plan+run (idempotent within a run)."""

    plan_id = str(plan.get("id") or "").strip()
    if not plan_id:
        raise ValueError("plan.id is required")
    plan_name = str(plan.get("name") or "").strip() or "未命名计划"
    sources = plan.get("sources") or []
    if not isinstance(sources, list):
        sources = []
    sections_by_source = plan.get("sections") or {}
    if not isinstance(sections_by_source, dict):
        sections_by_source = {}
    keywords = _norm_keywords(plan.get("keywords"))

    discover_mode = str(plan.get("discover_mode") or "stop_tid").strip() or "stop_tid"
    page_limit = int(plan.get("page_limit") or 9)

    days = _planner_days()
    attempted = 0

    with biz.group("采集计划/规划任务(PR2)", plan_id=plan_id, plan_name=plan_name, run_id=run_id):
        biz.step("解析计划来源与参数", sources=list(sources), discover_mode=discover_mode, page_limit=page_limit)

        for source in sources:
            src = str(source or "").strip()
            if not src:
                continue

            if src == "t66y":
                attempted += await _plan_tick_t66y(
                    pool,
                    source=src,
                    days=days,
                    sections_by_source=sections_by_source,
                    keywords=keywords,
                    plan_id=plan_id,
                    run_id=run_id,
                    plan_name=plan_name,
                )
                continue
            if src == "sehuatang":
                attempted += await _plan_tick_sehuatang(
                    pool,
                    source=src,
                    days=days,
                    sections_by_source=sections_by_source,
                    keywords=keywords,
                    discover_mode=discover_mode,
                    page_limit=page_limit,
                    plan_id=plan_id,
                    run_id=run_id,
                    plan_name=plan_name,
                )
                continue
            if src == "x1080x":
                attempted += await _plan_tick_x1080x(
                    pool,
                    source=src,
                    sections_by_source=sections_by_source,
                    keywords=keywords,
                    page_limit=page_limit,
                    plan_id=plan_id,
                    run_id=run_id,
                    plan_name=plan_name,
                )
                continue

            biz.warn(
                "⚠️ 未识别的采集源：已跳过该源的任务规划。建议：检查 sources 是否拼写正确，或等待插件支持。",
                source=src,
            )

        biz.ok("✅ 计划任务规划完成", attempted=attempted)
    return attempted


async def planner_loop(pool: SQLitePool, cfg: CrawlerConfig, ctx: dict[str, Any], *, stop_event: asyncio.Event) -> None:
    """Step2 PR2: plan-based cron scheduler.

    This loop no longer plans jobs based on global overrides.
    Instead, it:
    1) reads enabled+cron_enabled plans from DB
    2) creates a run record per plan when cron fires
    3) plans jobs tagged with (plan_id, run_id)

    Worker loops will execute jobs asynchronously.
    """

    async def _tick(cur: CrawlerConfig, *, trigger: str = "cron", force_all: bool = False) -> None:
        planner_enabled = parse_bool_flag(getattr(cur, "planner_enabled", True), default=True)
        with biz.entry(domain="NSFW", action="任务规划(PR2)", 触发=trigger, planner_enabled=planner_enabled):
            if not planner_enabled:
                biz.warn(
                    "⚠️ 已跳过本轮任务规划：Planner 已被禁用（enabled=false）。建议：如需定时采集请在配置中启用 planner_enabled。",
                    说明="你仍可以在 UI 里对单个计划点击“立即执行”。",
                )
                return

            plans = await list_enabled_cron_plans(pool)
            if not plans:
                biz.info("ℹ️ 当前没有启用 cron 的采集计划：本轮无需规划任务。")
                return

            now = datetime.now(tz=timezone.utc)
            biz.step("扫描计划并判断是否到点", 计划数=len(plans), now=now.isoformat())
            for plan in plans:
                await _process_due_plan(pool, plan=plan, now=now, trigger=trigger, force_all=force_all)

    # Initial hot-reload (best-effort)
    try:
        cfg = load_crawler_config()
    except Exception as e:
        suppress(site="crawler/planner:reload_config(start)", exc=e, logger=biz, fallback=None)

    # Optional: run on start
    if parse_bool_flag(getattr(cfg, "planner_run_on_start", False), default=False):
        await _tick(cfg, trigger="startup", force_all=True)

    # Main loop: check due plans periodically.
    while not stop_event.is_set():
        try:
            cfg = load_crawler_config()
        except Exception as e:
            suppress(site="crawler/planner:reload_config(loop)", exc=e, logger=biz, fallback=None)

        # allow disabling planner without killing crawler
        if not parse_bool_flag(getattr(cfg, "planner_enabled", True), default=True) or not parse_bool_flag(getattr(cfg, "enabled", True), default=True):
            await _planner_sleep(stop_event, 2.0)
            continue

        # Tick (plans may be due)
        await _tick(cfg, trigger="cron", force_all=False)

        # Sleep a short period; cron precision is minute-level, so 30s is enough.
        await _planner_sleep(stop_event, 30.0)
