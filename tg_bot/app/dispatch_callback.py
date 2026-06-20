from __future__ import annotations

import asyncio
import importlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Sequence, cast

import httpx

from core.logging import get_biz_logger
from core.metrics import metrics
from ports.settings_provider import get_settings

if TYPE_CHECKING:
    from ..common.context import UpdateContext

biz = get_biz_logger(__name__)


def _callback_router_module():
    return importlib.import_module("tg_bot.common.callback_router")


def _auth_module():
    return importlib.import_module("tg_bot.app.auth")


def _dispatch_audit_module():
    return importlib.import_module("tg_bot.app.dispatch_audit")


def _context_module():
    return importlib.import_module("tg_bot.common.context")


async def dispatch_callback(*args: Any, **kwargs: Any) -> Any:
    return await _callback_router_module().dispatch_callback(*args, **kwargs)


def emit_callback_audit_logs(*args: Any, **kwargs: Any) -> Any:
    return _dispatch_audit_module().emit_callback_audit_logs(*args, **kwargs)


def _update_context_cls():
    sentinel = object()
    override = globals().get("UpdateContext", sentinel)
    if override is not sentinel:
        return override
    return _context_module().UpdateContext


def __getattr__(name: str):
    if name == "UpdateContext":
        return _update_context_cls()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"UpdateContext"})


def validate_callback_message_shape(cb: dict[str, Any]) -> dict[str, Any] | None:
    message = cb.get("message")
    return message if isinstance(message, dict) else None


def authorize_callback_user(*, user_id: int, chat_type: str, chat_id: int) -> tuple[bool, set[int]]:
    auth_module = _auth_module()
    authorize = getattr(auth_module, "is_authorized", None)
    if not callable(authorize):
        authorize = auth_module._is_authorized
    authorize_fn = cast(Callable[..., tuple[bool, set[int]]], authorize)
    return authorize_fn(user_id=user_id, chat_type=chat_type, chat_id=chat_id)


def resolve_callback_route(*, data: str, routes: Sequence[Any]) -> str | None:
    for route in routes or []:
        try:
            if route.match(str(data or "")):
                return str(route.name or "unknown")
        except (ValueError, TypeError, AttributeError) as exc:
            biz.warn_once("⚠️ 回调路由匹配失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", stage="tg_router", exc=exc)
            continue
    return None


async def _answer_callback_best_effort(qid: str, text: str, *, warn_text: str) -> None:
    if not qid:
        return
    try:
        from ports.tg_bot_api import tg_answer_callback

        await tg_answer_callback(qid, text)
    except (httpx.HTTPError, asyncio.TimeoutError, OSError) as exc:
        biz.warn_once(warn_text, exc=exc)


async def _answer_invalid_callback(cb: dict[str, Any], *, qid: str) -> None:
    text = "暂不支持 inline 回调" if str(cb.get("inline_message_id") or "").strip() else "无效操作"
    await _answer_callback_best_effort(qid, text, warn_text="⚠️ 回复回调查询失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。")


async def _answer_unauthorized_callback(qid: str) -> None:
    await _answer_callback_best_effort(
        qid,
        "未授权或入站已关闭",
        warn_text="⚠️ 回复未授权回调失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
    )


async def _answer_unknown_callback(qid: str) -> None:
    await _answer_callback_best_effort(
        qid,
        "未知操作",
        warn_text="⚠️ 回复未知回调失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
    )


def _safe_int(value: Any, *, default: int = 0) -> int:
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _callback_routes_safe(get_cb_routes: Any) -> Sequence[Any]:
    try:
        return get_cb_routes()
    except (ImportError, AttributeError, TypeError):
        biz.warn("⚠️ 获取回调路由失败：回调处理器注册表加载异常，将跳过回调处理。建议检查 tg_bot 功能模块导入与回调注册。", exc_info=True)
        metrics.inc("tg_callback_route_error")
        return []


def _emit_callback_metrics(matched_route: str | None) -> None:
    try:
        metrics.inc("tg_updates_total", labels={"type": "callback"})
        if matched_route:
            metrics.inc("tg_callback_total", labels={"route": matched_route})
    except (ValueError, TypeError, AttributeError) as exc:
        biz.warn_once("⚠️ 记录回调指标失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", stage="tg_metrics", exc=exc)


def _emit_callback_audit_safe(*, cb: dict[str, Any], update_id: str, matched_route: str | None) -> None:
    try:
        emit_callback_audit_logs(cb=cb, update_id=update_id, matched_route=matched_route)
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：callback 审计日志输出失败，已降级继续（不影响主流程）。建议：如频繁出现请检查回调审计字段组装逻辑。",
            key="ignored:emit_callback_audit_logs",
            site="emit_callback_audit_logs",
            exc_info=True,
        )


def _callback_context(
    *,
    update: dict[str, Any],
    ctx: UpdateContext,
    chat_id: int,
    user_id: int,
    chat_type: str,
) -> Any:
    return _update_context_cls()(
        update_id=str(update.get("update_id") or ctx.update_id or ""),
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        settings=(ctx.settings if getattr(ctx, "settings", None) is not None else get_settings()),
    )


async def process_callback_update(*, update: dict[str, Any], ctx: UpdateContext, get_cb_routes: Any) -> None:
    cb = update.get("callback_query")
    if not isinstance(cb, dict):
        return

    try:
        biz.step("Telegram 回调查询：开始解析 callback_query 并路由到对应处理器。无需操作。", tg_update_id=ctx.update_id or None)
    except (RuntimeError, ValueError) as exc:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：记录回调步骤失败（已忽略） - 原因={type(exc).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    qid = str(cb.get("id") or "")
    message = validate_callback_message_shape(cb)
    if not isinstance(message, dict):
        await _answer_invalid_callback(cb, qid=qid)
        return

    chat = message.get("chat") or {}
    chat_type = str((chat.get("type") or "")).lower()
    user = cb.get("from") or {}
    user_id = _safe_int(user.get("id") if isinstance(user, dict) else 0)
    chat_id = _safe_int(chat.get("id"))

    ok, _allowed_ids = authorize_callback_user(user_id=user_id, chat_type=chat_type, chat_id=chat_id)
    if not ok:
        await _answer_unauthorized_callback(qid)
        return

    routes = _callback_routes_safe(get_cb_routes)
    data = str(cb.get("data") or "")
    matched_route = resolve_callback_route(data=data, routes=routes)
    _emit_callback_metrics(matched_route)
    _emit_callback_audit_safe(cb=cb, update_id=str(ctx.update_id or ""), matched_route=matched_route)

    callback_ctx = _callback_context(update=update, ctx=ctx, chat_id=chat_id, user_id=user_id, chat_type=chat_type)
    ok = await dispatch_callback(cb, routes, ctx=callback_ctx)
    if not ok:
        await _answer_unknown_callback(qid)
        return


__all__ = [
    "authorize_callback_user",
    "process_callback_update",
    "resolve_callback_route",
    "validate_callback_message_shape",
]
