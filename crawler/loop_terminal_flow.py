from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

from crawler.delivery_notify import try_notify_delivery
from crawler.queue.delivery import _delivery_meta, cd2_update_poll_result
from crawler.service_runtime import delivery_backoff_seconds, extract_115_task_items, hash_token_bytes, map_115_remote_status, parse_delivery_progress


async def fetch_item_title(*, pool: Any, item_id: object, label: str, logger: Any) -> str:
    try:
        article_id = int(str(item_id))
    except Exception as exc:
        logger.warn(
            f"⚠️ {label} 轮询读取标题失败：条目 ID 不是有效整数，已回退为空标题，请检查 article/item_id 来源字段。",
            条目ID=str(item_id),
            影响="后续通知/日志可能只显示任务 ID，不显示条目标题。",
            建议="请检查 article/item_id 的来源字段是否被错误写入。",
            exc=exc,
        )
        return ""
    try:
        row = await pool.fetchrow("SELECT title FROM public.article WHERE id=$1", article_id)
        return str(row.get("title") or "").strip() if row else ""
    except Exception as exc:
        logger.warn(
            f"⚠️ {label} 轮询查询条目标题失败：已回退为空标题继续处理，请检查数据库连接和 article 表结构。",
            条目ID=str(article_id),
            影响="任务状态仍会继续轮询，但通知和日志中的标题字段可能为空。",
            建议="请检查数据库连接、article 表结构和 SQL 执行结果。",
            exc=exc,
        )
        return ""


def _task_article_id(task: dict[str, Any]) -> object:
    return task.get("article_id") or task.get("item_id")


async def handle_cd2_terminal_status(
    *,
    pool: Any,
    cfg: Any,
    task: dict[str, Any],
    remote_task_id: str,
    remote_status: str,
    progress: int | None,
    error_text: str,
    logger: Any,
) -> None:
    article_id = _task_article_id(task)
    title = await fetch_item_title(pool=pool, item_id=article_id, label="CD2", logger=logger)
    if remote_status == "success":
        logger.ok(
            "✅ CD2 下载完成",
            item_id=str(article_id or ""),
            task_id=str(task.get("id") or ""),
            remote_task_id=remote_task_id,
            save_path=str(task.get("save_path") or ""),
            progress=progress,
        )
        message = f"✅ CD2 下载完成\n\n🧩 {title or ''}\n🆔 {remote_task_id}\n📁 {task.get('save_path', '')}"
    else:
        logger.fail(
            "🧨 CD2 下载失败：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            item_id=str(article_id or ""),
            task_id=str(task.get("id") or ""),
            remote_task_id=remote_task_id,
            save_path=str(task.get("save_path") or ""),
            error=(error_text[:200] if error_text else ""),
        )
        message = f"🧨 CD2 下载失败\n\n🧩 {title or ''}\n🆔 {remote_task_id}\n📁 {task.get('save_path', '')}\n💥 {error_text[:200]}"
    await try_notify_delivery(pool, cfg=cfg, task=task, terminal_status=remote_status, message=message, biz=logger)


async def record_cd2_poll_error(*, pool: Any, task: dict[str, Any], exc: BaseException) -> None:
    """Keep the last known remote status, store the reason, and push the next poll out by backoff."""

    attempts = int(task.get("poll_attempts") or 0)
    await cd2_update_poll_result(
        pool,
        task_id=str(task.get("id") or ""),
        remote_status=str(task.get("remote_status") or "unknown"),
        remote_error_msg=str(exc)[:500],
        next_poll_after_sec=delivery_backoff_seconds(attempts + 1, base=5),
        terminal=False,
    )


async def backoff_cd2_batch(*, pool: Any, tasks: list[dict[str, Any]], exc: BaseException, logger: Any) -> None:
    """Connect/login failed for the whole round: back off every due task instead of retrying login per task."""

    logger.warn(
        "⚠️ CD2 轮询跳过本轮：连接或登录 CD2 失败，本批任务已按退避时间顺延，稍后自动重试。",
        任务数=len(tasks),
        原因=str(exc)[:200],
        建议="请检查 CD2 地址、账号/Token 配置，以及 CD2 服务是否在运行。",
    )
    for task in tasks:
        if str(task.get("id") or ""):
            await record_cd2_poll_error(pool=pool, task=task, exc=exc)


