from __future__ import annotations

from typing import Any, Awaitable, Callable


async def respond_invalid_callback_data(
    *,
    callback_id: str,
    chat_id: int,
    message_id: int,
    data: str,
    answer_callback: Callable[[str, str], Awaitable[Any]],
    edit_message: Callable[[int, int, str, dict[str, Any] | None], Awaitable[Any]],
) -> None:
    del data
    await answer_callback(callback_id, "参数错误")
    await edit_message(
        chat_id,
        message_id,
        "❌ 参数错误：回调数据无效（已记录日志）",
        {"inline_keyboard": []},
    )


async def render_correction_choices(
    ctx: Any,
    item: dict[str, Any],
    *,
    build_text: Callable[[list[Any]], str],
    build_keyboard: Callable[[str, list[Any]], dict[str, Any]],
    edit_message: Callable[[int, int, str, dict[str, Any] | None], Awaitable[Any]],
    send_message: Callable[[int, str, dict[str, Any] | None], Awaitable[Any]],
) -> None:
    candidates = item.get("candidates") or []
    if not isinstance(candidates, list) or not candidates:
        await edit_message(
            ctx.chat_id,
            ctx.message_id,
            "⚠️ 无候选项（请重新发送分享链接再试）",
            {"inline_keyboard": []},
        )
        return

    text = build_text(candidates)
    keyboard = build_keyboard(ctx.token, candidates[:8])
    try:
        await edit_message(ctx.chat_id, ctx.message_id, text, keyboard)
    except Exception:
        await send_message(ctx.chat_id, text, keyboard)


__all__ = ["render_correction_choices", "respond_invalid_callback_data"]
