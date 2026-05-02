from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Callable

from core.logging import get_biz_logger
from crawler.db.sqlite import SQLiteUnavailable
from services.crawler.handler_context import CrawlerHandlerContext

biz = get_biz_logger(__name__)
_DELIVERY_TASKS_HINT = "Check DB schema/permissions and ensure crawler.crawler_delivery_tasks exists."
_RETRY_DB_EXCEPTIONS = (sqlite3.Error, SQLiteUnavailable)


def _resolve_delivery_target(*, body: dict[str, Any], cfg: Any, resp_err: Any) -> tuple[str, str, bool | None, bool, dict[str, Any] | None]:
    deliver_to = str(body.get("deliver_to") or "115").strip().lower()
    save_path = str(body.get("save_path") or "").strip()

    d115_enabled = bool(getattr(cfg, "deliver_115_enabled", False))
    cd2_enabled = bool(getattr(cfg, "deliver_cd2_enabled", False))
    if deliver_to == "115" and (not d115_enabled) and cd2_enabled:
        deliver_to = "cd2"
    elif deliver_to == "cd2" and (not cd2_enabled) and d115_enabled:
        deliver_to = "115"
    elif deliver_to in {"115", "cd2"}:
        if deliver_to == "115" and (not d115_enabled):
            return deliver_to, save_path, None, False, resp_err("DELIVER_TARGET_DISABLED", "115_disabled")
        if deliver_to == "cd2" and (not cd2_enabled):
            return deliver_to, save_path, None, False, resp_err("DELIVER_TARGET_DISABLED", "cd2_disabled")

    cfg_global_deliver_notify = bool(getattr(cfg, "deliver_notify_enabled", getattr(cfg, "deliver_cd2_notify_enabled", True)))
    notify_enabled = bool(body.get("notify_enabled")) if "notify_enabled" in body else None
    return deliver_to, save_path, notify_enabled, cfg_global_deliver_notify, None


async def _ensure_article_id_column(*, pool: Any, item_id: int | str, deliver_to: str, resp_err: Any) -> dict[str, Any] | None:
    try:
        cols = await pool.fetchall("PRAGMA crawler.table_info('crawler_delivery_tasks')")
        article_col = None
        for c in cols or []:
            if str((c or {}).get("name") or "").strip().lower() == "article_id":
                article_col = c
                break
        if article_col is None:
            biz.fail(
                "❌ 数据库未初始化：crawler.crawler_delivery_tasks 缺少 article_id 字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                item_id=str(item_id),
                deliver_to=deliver_to,
            )
            return resp_err(
                "DB_NOT_MIGRATED",
                "crawler_delivery_tasks_article_id_missing",
                meta={"hint": "请执行 crawler/db/ddl_sqlite.sql 初始化数据库，确保 crawler_delivery_tasks.article_id 为 INTEGER。"},
            )
    except Exception as e:
        biz.warn(
            "⚠️ 无法读取数据库字段信息，跳过迁移检查并继续尝试入队。：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：SQLite 文件暂时不可用。"
            "建议：如后续入队失败，请检查数据库权限或按迁移文档更新 schema。",
            exc=e,
        )
    return None


async def _ensure_delivery_table_ready(*, pool: Any, delivery_tasks_table_exists: Any, resp_err: Any) -> dict[str, Any] | None:
    biz.step("检查投递任务表是否已初始化（crawler.crawler_delivery_tasks）")
    try:
        exists = await delivery_tasks_table_exists(pool)
    except Exception as e:
        biz.fail(
            "❌ 检查投递任务表失败。可能原因：数据库连接异常或权限不足。建议：检查 DB 连接/权限后重试。",
            exc=e,
        )
        return resp_err(
            "DB_ERROR",
            "delivery_tasks_table_check_failed",
            meta={"hint": "Check DB connection/permissions."},
            details=str(e),
        )

    if not exists:
        biz.fail(
            "❌ 投递任务表不存在，无法入队投递任务。可能原因：未执行数据库初始化/迁移。建议：运行 crawler/db/ddl_sqlite.sql 初始化数据库后重试。",
        )
        return resp_err(
            "NOT_INITIALIZED",
            "delivery_tasks_table_missing",
            meta={"hint": "Run database init/migrations for crawler (crawler/db/ddl_sqlite.sql) to create crawler.crawler_delivery_tasks."},
        )
    biz.ok("投递任务表已就绪，可以开始读取条目并入队")
    return None