def _magnet_display_name(magnet: str) -> str:
    try:
        values = parse_qs(urlsplit(str(magnet or "")).query).get("dn") or []
    except ValueError:
        return ""
    return str(values[0]).strip() if values else ""


def _vanished_task_names(task: dict[str, Any]) -> list[str]:
    """任务下到保存目录里叫什么：CD2 列出过的任务名；没见过就用磁力链接里的 dn。"""
    names: list[str] = []
    for name in (str(_delivery_meta(task).get("cd2_name") or "").strip(), _magnet_display_name(str(task.get("magnet") or ""))):
        # 带 / 的不是单层文件名，不拼路径
        if name and "/" not in name and name not in (".", "..") and name not in names:
            names.append(name)
    return names


async def _find_in_save_dir(cli: Any, save_path: str, names: list[str]) -> str:
    """保存目录里找到的那个路径，都没有返回空串。CD2 连不上等错误往外抛：这一轮不下结论。"""
    if not save_path:
        return ""
    base = str(save_path).rstrip("/")
    for name in names:
        path = f"{base}/{name}"
        if await cli.path_exists(path):
            return path
    return ""


async def handle_cd2_missing_task(
    *, pool: Any, cfg: Any, cli: Any, task: dict[str, Any], remote_task_id: str, attempts: int, save_path: str, logger: Any
) -> None:
    """The task is in neither offline list. Decide only after enough polls and two misses in a row.

    Twelve polls (about 70 minutes of backoff) give CD2 time to list a fresh submission. Requiring the
    previous poll to have missed too keeps one empty list from failing a task that was seen running.
    Before failing, look in the save dir: the cloud may clear a finished task from its offline list
    before we ever saw it finish.
    """

    task_id = str(task.get("id") or "")
    if attempts < 12 or str(task.get("remote_status") or "") != "not_found":
        await cd2_update_poll_result(
            pool,
            task_id=task_id,
            remote_status="not_found",
            next_poll_after_sec=delivery_backoff_seconds(attempts + 1, base=5),
            terminal=False,
        )
        return
    names = _vanished_task_names(task)
    try:
        found = await _find_in_save_dir(cli, save_path, names)
    except Exception as exc:
        await record_cd2_poll_error(pool=pool, task=task, exc=exc)
        return
    if found:
        await _finish_vanished_task(pool=pool, cfg=cfg, task=task, remote_task_id=remote_task_id, found_path=found, logger=logger)
        return
    await _fail_vanished_task(pool=pool, cfg=cfg, task=task, remote_task_id=remote_task_id, save_path=save_path, checked=bool(names), logger=logger)


async def _finish_vanished_task(*, pool: Any, cfg: Any, task: dict[str, Any], remote_task_id: str, found_path: str, logger: Any) -> None:
    applied = await cd2_update_poll_result(
        pool,
        task_id=str(task.get("id") or ""),
        remote_status="success",
        remote_progress=100,
        result_paths=[found_path],
        terminal=True,
    )
    if not applied:
        return
    logger.info("ℹ️ CD2 离线列表里已经没有这个任务，但保存目录里有下好的文件，按下载完成处理。", remote_task_id=remote_task_id, 路径=found_path)
    await handle_cd2_terminal_status(
        pool=pool, cfg=cfg, task=task, remote_task_id=remote_task_id, remote_status="success", progress=100, error_text="", logger=logger
    )


