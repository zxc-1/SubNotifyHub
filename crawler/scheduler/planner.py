from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from core.logging import get_biz_logger, get_trace_id
from core.suppress import suppress
from crawler.config import CrawlerConfig, load_crawler_config
from crawler.db.sqlite import SQLitePool
from crawler.plans.store import _norm_keywords, list_enabled_cron_plans
from crawler.runs.store import create_run, has_running_run
from crawler.scheduler.cron import next_run_after

biz = get_biz_logger(__name__)


def _dedup_key(queue: str, source: str, kind: str, params: dict[str, Any]) -> str:
    payload = json.dumps({"q": queue, "s": source, "k": kind, "p": params}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


async def _insert_job(pool: SQLitePool, *, queue: str, source: str, kind: str, params: dict[str, Any]) -> None:
    dk = _dedup_key(queue, source, kind, params)
    job_id = uuid.uuid4()
    sql = """
    INSERT INTO crawler.crawler_jobs (id, queue, source, kind, params, dedup_key, status, run_after)
    VALUES ($1, $2, $3, $4, $5::jsonb, $6, 'pending', now())
    ON CONFLICT (dedup_key) DO UPDATE
    SET queue=EXCLUDED.queue,
        source=EXCLUDED.source,
        kind=EXCLUDED.kind,
        params=EXCLUDED.params,
        updated_at=now(),
        status=CASE WHEN crawler.crawler_jobs.status='done' THEN 'pending' ELSE crawler.crawler_jobs.status END,
        run_after=CASE WHEN crawler.crawler_jobs.status='done' THEN now() ELSE crawler.crawler_jobs.run_after END,
        attempt=CASE WHEN crawler.crawler_jobs.status='done' THEN 0 ELSE crawler.crawler_jobs.attempt END,
        last_error=CASE WHEN crawler.crawler_jobs.status='done' THEN NULL ELSE crawler.crawler_jobs.last_error END,
        progress_done=CASE WHEN crawler.crawler_jobs.status='done' THEN 0 ELSE crawler.crawler_jobs.progress_done END,
        progress_total=CASE WHEN crawler.crawler_jobs.status='done' THEN 0 ELSE crawler.crawler_jobs.progress_total END
    WHERE crawler.crawler_jobs.status != 'running'
    """
    await pool.execute(sql, job_id, queue, source, kind, params, dk)


async def planner_tick(pool: SQLitePool, cfg: CrawlerConfig) -> int:
    """Plan one round of discover jobs (idempotent).

    Returns the number of *attempted* insertions (dedup may ignore duplicates).
    """
    today = date.today()
    days = [today, today - timedelta(days=1)]
    attempted = 0

    for source in cfg.sources:
        if source == "t66y":
            # NOTE: current plugin expects `date`.
            for d in days:
                await _insert_job(pool, queue="http", source=source, kind="discover", params={"date": d.isoformat()})
                attempted += 1

        elif source == "sehuatang":
            # Plan based on enabled subscriptions first.
            # If there are no subscriptions yet, fallback to UI-configured sections.
            rows = await pool.fetchall(
                """
                SELECT DISTINCT
                    COALESCE(NULLIF(rule->>'section',''), '') AS section
                FROM crawler.crawler_subscriptions
                WHERE sub_type='rule' AND is_enabled=true AND rule->>'source'='sehuatang'
                """
            )
            pairs: list[str] = []
            for r in rows or []:
                sec = str((r or {}).get("section") or "").strip()
                pairs.append(sec)

            if not pairs and cfg.sehuatang_sections:
                pairs = [str(s) for s in (cfg.sehuatang_sections or ("",))]

            discover_mode = str(cfg.sehuatang_discover_mode or "stop_tid").strip() or "stop_tid"
            # normalize: expand empty section into default sections
            expanded: list[str] = []
            for sec in pairs:
                if sec:
                    expanded.append(sec)
                else:
                    for s in cfg.sehuatang_sections or ("",):
                        expanded.append(str(s))

            # de-dup expanded list
            uniq = sorted(set(expanded))

            if discover_mode == "by_date":
                for d in days:
                    for sec in uniq:
                        await _insert_job(
                            pool,
                            queue="http",
                            source=source,
                            kind="discover",
                            params={"discover_mode": "by_date", "date": d.isoformat(), "section": sec},
                        )
                        attempted += 1
            else:
                for sec in uniq:
                    await _insert_job(
                        pool,
                        queue="http",
                        source=source,
                        kind="discover",
                        params={"discover_mode": "stop_tid", "section": sec},
                    )
                    attempted += 1

        elif source == "x1080x":
            rows = await pool.fetchall(
                """
                SELECT DISTINCT
                    COALESCE(NULLIF(rule->>'section',''), '') AS section
                FROM crawler.crawler_subscriptions
                WHERE sub_type='rule' AND is_enabled=true AND rule->>'source'='x1080x'
                """
            )
            secs: list[str] = []
            for r in rows or []:
                sec = str((r or {}).get("section") or "").strip()
                if sec:
                    secs.append(sec)

            if not secs and cfg.x1080x_sections:
                secs = [str(s) for s in (cfg.x1080x_sections or ())]

            if not secs:
                secs = [""]

            for sec in sorted(set(secs)):
                await _insert_job(
                    pool,
                    queue="http",
                    source=source,
                    kind="discover",
                    params={"section": sec, "page_limit": int(cfg.x1080x_page_limit or 9)},
                )
                attempted += 1

    return attempted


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

    today = date.today()
    days = [today, today - timedelta(days=1)]
    attempted = 0

    with biz.group("采集计划/规划任务(PR2)", plan_id=plan_id, plan_name=plan_name, run_id=run_id):
        biz.step("解析计划来源与参数", sources=list(sources), discover_mode=discover_mode, page_limit=page_limit)

        for source in sources:
            src = str(source or "").strip()
            if not src:
                continue

            if src == "t66y":
                for d in days:
                    await _insert_job_for_run(
                        pool,
                        queue="http",
                        source=src,
                        kind="discover",
                        params={"date": d.isoformat(), "keywords": keywords},
                        plan_id=plan_id,
                        run_id=run_id,
                        plan_name_snapshot=plan_name,
                    )
                    attempted += 1

            elif src == "sehuatang":
                secs = sections_by_source.get("sehuatang") or []
                if not isinstance(secs, list):
                    secs = []
                secs = [str(x).strip() for x in secs if str(x).strip()]
                if not secs:
                    biz.warn(
                        "⚠️ 计划未配置 sehuatang 版块：将使用默认版块列表继续规划。建议：在“采集计划”里选择你真正需要的版块。",
                        默认版块数=len(_DEFAULT_SEHUATANG_SECTIONS),
                    )
                    secs = list(_DEFAULT_SEHUATANG_SECTIONS)

                if discover_mode == "by_date":
                    for d in days:
                        for sec in secs:
                            await _insert_job_for_run(
                                pool,
                                queue="http",
                                source=src,
                                kind="discover",
                                params={
                                    "discover_mode": "by_date",
                                    "date": d.isoformat(),
                                    "section": sec,
                                    "page_limit": page_limit,
                                    "keywords": keywords,
                                },
                                plan_id=plan_id,
                                run_id=run_id,
                                plan_name_snapshot=plan_name,
                            )
                            attempted += 1
                else:
                    for sec in secs:
                        await _insert_job_for_run(
                            pool,
                            queue="http",
                            source=src,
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

            elif src == "x1080x":
                secs = sections_by_source.get("x1080x") or []
                if not isinstance(secs, list):
                    secs = []
                secs = [str(x).strip() for x in secs if str(x).strip()]
                if not secs:
                    secs = [""]

                for sec in secs:
                    await _insert_job_for_run(
                        pool,
                        queue="http",
                        source=src,
                        kind="discover",
                        params={"section": sec, "page_limit": page_limit, "keywords": keywords},
                        plan_id=plan_id,
                        run_id=run_id,
                        plan_name_snapshot=plan_name,
                    )
                    attempted += 1

            else:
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

    async def _sleep(sec: float) -> None:
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=max(1.0, sec))
        except asyncio.TimeoutError:
            return

    async def _tick(cur: CrawlerConfig, *, trigger: str = "cron", force_all: bool = False) -> None:
        from crawler.runs.store import try_finalize_run

        with biz.entry(domain="NSFW", action="任务规划(PR2)", 触发=trigger, planner_enabled=bool(getattr(cur, "planner_enabled", True))):
            if not getattr(cur, "planner_enabled", True):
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
                pid = str(plan.get("id") or "").strip()
                if not pid:
                    continue
                cron_expr = str(plan.get("cron_expr") or "").strip()
                if not cron_expr:
                    continue

                # Avoid overlapping runs.
                if await has_running_run(pool, plan_id=pid):
                    biz.info("⏭️ 跳过：该计划已有运行中的 Run", plan_id=pid, plan_name=str(plan.get("name") or ""))
                    continue

                # Parse last_run_at (best-effort).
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
                    continue

                due = force_all or (nxt <= now)
                if not due:
                    continue

                # Create a new run record (dedup by plan_id+scheduled_for).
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
                    continue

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
                    # Planning failure should be visible; do not silently swallow.
                    biz.fail(
                        "❌ 计划任务规划失败：该 Run 已创建但未能成功规划任务。建议：查看异常栈定位是哪一步插入/参数构造失败。",
                        plan_id=pid,
                        plan_name=str(plan.get("name") or ""),
                        run_id=run_id,
                        exc=e,
                    )
                    # Keep the run as running; workers might still execute already planned jobs.

                # Finalize immediately for empty runs, otherwise this updates a first summary snapshot.
                try:
                    await try_finalize_run(pool, run_id=run_id)
                except Exception as e:
                    biz.warn(
                        "⚠️ Run 汇总更新失败：不影响采集执行，但会影响运行记录展示。建议：检查 crawler_runs/crawler_jobs 表结构与权限。",
                        run_id=run_id,
                        exc=e,
                    )

    # Initial hot-reload (best-effort)
    try:
        cfg = load_crawler_config()
    except Exception as e:
        suppress(site="crawler/planner:reload_config(start)", exc=e, logger=biz, fallback=None)

    # Optional: run on start
    if getattr(cfg, "planner_run_on_start", False):
        await _tick(cfg, trigger="startup", force_all=True)

    # Main loop: check due plans periodically.
    while not stop_event.is_set():
        try:
            cfg = load_crawler_config()
        except Exception as e:
            suppress(site="crawler/planner:reload_config(loop)", exc=e, logger=biz, fallback=None)

        # allow disabling planner without killing crawler
        if not getattr(cfg, "planner_enabled", True) or not getattr(cfg, "enabled", True):
            await _sleep(2.0)
            continue

        # Tick (plans may be due)
        await _tick(cfg, trigger="cron", force_all=False)

        # Sleep a short period; cron precision is minute-level, so 30s is enough.
        await _sleep(30.0)