async def _load_delivery_row(*, pool: Any, item_id: int | str, parse_item_id: Any, resp_err: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    biz.step(f"读取条目信息：从 public.article 获取 magnet（article_id={item_id}）")
    item_id_int = parse_item_id(item_id)
    row = await pool.fetchone_optional(
        "SELECT id::text AS id, id AS article_id, magnet FROM public.article WHERE id=$1::bigint",
        item_id_int,
    )
    if not row:
        biz.fail(
            "❌ 未找到条目，无法投递。可能原因：条目已被删除或 tid 不存在。建议：刷新列表后重试。",
            item_id=str(item_id),
        )
        return None, resp_err("NOT_FOUND", "item_not_found")

    biz.ok("已读取条目信息", item_id=str(row.get("id")), magnet_len=len(str(row.get("magnet") or "")))
    return row, None


async def _enqueue_delivery(
    *,
    pool: Any,
    row: dict[str, Any],
    deliver_to: str,
    save_path: str,
    notify_enabled: bool | None,
    cfg_global_deliver_notify: bool,
    resp_err: Any,
) -> dict[str, Any] | None:
    from crawler.subscriptions.store import enqueue_delivery_for_article

    biz.step("写入投递任务并入队（后台将异步执行）", item_id=str(row.get("id")), deliver_to=deliver_to)
    try:
        await enqueue_delivery_for_article(
            pool,
            article_id=str(row["id"]),
            subscription_id=None,
            deliver_to=deliver_to,
            magnet=str(row.get("magnet") or ""),
            save_path=save_path,
            notify_enabled=(cfg_global_deliver_notify if notify_enabled is None else (bool(notify_enabled) and cfg_global_deliver_notify)),
        )
    except Exception as e:
        biz.fail(
            "❌ 投递任务入队失败。：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "可能原因：数据库 schema/权限异常，或投递任务表/索引缺失。"
            "建议：检查数据库迁移是否完成、是否有写权限，并确认 crawler.crawler_delivery_tasks 存在。",
            exc=e,
            item_id=str(row.get("id")),
            deliver_to=deliver_to,
            save_path=save_path,
        )
        return resp_err(
            "ENQUEUE_FAILED",
            "deliver_enqueue_failed",
            meta={"hint": _DELIVERY_TASKS_HINT},
            details=str(e),
        )
    return None


def _retry_delivery_error(
    *,
    resp_err: Any,
    error_message: str,
    log_message: str,
    exc: Exception,
    **extra: Any,
) -> dict[str, Any]:
    biz.fail(log_message, exc=exc, **extra)
    return resp_err(
        "DB_ERROR",
        error_message,
        meta={"hint": _DELIVERY_TASKS_HINT},
        details=str(exc),
    )


@dataclass(slots=True)
class CrawlerDeliveryService:
    context: CrawlerHandlerContext
    delivery_tasks_table_exists: Callable[[Any], Any]
    parse_item_id: Callable[[Any], int]

    async def deliver_item(self, *, item_id: int | str, body: dict[str, Any]) -> dict[str, Any]:
        """管理员手动投递（快速投递）。"""
        from crawler.config import load_crawler_config

        pool = await self.context.get_pool(self.context.request)
        cfg = load_crawler_config()
        deliver_to, save_path, notify_enabled, cfg_global_deliver_notify, early_resp = _resolve_delivery_target(
            body=body,
            cfg=cfg,
            resp_err=self.context.resp_err,
        )
        if early_resp is not None:
            return early_resp

        biz.info(
            "👤 用户触发投递（HTTP）：将写入投递任务队列",
            item_id=str(item_id),
            deliver_to=deliver_to,
            save_path=save_path or "(空)",
        )

        biz.step(
            "收到管理员投递请求：准备将条目加入投递队列",
            item_id=str(item_id),
            deliver_to=deliver_to,
            save_path=save_path or "(空)",
        )

        column_error = await _ensure_article_id_column(
            pool=pool,
            item_id=item_id,
            deliver_to=deliver_to,
            resp_err=self.context.resp_err,
        )
        if column_error is not None:
            return column_error

        table_error = await _ensure_delivery_table_ready(
            pool=pool,
            delivery_tasks_table_exists=self.delivery_tasks_table_exists,
            resp_err=self.context.resp_err,
        )
        if table_error is not None:
            return table_error

        row, row_error = await _load_delivery_row(
            pool=pool,
            item_id=item_id,
            parse_item_id=self.parse_item_id,
            resp_err=self.context.resp_err,
        )
        if row_error is not None:
            return row_error

        if not save_path:
            biz.fail(
                "❌ 投递失败：未填写保存路径(save_path)。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "可能原因：未设置默认路径或表单未提交该字段。"
                "建议：在页面填写保存路径，或先在配置中设置 115/CD2 默认路径后再投递。",
                item_id=str(row["id"]),
                deliver_to=deliver_to,
            )
            return self.context.resp_err(
                "MISSING_SAVE_PATH",
                "save_path_required",
                meta={"hint": "请在投递时填写 save_path，或先在配置中设置 115/CD2 默认路径。"},
            )

        enqueue_error = await _enqueue_delivery(
            pool=pool,
            row=row,
            deliver_to=deliver_to,
            save_path=save_path,
            notify_enabled=notify_enabled,
            cfg_global_deliver_notify=bool(cfg_global_deliver_notify),
            resp_err=self.context.resp_err,
        )
        if enqueue_error is not None:
            return enqueue_error

        biz.ok("✅ 投递请求已受理：任务已入队，稍后由 Worker 执行", item_id=str(row["id"]), deliver_to=deliver_to)
        return self.context.resp_ok({"item_id": str(row["id"]), "deliver_to": deliver_to})

    async def retry_task(self, *, task_id: str) -> dict[str, Any]:
        from crawler.subscriptions.store import retry_delivery_task

        pool = await self.context.get_pool(self.context.request)
        try:
            await retry_delivery_task(pool, task_id=task_id)
        except _RETRY_DB_EXCEPTIONS as e:
            return _retry_delivery_error(
                resp_err=self.context.resp_err,
                error_message="retry_delivery_task_failed",
                log_message=(
                    "❌ 重试投递任务失败。：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "可能原因：数据库 schema/权限异常，或投递任务表/索引缺失。"
                    "建议：检查数据库迁移是否完成、是否有写权限，并确认 crawler.crawler_delivery_tasks 存在。"
                ),
                exc=e,
                task_id=task_id,
            )
        return self.context.resp_ok()

    async def retry_failed(self, *, limit: int = 200) -> dict[str, Any]:
        from crawler.subscriptions.store import retry_failed_tasks

        pool = await self.context.get_pool(self.context.request)
        try:
            retried = await retry_failed_tasks(pool, limit=limit)
        except _RETRY_DB_EXCEPTIONS as e:
            return _retry_delivery_error(
                resp_err=self.context.resp_err,
                error_message="retry_failed_tasks_failed",
                log_message=(
                    "❌ 批量重试失败投递任务失败。：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "可能原因：数据库 schema/权限异常，或投递任务表/索引缺失。"
                    "建议：检查数据库迁移是否完成、是否有写权限，并确认 crawler.crawler_delivery_tasks 存在。"
                ),
                exc=e,
                limit=limit,
            )
        return self.context.resp_ok({"retried": int(retried or 0)})


async def deliver_item(
    *,
    delivery_service: CrawlerDeliveryService,
    item_id: int | str,
    body: dict[str, Any],
) -> dict[str, Any]:
    return await delivery_service.deliver_item(item_id=item_id, body=body)


async def retry_task(
    *,
    delivery_service: CrawlerDeliveryService,
    task_id: str,
) -> dict[str, Any]:
    return await delivery_service.retry_task(task_id=task_id)


async def retry_failed(
    *,
    delivery_service: CrawlerDeliveryService,
    limit: int = 200,
) -> dict[str, Any]:
    return await delivery_service.retry_failed(limit=limit)