async def _fail_vanished_task(*, pool: Any, cfg: Any, task: dict[str, Any], remote_task_id: str, save_path: str, checked: bool, logger: Any) -> None:
    task_id = str(task.get("id") or "")
    applied = await cd2_update_poll_result(
        pool,
        task_id=task_id,
        remote_status="failed",
        remote_error_msg=f"cd2_task_not_found(btih={remote_task_id})",
        terminal=True,
    )
    if not applied:
        return
    detail = "保存目录里也没有" if checked else "不知道文件名，没法去保存目录里确认"
    article_id = _task_article_id(task)
    title = await fetch_item_title(pool=pool, item_id=article_id, label="CD2", logger=logger)
    logger.fail(
        f"🧨 CD2 投递失败（任务未找到）：CD2 的离线列表里一直没有这个任务，{detail}，已标记为失败。"
        "建议：到 CloudDrive2 的离线下载列表和保存目录核对，必要时重新投递。",
        item_id=str(article_id or ""),
        task_id=task_id,
        remote_task_id=remote_task_id,
        save_path=save_path,
    )
    await try_notify_delivery(
        pool,
        cfg=cfg,
        task=task,
        terminal_status="failed",
        message=f"🧨 CD2 投递失败（任务未找到，{detail}）\n\n🧩 {title or ''}\n🆔 {remote_task_id}\n📁 {save_path}",
        biz=logger,
    )


async def poll_one_cd2_task(*, pool: Any, cfg: Any, cli: Any, task: dict[str, Any], logger: Any) -> None:
    task_id = str(task.get("id") or "")
    remote_task_id = str(task.get("remote_task_id") or "").strip()
    if not task_id or not remote_task_id:
        return
    attempts = int(task.get("poll_attempts") or 0)
    save_path = str(task.get("save_path") or getattr(cfg, "deliver_cd2_save_path", "") or "")
    try:
        info = await cli.get_download_task(task_id=remote_task_id, save_path=save_path)
    except Exception as exc:
        await record_cd2_poll_error(pool=pool, task=task, exc=exc)
        return
    if str((info or {}).get("status") or "").lower() == "not_found":
        await handle_cd2_missing_task(
            pool=pool, cfg=cfg, cli=cli, task=task, remote_task_id=remote_task_id, attempts=attempts, save_path=save_path, logger=logger
        )
        return

    remote_status = str((info or {}).get("status") or "unknown").lower()
    progress = parse_delivery_progress((info or {}).get("progress"))
    error_text = str((info or {}).get("error") or "")
    terminal = remote_status in ("success", "failed")
    applied = await cd2_update_poll_result(
        pool,
        task_id=task_id,
        remote_status=remote_status,
        remote_progress=progress,
        remote_error_msg=error_text[:500] if error_text else None,
        result_paths=(info or {}).get("result_paths") if terminal else None,
        next_poll_after_sec=None if terminal else delivery_backoff_seconds(attempts + 1, base=5),
        terminal=terminal,
        remote_name=str((info or {}).get("name") or "") or None,
    )
    # applied=False：任务已被回调先一步置为终态，通知已由那一方发出，这里不再重复。
    if terminal and applied:
        await handle_cd2_terminal_status(
            pool=pool,
            cfg=cfg,
            task=task,
            remote_task_id=remote_task_id,
            remote_status=remote_status,
            progress=progress,
            error_text=error_text,
            logger=logger,
        )


async def find_115_task(*, client: Any, task_id: str, btih: str, attempts: int, pool: Any) -> dict[str, Any] | None:
    target_bytes = hash_token_bytes(btih)
    target_text = btih.strip().lower()
    for page in range(1, 4):
        try:
            resp = await client.fetch_task_list(page=page)
        except Exception as exc:
            await cd2_update_poll_result(
                pool,
                task_id=task_id,
                remote_status="unknown",
                remote_error_msg=str(exc)[:500],
                next_poll_after_sec=delivery_backoff_seconds(attempts + 1, base=10),
                terminal=False,
            )
            return None
        if not resp:
            break
        for item in extract_115_task_items(resp):
            raw_hash = str(item.get("info_hash") or item.get("infohash") or item.get("infoHash") or item.get("hash") or "").strip()
            if not raw_hash:
                continue
            item_bytes = hash_token_bytes(raw_hash)
            if target_bytes is not None and item_bytes is not None:
                if item_bytes == target_bytes:
                    return item
                continue
            if raw_hash.lower() == target_text:
                return item
    return None


