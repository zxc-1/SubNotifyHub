from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from importlib import import_module
from typing import Any

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb, tg_send_message

from . import pick_jobs
from .service import (
    RapidNotice,
    RapidOperationOutcome,
    RapidTaskPage,
    build_config_check_text,
    cancel_rapid_task,
    confirm_rapid_task,
    list_rapid_tasks,
    probe_rapid_share,
    retry_rapid_task,
    schedule_rapid_task_terminal_notification_for_id,
)
from .views import build_picker_keyboard, build_picker_text

biz = get_biz_logger(__name__)

# 选择清单（picker）回调动作：token 存于 pick_jobs，callback_data 只带短 token[:idx]。
# dcfm/dcxl：bridge（夸克/UC）整目录「整传」的确认/取消——整传前先只读展开预览再确认，避免盲提交。
_PICKER_ACTIONS = frozenset({"pick", "dall", "din", "pup", "ppage", "pall", "pclr", "go", "pcancel", "dcfm", "dcxl"})


def _rapid_cb_prefix() -> str:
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
        if outcome.ok and outcome.task_id:
            await schedule_rapid_task_terminal_notification_for_id(chat_id, outcome.task_id)
        return
    if action == "cancel":
        outcome = await cancel_rapid_task(arg or "")
        await tg_send_message(chat_id, _format_operation_outcome(outcome, ok_prefix="✅ 已请求取消", fail_prefix="❌ 取消失败"))
        return
    if action == "confirm":
        outcome = await confirm_rapid_task(arg or "")
        await _strip_confirm_keyboard(chat_id, message_id)
        await tg_send_message(chat_id, _format_operation_outcome(outcome, ok_prefix="✅ 已确认，继续处理", fail_prefix="❌ 确认失败"))
        if outcome.ok and outcome.task_id:
            # 确认后任务恢复执行，重挂 watcher 以便推送最终结果（或下一个确认点）。
            await schedule_rapid_task_terminal_notification_for_id(chat_id, outcome.task_id)
        return
    if action in _PICKER_ACTIONS:
        await _handle_picker_action(action, arg, chat_id=chat_id, message_id=message_id)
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
        await tg_send_message(chat_id, "❓ 发送 /rapid <分享链接> 创建秒传任务。支持 quark/uc/baidu/123/189/xunlei/pikpak/aliyun 分享链接。")
        return
    await tg_send_message(chat_id, "未识别按钮操作")


async def _strip_confirm_keyboard(chat_id: int, message_id: int) -> None:
    """确认后移除原确认消息的按钮，防止用户重复点击（best-effort，编辑失败不影响主流程）。"""
    if not message_id:
        return
    try:
        await tg_edit_message_kb(chat_id, message_id, "✅ 已处理该确认。", reply_markup=None)
    except Exception:
        return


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
        elif item.status in {
            "pending",
            "detecting",
            "probing_native",
            "receiving",
            "resolving_openlist",
            "preflighting",
            "hashing",
            "rapiding",
            "uploading",
            "moving",
        }:
            rows.append([{"text": f"⛔ 取消 {item.task_id}", "callback_data": f"{prefix}cancel:{item.task_id}"}])
    rows.append([{"text": "⬅️ 返回", "callback_data": "tgm:go:rapid"}])
    return {"inline_keyboard": rows}


def _format_operation_outcome(outcome: RapidOperationOutcome, *, ok_prefix: str, fail_prefix: str) -> str:
    if outcome.ok:
        return f"{ok_prefix}：{outcome.task_id or '-'}（{outcome.status or 'pending'}）"
    return f"{fail_prefix}\n错误码：{outcome.error_code or 'NETDISK_RAPID_TASK_FAILED'}\n原因：{outcome.error_message or '请稍后重试'}"


def _parse_picker_arg(arg: str | None) -> tuple[str, int | None]:
    """选择清单 callback 参数：token 或 token:index。"""
    parts = str(arg or "").split(":", 1)
    token = parts[0].strip()
    if len(parts) > 1 and parts[1].strip().lstrip("-").isdigit():
        return token, int(parts[1].strip())
    return token, None


def _picker_open(token: str) -> bool:
    """会话还在、也没人在提交：await 之后改选择态或重画清单前都要再看一眼。"""
    job = pick_jobs.get_pick_job(token)
    return job is not None and not job.claimed


async def _rerender_picker(chat_id: int, message_id: int, token: str) -> None:
    """重新探测当前浏览层并刷新选择清单键盘（勾选态/分页/面包屑变化后调用）。"""

    job = pick_jobs.get_pick_job(token)
    if job is None:
        await tg_edit_message_kb(chat_id, message_id, "⚠️ 选择会话已过期，请重新发送分享链接。", reply_markup=None)
        return
    probe = await probe_rapid_share(job.url, password=job.password, cid=job.cwd_ref)
    if not _picker_open(token):
        # 探测期间有人点了提交 / 取消：这条消息已经归回执或取消提示，不能再画回清单
        return
    if not probe.ok or probe.listing is None:
        await tg_edit_message_kb(
            chat_id,
            message_id,
            f"❌ 分享内容读取失败\n错误码：{probe.error_code or 'NETDISK_RAPID_TASK_FAILED'}\n原因：{probe.error_message or '请稍后重试'}",
            reply_markup=None,
        )
        return
    await tg_edit_message_kb(chat_id, message_id, build_picker_text(job, probe.listing), reply_markup=build_picker_keyboard(job, probe.listing))


