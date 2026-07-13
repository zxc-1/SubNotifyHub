from __future__ import annotations

from typing import Any

from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb, tg_send_message

from .service import (
    RapidOperationOutcome,
    RapidTaskPage,
    build_config_check_text,
    cancel_rapid_task,
    list_rapid_tasks,
    retry_rapid_task,
)


def _rapid_cb_prefix() -> str:
    from importlib import import_module

    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)


async def process_rapid_callback(cb: dict[str, Any]) -> None:
    cb_id = str((cb or {}).get("id") or "").strip()
    message = (cb or {}).get("message") or {}
    chat = (message or {}).get("chat") or {}
    chat_id = int((chat or {}).get("id") or 0)
    message_id = int((message or {}).get("message_id") or 0)
    action, arg = _parse_action(cb)

    await tg_answer_callback(cb_id, "")

    if action in {"list", "failed"}:
        status = _normalize_status(arg if action == "list" else "failed")
        page = await list_rapid_tasks(status=status)
        await tg_edit_message_kb(chat_id, message_id, _format_task_page(page, status=status), reply_markup=_task_page_keyboard(page))
        return
    if action == "retry":
        outcome = await retry_rapid_task(arg or "")
        await tg_send_message(chat_id, _format_operation_outcome(outcome, ok_prefix="✅ 已请求重试", fail_prefix="❌ 重试失败"))
        return
    if action == "cancel":
        outcome = await cancel_rapid_task(arg or "")
        await tg_send_message(chat_id, _format_operation_outcome(outcome, ok_prefix="✅ 已请求取消", fail_prefix="❌ 取消失败"))
        return
    if action == "config":
        await tg_send_message(chat_id, await build_config_check_text())
        return
    if action == "new":
        await tg_send_message(chat_id, "➕ 请发送支持的网盘分享链接，或使用 /rapid <链接>；可追加 dir=<cid>。")
        return
    if action == "dir":
        await tg_send_message(chat_id, "📂 目标目录沿用离线下载默认目录；可在 /lixian 中修改，单次提交可追加 dir=<cid>。")
        return
    if action == "help":
        await tg_send_message(chat_id, "❓ 发送 /rapid <分享链接> 创建秒传任务。支持 quark/uc/baidu/123/189/xunlei/pikpak，115 链接需显式 /rapid。")
        return
    await tg_send_message(chat_id, "未识别按钮操作")


def _parse_action(cb: dict[str, Any]) -> tuple[str, str | None]:
    data = str((cb or {}).get("data") or "")
    prefix = _rapid_cb_prefix()
    rest = data[len(prefix) :] if data.startswith(prefix) else data
    parts = rest.split(":", 1)
    action = parts[0].strip()
    arg = parts[1].strip() if len(parts) > 1 else None
    return action, arg


def _normalize_status(value: str | None) -> str | None:
    raw = str(value or "").strip().lower()
    if raw in {"", "all"}:
        return None
    return raw


def _format_task_page(page: RapidTaskPage, *, status: str | None) -> str:
    title = "❌ 失败任务" if status == "failed" else "📋 秒传任务列表"
    lines = [title]
    if page.error_code:
        lines.extend(["", "❌ 任务列表读取失败", f"错误码：{page.error_code}", f"原因：{page.error_message or '请稍后重试'}"])
        return "\n".join(lines).strip()
    if not page.tasks:
        lines.append("\n暂无任务。")
        return "\n".join(lines).strip()
    lines.append("")
    for item in page.tasks:
        short_id = item.task_id[:18] + "…" if len(item.task_id) > 19 else item.task_id
        line = f"- {short_id}｜{item.provider}｜{item.status}｜{item.updated_at}"
        if item.error_code:
            line += f"｜{item.error_code}"
        if item.error_message:
            line += f"：{item.error_message[:80]}"
        lines.append(line)
    return "\n".join(lines).strip()


def _task_page_keyboard(page: RapidTaskPage) -> dict[str, Any]:
    prefix = _rapid_cb_prefix()
    rows: list[list[dict[str, str]]] = [
        [
            {"text": "全部", "callback_data": f"{prefix}list:all"},
            {"text": "进行中", "callback_data": f"{prefix}list:running"},
            {"text": "成功", "callback_data": f"{prefix}list:success"},
            {"text": "失败", "callback_data": f"{prefix}list:failed"},
        ]
    ]
    for item in page.tasks[:8]:
        if item.status == "failed":
            rows.append([{"text": f"🔁 重试 {item.task_id}", "callback_data": f"{prefix}retry:{item.task_id}"}])
        elif item.status in {"pending", "detecting", "probing_native", "receiving", "resolving_openlist", "preflighting", "hashing", "rapiding", "uploading"}:
            rows.append([{"text": f"⛔ 取消 {item.task_id}", "callback_data": f"{prefix}cancel:{item.task_id}"}])
    rows.append([{"text": "⬅️ 返回", "callback_data": "tgm:go:rapid"}])
    return {"inline_keyboard": rows}


def _format_operation_outcome(outcome: RapidOperationOutcome, *, ok_prefix: str, fail_prefix: str) -> str:
    if outcome.ok:
        return f"{ok_prefix}：{outcome.task_id or '-'}（{outcome.status or 'pending'}）"
    return f"{fail_prefix}\n错误码：{outcome.error_code or 'NETDISK_RAPID_TASK_FAILED'}\n原因：{outcome.error_message or '请稍后重试'}"
