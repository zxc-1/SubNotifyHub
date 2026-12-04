from __future__ import annotations

import asyncio
import inspect
from typing import Any

from core.env_utils import env_str
from core.suppress import suppress
from core.task_registry import create_task_logged
from crawler.db.sqlite import SQLitePool
from crawler.pipeline.run_job import next_backoff_sec, run_job
from crawler.queue.delivery import (
    cd2_pick_tasks_to_poll,
    mark_delivery_failed,
    pick_one_delivery_task,
    pick_tasks_to_poll,
)
from crawler.queue.jobs import mark_done, mark_failed, mark_heartbeat, pick_one_job
from crawler.runs.store import try_finalize_run
from crawler.service_runtime import (
    CrawlerLoopRuntime,
    DeliveryLoopContext,
    build_job_result_summary,
)
from integrations.cd2_client import Cd2Client
from services.dedup.factory import get_cloud115_client


async def _try_reload_worker_runtime(
    ctx: dict[str, Any],
    *,
    poll_interval_ms: int,
    logger: Any,
) -> CrawlerLoopRuntime:
    from crawler import loop_sleep_flow

    return await loop_sleep_flow.try_reload_worker_runtime(ctx, poll_interval_ms=poll_interval_ms, logger=logger)


async def _heartbeat_loop(
    *,
    stop_event: asyncio.Event,
    pool: SQLitePool,
    job_id: str,
    interval_s: int,
) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.sleep(max(3, interval_s))
            await mark_heartbeat(pool, job_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            continue


def _create_heartbeat_task(
    *,
    stop_event: asyncio.Event,
    pool: SQLitePool,
    job: Any,
    ctx: dict[str, Any],
    logger: Any,
) -> asyncio.Task | None:
    hb_interval = int(ctx.get("heartbeat_interval_s") or 20)
    if hb_interval <= 0:
        return None
    return create_task_logged(
        _heartbeat_loop(
            stop_event=stop_event,
            pool=pool,
            job_id=str(job.id),
            interval_s=hb_interval,
        ),
        name="crawler_heartbeat",
        log=logger,
    )


async def _await_heartbeat_task(task: asyncio.Task | None, *, logger: Any) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        suppress(site="crawler/service:heartbeat_task_await", exc=exc, logger=logger, fallback=None)


async def _try_finalize_job_run(pool: SQLitePool, *, job: Any, logger: Any) -> None:
    if not getattr(job, "run_id", ""):
        return
    try:
        await try_finalize_run(pool, run_id=str(job.run_id))
    except Exception as exc:
        logger.warn(
            "⚠️ Run 汇总更新失败：不影响采集结果，但会影响运行记录展示。",
            run_id=str(job.run_id),
            job_id=str(job.id),
            exc=exc,
        )


async def _execute_worker_job(
    *,
    pool: SQLitePool,
    job: Any,
    queue: str,
    ctx: dict[str, Any],
    stop_event: asyncio.Event,
    logger: Any,
) -> Any:
    hb_task = _create_heartbeat_task(stop_event=stop_event, pool=pool, job=job, ctx=ctx, logger=logger)
    try:
        with logger.entry(
            domain="NSFW",
            action=f"任务执行/{queue}",
            任务ID=job.id,
            来源=job.source,
            队列=queue,
            类型=job.kind,
        ):
            logger.step(
                "开始处理 NSFW 任务（发现/详情解析/入库）",
                来源=job.source,
                队列=queue,
                类型=job.kind,
            )
            result = await run_job(pool, job, ctx)
            await mark_done(pool, job.id, result)
            await _try_finalize_job_run(pool, job=job, logger=logger)
            return result
    finally:
        await _await_heartbeat_task(hb_task, logger=logger)


def _log_worker_result(*, job: Any, queue: str, result: Any, logger: Any) -> None:
    summary = build_job_result_summary(result)
    if summary.skipped:
        logger.warn(
            "⚠️ NSFW 任务已跳过：未执行采集（通常是源未启用或插件缺失）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            任务ID=job.id,
            来源=job.source,
            队列=queue,
            原因=summary.reason,
            建议="检查 CRAWLER_SOURCES 是否包含该源，以及 plugins 是否加载成功。",
        )
        return
    logger.ok(
        "✅ NSFW 任务执行完成",
        任务ID=job.id,
        来源=job.source,
        队列=queue,
        候选数=summary.candidates,
        入库数=summary.saved,
        详情任务数=summary.detail_enqueued,
    )


async def _handle_worker_failure(
    *,
    pool: SQLitePool,
    queue: str,
    job: Any,
    error: Exception,
    logger: Any,
) -> None:
    if not job:
        logger.warn(
            "⚠️ Worker 循环异常：执行过程中发生未捕获错误（已忽略，将继续轮询）。",
            队列=queue,
            建议="通常不影响服务，将继续轮询任务；若频繁出现请查看上一条异常栈定位原因。",
            exc=error,
        )
        return
    delay = next_backoff_sec(job.attempt + 1)
    await mark_failed(pool, job.id, attempt=job.attempt, next_delay_sec=delay, error=str(error))
    await _try_finalize_job_run(pool, job=job, logger=logger)
    logger.warn(
        "⚠️ NSFW 任务执行失败：已记录失败并将按退避策略自动重试。",
        任务ID=job.id,
        来源=job.source,
        队列=queue,
        下次重试秒=delay,
        建议="可在 NSFW UI 的任务列表里查看失败原因，并手动点击“重试失败任务”。",
        exc=error,
    )


async def run_worker_loop(
    *,
    stop_event: asyncio.Event,
    worker_id: str,
    pool: SQLitePool,
    queue: str,
    ctx: dict[str, Any],
    poll_interval_ms: int,
    logger: Any,
) -> None:
    loop_ctx = _build_delivery_loop_context(
        loop_name=f"worker:{queue}",
        pool=pool,
        ctx=ctx,
        logger=logger,
        stop_event=stop_event,
        poll_interval_ms=poll_interval_ms,
        worker_id=worker_id,
    )
    try:
        while not loop_ctx.stop_event.is_set():
            job = None
            try:
                runtime = await _reload_worker_loop_context(loop_ctx)
                if not runtime.enabled:
                    await asyncio.sleep(1.0)
                    continue
                job = await pick_one_job(loop_ctx.pool, queue, loop_ctx.worker_id)
                if not job:
                    await _sleep_for_loop(loop_ctx, minimum_sec=0.1)
                    continue
                result = await _execute_worker_job(
                    pool=loop_ctx.pool,
                    job=job,
                    queue=queue,
                    ctx=loop_ctx.ctx,
                    stop_event=loop_ctx.stop_event,
                    logger=loop_ctx.logger,
                )
                _log_worker_result(job=job, queue=queue, result=result, logger=loop_ctx.logger)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await _handle_worker_failure(pool=loop_ctx.pool, queue=queue, job=job, error=exc, logger=loop_ctx.logger)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        suppress(site="crawler/service:worker_loop", exc=exc, logger=loop_ctx.logger, fallback=None)


async def _load_optional_cfg(
    *,
    site: str,
    enabled_attr: str,
    poll_interval_ms: int,
    logger: Any,
    default_enabled: bool,
) -> tuple[Any | None, int, bool]:
    from crawler import loop_sleep_flow

    return await loop_sleep_flow.load_optional_cfg(
        site=site,
        enabled_attr=enabled_attr,
        poll_interval_ms=poll_interval_ms,
        logger=logger,
        default_enabled=default_enabled,
    )


def _build_delivery_loop_context(
    *,
    loop_name: str,
    pool: SQLitePool,
    ctx: dict[str, Any],
    logger: Any,
    stop_event: asyncio.Event,
    poll_interval_ms: int,
    worker_id: str,
) -> DeliveryLoopContext:
    runtime = CrawlerLoopRuntime(enabled=True, poll_interval_ms=poll_interval_ms)
    return DeliveryLoopContext(
        loop_name=loop_name,
        pool=pool,
        ctx=ctx,
        logger=logger,
        stop_event=stop_event,
        poll_interval_ms=poll_interval_ms,
        worker_id=worker_id,
        runtime=runtime,
    )


async def _reload_worker_loop_context(loop_ctx: DeliveryLoopContext) -> CrawlerLoopRuntime:
    from crawler import loop_sleep_flow

    return await loop_sleep_flow.reload_worker_loop_context(loop_ctx=loop_ctx, try_reload_worker_runtime=_try_reload_worker_runtime)


async def _load_optional_cfg_for_context(
    loop_ctx: DeliveryLoopContext,
    *,
    site: str,
    enabled_attr: str,
    default_enabled: bool,
) -> tuple[Any | None, bool]:
    from crawler import loop_sleep_flow

    return await loop_sleep_flow.load_optional_cfg_for_context(
        loop_ctx=loop_ctx,
        site=site,
        enabled_attr=enabled_attr,
        default_enabled=default_enabled,
        load_optional_cfg=_load_optional_cfg,
        runtime_cls=CrawlerLoopRuntime,
    )


async def _sleep_for_loop(loop_ctx: DeliveryLoopContext, *, minimum_sec: float) -> None:
    from crawler import loop_sleep_flow

    await loop_sleep_flow.sleep_for_loop(loop_ctx=loop_ctx, minimum_sec=minimum_sec)


async def _resolve_115_path_id(*, client: Any, save_path: str, fallback_id: int | None, logger: Any) -> int | None:
    from crawler import loop_submit_flow

    return await loop_submit_flow.resolve_115_path_id(client=client, save_path=save_path, fallback_id=fallback_id, logger=logger)


async def _submit_115_delivery(
    *,
    pool: SQLitePool,
    task: dict[str, Any],
    cfg: Any,
    fallback_path_id: int | None,
    logger: Any,
) -> None:
    from crawler import loop_submit_flow

    return await loop_submit_flow.submit_115_delivery(
        pool=pool,
        task=task,
        cfg=cfg,
        fallback_path_id=fallback_path_id,
        logger=logger,
    )


async def run_deliver_115_loop(
    *,
    stop_event: asyncio.Event,
    worker_id: str,
    pool: SQLitePool,
    poll_interval_ms: int,
    logger: Any,
) -> None:
    env_path_id = env_str("CRAWLER_OFFLINE_WP_PATH_ID", "").strip()
    fallback_path_id = int(env_path_id) if env_path_id.isdigit() else None
    loop_ctx = _build_delivery_loop_context(
        loop_name="deliver:115",
        pool=pool,
        ctx={},
        logger=logger,
        stop_event=stop_event,
        poll_interval_ms=poll_interval_ms,
        worker_id=worker_id,
    )
    while not loop_ctx.stop_event.is_set():
        task = None
        try:
            cfg, enabled = await _load_optional_cfg_for_context(
                loop_ctx,
                site="crawler/service:reload_config(deliver115)",
                enabled_attr="deliver_115_enabled",
                default_enabled=True,
            )
            if not enabled:
                await asyncio.sleep(1.0)
                continue
            task = await pick_one_delivery_task(loop_ctx.pool, deliver_to="115", owner=loop_ctx.worker_id)
            if not task:
                await _sleep_for_loop(loop_ctx, minimum_sec=0.3)
                continue
            await _submit_115_delivery(
                pool=loop_ctx.pool,
                task=task,
                cfg=cfg,
                fallback_path_id=fallback_path_id,
                logger=loop_ctx.logger,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if task:
                delay = next_backoff_sec(int(task.get("attempt") or 0) + 1)
                await mark_delivery_failed(loop_ctx.pool, task, error=str(exc), next_run_after_sec=delay)
            loop_ctx.logger.warn(
                "⚠️ 115 离线提交失败：已记录失败并将自动重试。",
                投递任务ID=str(task.get("id")) if task else "",
                下次重试秒=delay if task else "",
                建议="请检查 CLOUD115_COOKIE 是否有效、115 是否可访问；也可在投递任务列表里手动重试。",
                exc=exc,
            )


async def _submit_cd2_delivery(*, pool: SQLitePool, task: dict[str, Any], cfg: Any, logger: Any) -> None:
    from crawler import loop_submit_flow

    return await loop_submit_flow.submit_cd2_delivery(pool=pool, task=task, cfg=cfg, logger=logger)


async def run_deliver_cd2_loop(
    *,
    stop_event: asyncio.Event,
    worker_id: str,
    pool: SQLitePool,
    poll_interval_ms: int,
    logger: Any,
) -> None:
    loop_ctx = _build_delivery_loop_context(
        loop_name="deliver:cd2",
        pool=pool,
        ctx={},
        logger=logger,
        stop_event=stop_event,
        poll_interval_ms=poll_interval_ms,
        worker_id=worker_id,
    )
    while not loop_ctx.stop_event.is_set():
        task = None
        try:
            cfg, enabled = await _load_optional_cfg_for_context(
                loop_ctx,
                site="crawler/service:reload_config(delivercd2)",
                enabled_attr="deliver_cd2_enabled",
                default_enabled=False,
            )
            if not enabled:
                await asyncio.sleep(1.0)
                continue
            task = await pick_one_delivery_task(loop_ctx.pool, deliver_to="cd2", owner=loop_ctx.worker_id)
            if not task:
                await _sleep_for_loop(loop_ctx, minimum_sec=0.3)
                continue
            await _submit_cd2_delivery(pool=loop_ctx.pool, task=task, cfg=cfg, logger=loop_ctx.logger)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if task:
                delay = next_backoff_sec(int(task.get("attempt") or 0) + 1)
                await mark_delivery_failed(loop_ctx.pool, task, error=str(exc), next_run_after_sec=delay)
            loop_ctx.logger.warn(
                "⚠️ CD2 投递失败：已记录失败并将自动重试。",
                投递任务ID=str(task.get("id")) if task else "",
                下次重试秒=delay if task else "",
                建议="请检查 CD2 Bridge 服务是否在线、网络是否可达；也可在投递任务列表里手动重试。",
                exc=exc,
            )


async def _fetch_item_title(*, pool: SQLitePool, item_id: object, label: str, logger: Any) -> str:
    from crawler import loop_terminal_flow

    return await loop_terminal_flow.fetch_item_title(pool=pool, item_id=item_id, label=label, logger=logger)


def _build_cd2_client(cfg: Any) -> Cd2Client:
    from crawler import loop_submit_flow

    return loop_submit_flow.build_cd2_client(cfg)


async def _handle_cd2_terminal_status(
    *,
    pool: SQLitePool,
    cfg: Any,
    task: dict[str, Any],
    remote_task_id: str,
    remote_status: str,
    progress: int | None,
    error_text: str,
    logger: Any,
) -> None:
    from crawler import loop_terminal_flow

    return await loop_terminal_flow.handle_cd2_terminal_status(
        pool=pool,
        cfg=cfg,
        task=task,
        remote_task_id=remote_task_id,
        remote_status=remote_status,
        progress=progress,
        error_text=error_text,
        logger=logger,
    )


async def _poll_one_cd2_task(*, pool: SQLitePool, cfg: Any, cli: Cd2Client, task: dict[str, Any], logger: Any) -> None:
    from crawler import loop_terminal_flow

    return await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=cfg, cli=cli, task=task, logger=logger)


async def _connect_cd2_for_batch(cli: Any, *, pool: SQLitePool, due: list[dict[str, Any]], logger: Any) -> bool:
    """Connect (log in) once per poll round; on failure back off the whole batch and report False."""

    from crawler import loop_terminal_flow

    try:
        await cli.aconnect()
    except Exception as exc:
        await loop_terminal_flow.backoff_cd2_batch(pool=pool, tasks=due, exc=exc, logger=logger)
        return False
    return True


async def _close_client_best_effort(client: Any) -> None:
    if client is None:
        return
    for name in ("aclose", "close"):
        close = getattr(client, name, None)
        if not callable(close):
            continue
        try:
            result = close()
            if inspect.isawaitable(result):
                await result
        except Exception:
            return
        return


async def run_cd2_poll_loop(
    *,
    stop_event: asyncio.Event,
    pool: SQLitePool,
    poll_interval_ms: int,
    logger: Any,
) -> None:
    loop_ctx = _build_delivery_loop_context(
        loop_name="poll:cd2",
        pool=pool,
        ctx={},
        logger=logger,
        stop_event=stop_event,
        poll_interval_ms=poll_interval_ms,
        worker_id="",
    )
    while not loop_ctx.stop_event.is_set():
        try:
            cfg, enabled = await _load_optional_cfg_for_context(
                loop_ctx,
                site="crawler/service:reload_config(cd2_poll)",
                enabled_attr="deliver_cd2_enabled",
                default_enabled=False,
            )
            if not enabled:
                await asyncio.sleep(1.0)
                continue
            due = await cd2_pick_tasks_to_poll(loop_ctx.pool, limit=50)
            if not due:
                await _sleep_for_loop(loop_ctx, minimum_sec=0.5)
                continue
            cli = _build_cd2_client(cfg)
            try:
                if not await _connect_cd2_for_batch(cli, pool=loop_ctx.pool, due=due, logger=loop_ctx.logger):
                    continue
                for task in due:
                    await _poll_one_cd2_task(pool=loop_ctx.pool, cfg=cfg, cli=cli, task=task, logger=loop_ctx.logger)
            finally:
                await _close_client_best_effort(cli)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            suppress(site="crawler/service:cd2_poll_loop", exc=exc, logger=loop_ctx.logger, fallback=None)
            await asyncio.sleep(1.0)


async def _find_115_task(
    *,
    client: Any,
    task_id: str,
    btih: str,
    attempts: int,
    pool: SQLitePool,
) -> dict[str, Any] | None:
    from crawler import loop_terminal_flow

    return await loop_terminal_flow.find_115_task(client=client, task_id=task_id, btih=btih, attempts=attempts, pool=pool)


async def _handle_115_missing_task(
    *,
    pool: SQLitePool,
    cfg: Any,
    task: dict[str, Any],
    btih: str,
    attempts: int,
    logger: Any,
) -> None:
    from crawler import loop_terminal_flow

    return await loop_terminal_flow.handle_115_missing_task(pool=pool, cfg=cfg, task=task, btih=btih, attempts=attempts, logger=logger)


async def _handle_115_terminal_status(
    *,
    pool: SQLitePool,
    cfg: Any,
    task: dict[str, Any],
    btih: str,
    remote_status: str,
    progress: int | None,
    error_text: str,
    logger: Any,
) -> None:
    from crawler import loop_terminal_flow

    return await loop_terminal_flow.handle_115_terminal_status(
        pool=pool,
        cfg=cfg,
        task=task,
        btih=btih,
        remote_status=remote_status,
        progress=progress,
        error_text=error_text,
        logger=logger,
    )


async def _poll_one_115_task(*, pool: SQLitePool, cfg: Any, client: Any, task: dict[str, Any], logger: Any) -> None:
    from crawler import loop_terminal_flow

    return await loop_terminal_flow.poll_one_115_task(pool=pool, cfg=cfg, client=client, task=task, logger=logger)


async def run_115_poll_loop(
    *,
    stop_event: asyncio.Event,
    pool: SQLitePool,
    poll_interval_ms: int,
    logger: Any,
) -> None:
    loop_ctx = _build_delivery_loop_context(
        loop_name="poll:115",
        pool=pool,
        ctx={},
        logger=logger,
        stop_event=stop_event,
        poll_interval_ms=poll_interval_ms,
        worker_id="",
    )
    while not loop_ctx.stop_event.is_set():
        try:
            cfg, enabled = await _load_optional_cfg_for_context(
                loop_ctx,
                site="crawler/service:reload_config(115_poll)",
                enabled_attr="deliver_115_enabled",
                default_enabled=True,
            )
            if not enabled:
                await asyncio.sleep(1.0)
                continue
            client = get_cloud115_client()
            if client is None:
                await asyncio.sleep(1.0)
                continue
            due = await pick_tasks_to_poll(loop_ctx.pool, deliver_to="115", limit=50)
            if not due:
                await _sleep_for_loop(loop_ctx, minimum_sec=0.5)
                continue
            for task in due:
                await _poll_one_115_task(pool=loop_ctx.pool, cfg=cfg, client=client, task=task, logger=loop_ctx.logger)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            suppress(site="crawler/service:115_poll_loop", exc=exc, logger=loop_ctx.logger, fallback=None)
            await asyncio.sleep(1.0)