async def _resolve_entry_ref(token: str, index: int | None) -> tuple[str | None, bool, str]:
    """按当前层索引解析出对应条目的 ref/是否目录/名称。"""

    job = pick_jobs.get_pick_job(token)
    if job is None or index is None:
        return None, False, ""
    probe = await probe_rapid_share(job.url, password=job.password, cid=job.cwd_ref)
    entries = tuple(getattr(probe.listing, "entries", ()) or ()) if probe.ok else ()
    if index < 0 or index >= len(entries):
        return None, False, ""
    entry = entries[index]
    return entry.ref, bool(entry.is_dir), str(entry.name or "")


# 纯导航动作（改 job 状态后重渲染当前层，不提交任务）。
_PICKER_NAV_ACTIONS = frozenset({"pick", "din", "pup", "ppage", "pall", "pclr"})
# 整传确认提示上的两个按钮：等待确认期间只处理它们。
_DIR_CONFIRM_ACTIONS = frozenset({"dcfm", "dcxl"})


async def _handle_picker_action(action: str, arg: str | None, *, chat_id: int, message_id: int) -> None:
    token, index = _parse_picker_arg(arg)
    job = pick_jobs.get_pick_job(token)
    if job is None:
        await _reply_session_gone(chat_id, message_id, token)
        return
    if job.claimed:
        # 正在提交：这一下不处理（取消也不行，提交已经发出去了），消息马上会换成提交结果
        return
    if action == "dcfm" and not job.pending_dir_ref:
        # 整传已经取消（消息已经回到选择清单）以后才到的「确认整传」：不提交，也不改消息
        return
    if job.pending_dir_ref and action not in _DIR_CONFIRM_ACTIONS:
        # 整传确认提示在等用户点：旧清单上排队的点击不处理。勾选 / 翻页会把清单画回来盖掉确认提示，
        # 「提交」会把勾选的文件交出去，用户以为在确认整传
        return
    submitter = _SUBMITTERS.get(action)
    if submitter is not None:
        if pick_jobs.claim_pick_job(token):
            await submitter(token, index, chat_id, message_id)
        return
    if action in _PICKER_NAV_ACTIONS:
        await _apply_picker_navigation(action, token, index)
        if _picker_open(token):
            await _rerender_picker(chat_id, message_id, token)
        return
    if action == "pcancel":
        pick_jobs.finish_pick_job(token)
        await tg_edit_message_kb(chat_id, message_id, "❌ 已取消选择。", reply_markup=None)
        return
    if action == "dcxl":
        # 取消整传回到选择清单（会话还在），可以改成逐个勾选；以前只剩一句「❌ 已取消整传。」，想换个选法只能重发链接
        pick_jobs.clear_pending_dir(token)
        await _rerender_picker(chat_id, message_id, token)
        return


async def _reply_session_gone(chat_id: int, message_id: int, token: str) -> None:
    """会话不在了。自己结束的（已提交 / 已取消）：这一下是晚到的重复点击，消息已经是结果，不再改；
    过期清掉 / 重启丢了的：提示重新发链接。"""
    if pick_jobs.pick_job_finished(token):
        return
    await tg_edit_message_kb(chat_id, message_id, "⚠️ 选择会话已过期，请重新发送分享链接。", reply_markup=None)


_INTERRUPTED_SUBMIT_TEXT = "⚠️ 提交途中服务停止：不确定有没有交给网盘。先到网盘里看看，没有再重新发送分享链接。"


async def _claimed_call(token: str, call: Awaitable[Any], *, chat_id: int, message_id: int) -> Any:
    """跑占住会话后的那次服务调用；抛异常说明没提交成功，放开会话让用户能再点一次。

    被取消（只有服务停止时才会）不一样：提交可能已经交给网盘了，放开会话的话排队的点击会再提交一次。
    这时按已结束处理，把清单改成「不确定」（只编辑一次、不改发，不拖慢停机），取消照常往上抛。
    整传那一步也这样处理：多数来源只是只读预览，但挂载路径的来源会直接提交，事先分不出来；
    预览被打断的代价只是重发一次链接（会话本来就只在内存里，重启后也没了）。
    """
    try:
        return await call
    except asyncio.CancelledError:
        pick_jobs.finish_pick_job(token)
        try:
            await tg_edit_message_kb(chat_id, message_id, _INTERRUPTED_SUBMIT_TEXT, reply_markup=None)
        except Exception as exc:
            biz.warn_once("⚠️ 秒传提交途中停服，改写选择清单失败：会话已结束。建议：到网盘确认有没有提交，没有再重发分享链接。", exc=exc)
        raise
    except BaseException:
        pick_jobs.release_pick_job(token)
        raise


