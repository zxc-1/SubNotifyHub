from __future__ import annotations

from typing import Any

from ports.tg_bot_api import tg_edit_message_kb, tg_send_message

from .service import (
    RapidSubmitOutcome,
    is_supported_rapid_share_url,
    parse_rapid_input,
    schedule_rapid_task_terminal_notification,
    submit_rapid_share,
)
from .views import build_rapid_menu_keyboard, build_rapid_menu_text


async def send_rapid_menu(chat_id: int, user_id: int, *, edit_message_id: int | None = None) -> None:
    del user_id
    text = build_rapid_menu_text()
    keyboard = build_rapid_menu_keyboard()
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=keyboard)
    else:
        await tg_send_message(chat_id, text, reply_markup=keyboard)


def is_rapid_share_url(url: str) -> bool:
    return is_supported_rapid_share_url(url)


async def handle_rapid_command(*, chat_id: int, user_id: int, arg_text: str) -> None:
    parsed = parse_rapid_input(arg_text, explicit=True)
    if parsed is None:
        if str(arg_text or "").strip():
            await tg_send_message(chat_id, "⚠️ 未识别到支持的秒传分享链接，请发送 /rapid <分享链接>。")
            return
        await send_rapid_menu(chat_id, user_id)
        return
    kwargs: dict[str, Any] = {"target_cid": parsed.target_cid_override}
    if parsed.password is not None:
        kwargs["password"] = parsed.password
    outcome = await submit_rapid_share(parsed.url, **kwargs)
    await tg_send_message(chat_id, _format_submit_outcome(outcome))
    if outcome.ok:
        await schedule_rapid_task_terminal_notification(chat_id, outcome)


def _format_submit_outcome(outcome: RapidSubmitOutcome) -> str:
    if outcome.ok:
        return "\n".join(
            [
                "⚡ 已创建秒传任务",
                f"来源：{outcome.provider or '-'}",
                f"目标：{outcome.target_label or outcome.target_cid or '-'}",
                f"任务：{outcome.task_id or '-'}",
                f"状态：{outcome.status or 'pending'}",
                "",
                "可在 /rapid → 任务列表 查看进度。",
            ]
        ).strip()
    return "\n".join(
        [
            "❌ 秒传任务创建失败",
            f"错误码：{outcome.error_code or 'NETDISK_RAPID_TASK_FAILED'}",
            f"原因：{outcome.error_message or '请检查 Rapid 配置和运行时状态'}",
        ]
    ).strip()


async def handle_rapid_url(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    ctx: Any = None,
) -> bool:
    del user_id, chat_type
    if not is_rapid_share_url(url):
        return False
    parsed = parse_rapid_input(str(ctx or url), explicit=False)
    target_cid = parsed.target_cid_override if parsed is not None else None
    password = parsed.password if parsed is not None else None
    kwargs: dict[str, Any] = {"target_cid": target_cid}
    if password is not None:
        kwargs["password"] = password
    outcome = await submit_rapid_share(url, **kwargs)
    await tg_send_message(chat_id, _format_submit_outcome(outcome))
    if outcome.ok:
        await schedule_rapid_task_terminal_notification(chat_id, outcome)
    return True