async def handle_115_missing_task(*, pool: Any, cfg: Any, task: dict[str, Any], btih: str, attempts: int, logger: Any) -> None:
    task_id = str(task.get("id") or "")
    if attempts >= 12:
        await cd2_update_poll_result(
            pool,
            task_id=task_id,
            remote_status="failed",
            remote_error_msg=f"115_task_not_found(btih={btih})",
            terminal=True,
        )
        article_id = _task_article_id(task)
        title = await fetch_item_title(pool=pool, item_id=article_id, label="115", logger=logger)
        logger.fail(
            "🧨 115 投递失败（任务未找到）：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            item_id=str(article_id or ""),
            task_id=task_id,
            btih=(btih[:12] + "…" if btih else ""),
        )
        await try_notify_delivery(
            pool,
            cfg=cfg,
            task=task,
            terminal_status="failed",
            message=f"🧨 115 投递失败（任务未找到）\n\n🧩 {title or ''}\n🧲 {btih[:12]}…\n🆔 {task_id}",
            biz=logger,
        )
        return
    await cd2_update_poll_result(
        pool,
        task_id=task_id,
        remote_status="not_found",
        remote_error_msg=None,
        next_poll_after_sec=delivery_backoff_seconds(attempts + 1, base=10),
        terminal=False,
    )


async def handle_115_terminal_status(
    *,
    pool: Any,
    cfg: Any,
    task: dict[str, Any],
    btih: str,
    remote_status: str,
    progress: int | None,
    error_text: str,
    logger: Any,
) -> None:
    article_id = _task_article_id(task)
    title = await fetch_item_title(pool=pool, item_id=article_id, label="115", logger=logger)
    short_hash = btih[:12] + "…" if btih else ""
    if remote_status == "success":
        logger.ok(
            "✅ 115 下载完成",
            item_id=str(article_id or ""),
            task_id=str(task.get("id") or ""),
            btih=short_hash,
            progress=progress,
        )
        message = f"✅ 115 下载完成\n\n🧩 {title or ''}\n🧲 {short_hash}\n🆔 {task.get('id', '')}"
    else:
        logger.fail(
            "🧨 115 下载失败：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            item_id=str(article_id or ""),
            task_id=str(task.get("id") or ""),
            btih=short_hash,
            progress=progress,
            error=(error_text[:200] if error_text else ""),
        )
        message = f"🧨 115 下载失败\n\n🧩 {title or ''}\n🧲 {short_hash}\n🆔 {task.get('id', '')}\n💥 {error_text[:200]}"
    await try_notify_delivery(pool, cfg=cfg, task=task, terminal_status=remote_status, message=message, biz=logger)


async def poll_one_115_task(*, pool: Any, cfg: Any, client: Any, task: dict[str, Any], logger: Any) -> None:
    from crawler.pipeline.dedup import magnet_hash

    task_id = str(task.get("id") or "").strip()
    if not task_id:
        return
    attempts = int(task.get("poll_attempts") or 0)
    btih = str(task.get("remote_task_id") or "").strip() or str(magnet_hash(str(task.get("magnet") or "")) or "").strip()
    if not btih:
        await cd2_update_poll_result(
            pool,
            task_id=task_id,
            remote_status="unknown",
            remote_error_msg="missing_btih",
            next_poll_after_sec=delivery_backoff_seconds(attempts + 1, base=10),
            terminal=False,
        )
        return
    found = await find_115_task(client=client, task_id=task_id, btih=btih, attempts=attempts, pool=pool)
    if found is None:
        await handle_115_missing_task(pool=pool, cfg=cfg, task=task, btih=btih, attempts=attempts, logger=logger)
        return
    progress = parse_delivery_progress(
        found.get("percent") or found.get("progress") or found.get("process") or found.get("percentDone") or found.get("percendDone")
    )
    remote_status = map_115_remote_status(found.get("status"), progress)
    error_text = str(found.get("error") or found.get("err") or found.get("error_msg") or found.get("message") or "").strip()
    terminal = remote_status in ("success", "failed")
    await cd2_update_poll_result(
        pool,
        task_id=task_id,
        remote_status=remote_status,
        remote_progress=progress,
        remote_error_msg=error_text[:500] if error_text else None,
        next_poll_after_sec=None if terminal else delivery_backoff_seconds(attempts + 1, base=10),
        terminal=terminal,
    )
    if terminal:
        await handle_115_terminal_status(
            pool=pool,
            cfg=cfg,
            task=task,
            btih=btih,
            remote_status=remote_status,
            progress=progress,
            error_text=error_text,
            logger=logger,
        )