def _receipt_module() -> Any:
    return import_module("tg_bot.common.receipt")


async def _deliver_picker_receipt(chat_id: int, message_id: int, text: str) -> None:
    """提交结果写进选择清单那条消息并去掉按钮；编辑结果说不准时改发一条并删掉清单，免得用户以为没提交。"""

    async def _edit() -> Any:
        return await tg_edit_message_kb(chat_id, message_id, text, reply_markup=None)

    await _receipt_module().deliver_receipt(chat_id=chat_id, message_id=message_id, text=text, edit=_edit, scope="rapid.picker")


async def _finish_submission(token: str, chat_id: int, message_id: int, outcome: str) -> None:
    if isinstance(outcome, RapidNotice):
        # 还没交给网盘（没勾文件 / 预览不出东西 / 运行时没就绪）：清单留着能接着选，提示另发一条
        pick_jobs.release_pick_job(token)
        await tg_send_message(chat_id, outcome)
        return
    # 交给网盘了，成功失败都结束会话（失败时可能已经建了一部分任务，不能让人原样再交一次）；
    # 先记下结束，晚到的点击就不会改消息；再用真实结果替换清单并去掉按钮，免得失败时还显示「已提交」
    pick_jobs.finish_pick_job(token)
    await _deliver_picker_receipt(chat_id, message_id, outcome)


async def _submit_go(token: str, _index: int | None, chat_id: int, message_id: int) -> None:
    from . import service

    outcome = await _claimed_call(token, service.submit_rapid_selection(token, dir_index=None), chat_id=chat_id, message_id=message_id)
    await _finish_submission(token, chat_id, message_id, outcome)


async def _submit_confirmed_directory(token: str, _index: int | None, chat_id: int, message_id: int) -> None:
    from . import service

    outcome = await _claimed_call(token, service.submit_confirmed_rapid_directory(token), chat_id=chat_id, message_id=message_id)
    await _finish_submission(token, chat_id, message_id, outcome)


async def _submit_whole_directory(token: str, index: int | None, chat_id: int, message_id: int) -> None:
    # 目录「整传」：bridge 先只读展开预览 + 确认键盘（不立即提交）；dynamic/native 直提。
    from . import service

    text, keyboard = await _claimed_call(
        token, service.preview_or_submit_rapid_directory(token, index if index is not None else -1), chat_id=chat_id, message_id=message_id
    )
    if keyboard is not None:
        # 只出了确认提示，还没提交：提示写进原消息以后再放开会话，等用户确认（写之前放开，旧清单还能被点）
        shown: Any = None
        try:
            shown = await tg_edit_message_kb(chat_id, message_id, text, reply_markup=keyboard)
        finally:
            if shown is not True:
                # 确认提示没确认写进消息：用户看到的可能还是清单，不能因为「在等确认」让清单点不动（等确认期间清单按钮不处理）
                pick_jobs.clear_pending_dir(token)
            pick_jobs.release_pick_job(token)
        return
    await _finish_submission(token, chat_id, message_id, text)


_SUBMITTERS: dict[str, Callable[[str, int | None, int, int], Awaitable[None]]] = {
    "go": _submit_go,
    "dcfm": _submit_confirmed_directory,
    "dall": _submit_whole_directory,
}


async def _apply_picker_navigation(action: str, token: str, index: int | None) -> None:
    """执行一个纯导航动作对 pick job 的状态变更（调用方负责随后重渲染）。"""
    # pick / din / pall 要先探测：探测期间可能有人点了提交或取消，改选择态之前再看一眼会话
    if action == "pick":
        ref, is_dir, _name = await _resolve_entry_ref(token, index)
        if ref and not is_dir and _picker_open(token):
            pick_jobs.toggle_selection(token, ref)
        return
    if action == "din":
        ref, is_dir, name = await _resolve_entry_ref(token, index)
        if ref and is_dir and _picker_open(token):
            pick_jobs.enter_directory(token, ref, label=name)
        return
    if action == "pup":
        pick_jobs.go_up(token)
        return
    if action == "ppage":
        if index is not None:
            pick_jobs.set_page(token, index)
        return
    if action == "pall":
        await _select_all_current_page(token)
        return
    if action == "pclr":
        pick_jobs.clear_selection(token)
        return


async def _select_all_current_page(token: str) -> None:
    from .views import _PICK_PAGE_SIZE

    job = pick_jobs.get_pick_job(token)
    if job is None:
        return
    probe = await probe_rapid_share(job.url, password=job.password, cid=job.cwd_ref)
    if not _picker_open(token):
        return
    entries = tuple(getattr(probe.listing, "entries", ()) or ()) if probe.ok else ()
    start = max(0, int(job.page)) * _PICK_PAGE_SIZE
    for entry in entries[start : start + _PICK_PAGE_SIZE]:
        if not entry.is_dir and entry.ref not in job.selected:
            pick_jobs.toggle_selection(token, entry.ref)
