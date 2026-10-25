from __future__ import annotations

from typing import Any

from ports.tg_bot_api import tg_edit_message_kb, tg_send_message

from . import pick_jobs
from .error_hints import build_error_hint
from .service import (
    RapidSubmitOutcome,
    is_supported_rapid_share_url,
    parse_rapid_input,
    probe_rapid_share,
    schedule_rapid_task_terminal_notification,
    submit_rapid_share,
)
from .views import build_picker_keyboard, build_picker_text, build_rapid_menu_keyboard, build_rapid_menu_text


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
    await _probe_and_route(
        chat_id=chat_id,
        user_id=user_id,
        url=parsed.url,
        password=parsed.password,
        target_cid=parsed.target_cid_override,
    )


async def _probe_and_route(
    *,
    chat_id: int,
    user_id: int,
    url: str,
    password: str | None,
    target_cid: str | None,
) -> None:
    """先探测分享内容再分流：单文件直接秒传（大小确认在后端 watcher）；多文件/含目录弹选择清单。"""
    probe = await probe_rapid_share(url, password=password)
    if not probe.ok:
        text, keyboard = build_error_hint(probe.error_code)
        await tg_send_message(chat_id, text, reply_markup=keyboard)
        return
    listing = probe.listing
    entries = tuple(getattr(listing, "entries", ()) or ())
    single_file = len(entries) == 1 and not entries[0].is_dir
    if not entries or single_file:
        submit_kwargs: dict[str, Any] = {"target_cid": target_cid}
        if single_file:
            submit_kwargs["entry_ref"] = str(entries[0].ref)
        if password is not None:
            submit_kwargs["password"] = password
        outcome = await submit_rapid_share(url, **submit_kwargs)
        await tg_send_message(chat_id, _format_submit_outcome(outcome))
        if outcome.ok:
            file_name = str(entries[0].name or "").strip() if single_file else None
            await schedule_rapid_task_terminal_notification(chat_id, outcome, file_name=file_name or None)
        return
    token = pick_jobs.create_pick_job(chat_id=chat_id, user_id=user_id, url=url, password=password, target_cid_override=target_cid)
    job = pick_jobs.get_pick_job(token)
    await tg_send_message(chat_id, build_picker_text(job, listing), reply_markup=build_picker_keyboard(job, listing))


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
    del chat_type
    if not is_rapid_share_url(url):
        return False
    parsed = parse_rapid_input(url, explicit=False)
    context = parse_rapid_input(str(ctx or url), explicit=False)
    if parsed is not None:
        url = parsed.url
    target_cid = context.target_cid_override if context is not None else None
    password = parsed.password if parsed is not None else None
    if password is None and context is not None:
        password = context.password
    await _probe_and_route(chat_id=chat_id, user_id=user_id, url=url, password=password, target_cid=target_cid)
    return True
