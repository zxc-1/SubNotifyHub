from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from ports.tg_bot_api import tg_edit_message, tg_send_message, tg_send_message_ret

from .handlers_cloud115 import run_cloud115_offline_submit
from .handlers_misc import handle_http_other_summary
from .handlers_share import (
    handle_plain_text_pending_password,
    prepare_pending_password_assist,
    run_share_urls,
)
from .parse_urls import resolve_telegra_and_normalize_url_sets
from .url_handler_registry import build_url_handlers, dispatch_and_consume_urls

biz = get_biz_logger(__name__)


async def handle_plain_text(*, chat_id: int, user_id: int, text: str) -> None:
    # Plain text currently only supports the pending-password assist.
    await handle_plain_text_pending_password(chat_id=chat_id, user_id=user_id, text=text)


async def handle_url_sets(*, chat_id: int, user_id: int, chat_type: str, parsed: Dict[str, Any]) -> None:
    """Orchestrate parsed URL sets.

    `parsed` is produced by tg_bot.common.parser.parse_incoming_text.
    """
    share_urls = parsed.get("share_urls") or []
    telegra_urls = parsed.get("telegra_urls") or []
    offline_urls = parsed.get("offline_urls") or []
    http_other_urls = parsed.get("http_other_urls") or []

    ctx_map = parsed.get("http_other_ctx") or {}
    if not isinstance(ctx_map, dict):
        ctx_map = {}

    # Feature URL handlers may consume some http_other URLs (e.g. hotlist preview).
    try:
        handlers = build_url_handlers()
        await dispatch_and_consume_urls(
            handlers=handlers,
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            urls=http_other_urls,
            ctx_map=ctx_map,
        )
    except Exception:
        biz.detail(
            "ℹ️ [URL路由]URL 处理器执行异常：特性 URL 处理器在处理过程中发生异常。"
            "可能原因：处理器逻辑错误、网络请求失败、或数据格式异常。"
            "影响：该 URL 不会被特性处理器消费,会继续流转到其他处理流程",
            exc_info=True,
        )

    wp_override = parsed.get("wp_path_id")

    tmdb_id: Optional[int] = None
    try:
        if parsed.get("tmdb_id") is not None:
            tmdb_id = int(parsed.get("tmdb_id"))
            if tmdb_id <= 0:
                tmdb_id = None
    except Exception:
        biz.detail(
            "ℹ️ [URL路由]解析 TMDB ID 失败：无法将 TMDB ID 参数转换为整数。"
            "可能原因：TMDB ID 格式异常、包含非数字字符、或数值超出范围。"
            "影响：TMDB ID 信息丢失,订阅将尝试自动匹配",
            exc_info=True,
        )
        tmdb_id = None

    season: Optional[int] = None
    try:
        if parsed.get("season") is not None:
            season = int(parsed.get("season"))
    except Exception:
        biz.detail(
            "ℹ️ [URL路由]解析季数失败：无法将季数参数转换为整数。"
            "可能原因：季数格式异常、包含非数字字符、或数值超出范围。"
            "影响：季数信息丢失,订阅可能无法正确关联到特定季度",
            exc_info=True,
        )
        season = None

    hint_text = parsed.get("hint_text")

    # Step 1: resolve telegra urls
    share_urls, offline_urls, telegra_tip = await resolve_telegra_and_normalize_url_sets(
        share_urls=list(share_urls),
        telegra_urls=list(telegra_urls),
        offline_urls=list(offline_urls),
    )
    if telegra_tip:
        try:
            await tg_send_message(chat_id, telegra_tip)
        except Exception:
            biz.detail(
                "ℹ️ [URL路由]发送 telegra 提示消息失败：无法向用户发送 Telegraph 解析结果提示。"
                "可能原因：Telegram API 暂时不可用、Bot 权限不足、或消息格式异常。"
                "影响：用户不会看到 Telegraph 解析的详细信息,但不影响实际处理流程",
                exc_info=True,
            )

    # Pending password assist (only when unambiguous)
    await prepare_pending_password_assist(
        chat_id=chat_id,
        user_id=user_id,
        share_urls=list(share_urls),
        hint_text=(hint_text if isinstance(hint_text, str) else None),
        season=(season if isinstance(season, int) else None),
    )

    # Step 2: run share/offline flows in parallel
    tasks: list[asyncio.Task] = []
    if share_urls:
        tasks.append(
            create_task_logged(
                run_share_urls(
                    chat_id=chat_id,
                    user_id=user_id,
                    share_urls=list(share_urls),
                    tmdb_id=tmdb_id,
                    season=season,
                    hint_text=(hint_text if isinstance(hint_text, str) else None),
                )
            )
        )

    if offline_urls:
        tasks.append(
            create_task_logged(
                run_cloud115_offline_submit(
                    chat_id=chat_id,
                    user_id=user_id,
                    urls=list(offline_urls),
                    wp_path_id_override=(int(wp_override) if wp_override else None),
                )
            )
        )

    if tasks:
        processing_mid = None
        try:
            msg = f"⏳ 正在处理：分享 {len(share_urls or [])} / 离线 {len(offline_urls or [])} …"
            processing_mid = await tg_send_message_ret(chat_id, msg)
        except Exception:
            biz.detail(
                "ℹ️ [URL路由]发送处理中消息失败：无法向用户发送'正在处理'提示消息。"
                "可能原因：Telegram API 暂时不可用、Bot 权限不足、或消息格式异常。"
                "影响：用户不会看到处理进度提示,但不影响实际处理流程",
                exc_info=True,
            )
            processing_mid = None

        res = await asyncio.gather(*tasks, return_exceptions=True)
        for _r in res:
            if isinstance(_r, Exception):
                biz.detail(f"并行任务失败（已忽略）：{type(_r).__name__}", error=str(_r))
        err_n = 0
        for r in res:
            if isinstance(r, Exception):
                err_n += 1
                biz.detail(
                    "ℹ️ [URL路由]URL 处理任务出错：并行处理 URL 任务时发生异常。"
                    "可能原因：分享链接解析失败、离线任务提交失败、或网络连接中断。"
                    "影响：该 URL 处理失败,用户会在最终消息中看到错误计数",
                    exc_info=r,
                )

        try:
            if processing_mid:
                done = "✅ 处理完成" if err_n == 0 else f"⚠️ 处理完成（{err_n} 个任务出错，详见日志）"
                await tg_edit_message(chat_id, int(processing_mid), done)
        except Exception:
            biz.detail(
                "ℹ️ [URL路由]编辑处理完成消息失败：无法更新'正在处理'消息为完成状态。"
                "可能原因：消息已被删除、Bot 权限不足、或 Telegram API 暂时不可用。"
                "影响：用户会看到旧的'正在处理'消息,但不影响实际处理结果",
                exc_info=True,
            )

    # Step 3: http_other summary AFTER main flows
    if http_other_urls:
        await handle_http_other_summary(
            chat_id=chat_id,
            user_id=user_id,
            share_urls=list(share_urls),
            http_other_urls=list(http_other_urls),
            http_other_ctx=(ctx_map if isinstance(ctx_map, dict) else None),
            tmdb_id=tmdb_id,
            season=season,
            hint_text=(hint_text if isinstance(hint_text, str) else None),
            wp_path_id=(int(wp_override) if wp_override else None),
        )
