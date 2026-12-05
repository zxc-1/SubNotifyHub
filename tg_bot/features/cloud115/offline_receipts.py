from __future__ import annotations

import re
from collections import OrderedDict, defaultdict, deque
from importlib import import_module
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger
from tg_bot.common.outmsg import TgOutMessage

from .extract import _extract_magnet_btih, _offline_key, _offline_title_and_brief, _short_hash
from .flow_types import Cloud115OfflineCommand, Cloud115OfflineState
from .offline_submit_flow import UNCERTAIN_SUBMIT_REASON, failed_reason_group, magnet_btih_snippet
from .templates import _copy_link_kb, _render_magnet_receipt_card

biz = get_biz_logger(__name__)


def _dup_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.C115_DUP)


def _ordered_events(command: Cloud115OfflineCommand, state: Cloud115OfflineState) -> List[Dict[str, Any]]:
    dedup_result = state.dedup_result
    if dedup_result and dedup_result.events:
        return list(dedup_result.events)
    return [{"url": url, "pre": "submit", "cnt": 1} for url in command.urls]


def _dedup_prompt_keyboard(
    *,
    url: str,
    chat_id: int,
    user_id: int,
    token: str,
    extra_rows: Optional[List[List[Dict[str, str]]]] = None,
) -> Dict[str, Any]:
    base_rows = extra_rows or []
    if token:
        prefix = _dup_cb_prefix()
        base_rows = [
            [
                {"text": "⏭️ 跳过", "callback_data": f"{prefix}skip:{token}"},
                {"text": "✅ 仍然提交", "callback_data": f"{prefix}force:{token}"},
            ]
        ] + base_rows
    return _copy_link_kb(url, chat_id, user_id, extra_rows=base_rows)


def _build_small_batch_receipts(command: Cloud115OfflineCommand, state: Cloud115OfflineState) -> List[TgOutMessage]:
    succeeded_by_key: Dict[str, deque[Dict[str, str]]] = defaultdict(deque)
    for item in state.succeeded:
        key = str(item.get("key") or "").strip() or _offline_key(str(item.get("submit_url") or item.get("url") or ""))
        if key:
            succeeded_by_key[key].append(item)

    failed_by_key: Dict[str, deque[str]] = defaultdict(deque)
    for url, reason in state.failed:
        key = _offline_key(str(url or ""))
        if key:
            failed_by_key[key].append(str(reason or ""))

    out: List[TgOutMessage] = []
    for event in _ordered_events(command, state):
        url = str(event.get("url") or "").strip()
        pre = str(event.get("pre") or "submit")
        cnt = int(event.get("cnt") or 0)
        token = str(event.get("token") or "")
        key = str(event.get("key") or "").strip() or _offline_key(url)
        title, brief = _offline_title_and_brief(url)
        dedup_text = "首次" if (not cnt or cnt <= 1) else f"重复第{cnt}次"

        if pre == "prompt":
            out.append(
                TgOutMessage(
                    text=_render_magnet_receipt_card(
                        top1=f"❓ 检测到重复离线链接（第{cnt}次）",
                        top2=f"📁 目录：{state.label}\n请选择是否仍然提交：",
                        title=title,
                        title_or_guess=title or brief,
                        url=url,
                        chat_id=command.chat_id,
                        user_id=int(command.user_id or 0),
                        dedup_text=(f"第{cnt}次待确认" if cnt > 0 else "待确认"),
                    ),
                    reply_markup=_dedup_prompt_keyboard(
                        url=url,
                        chat_id=command.chat_id,
                        user_id=int(command.user_id or 0),
                        token=token,
                    ),
                )
            )
            continue

        if key and failed_by_key.get(key):
            reason = failed_by_key[key].popleft() or "失败"
            out.append(
                TgOutMessage(
                    text=_render_magnet_receipt_card(
                        top1="⚠️ 提交结果不确定" if reason == UNCERTAIN_SUBMIT_REASON else "❌ 离线提交失败",
                        top2=f"📁 目录：{state.label}\n⚠️ 原因：{reason}",
                        title=title,
                        title_or_guess=title or brief,
                        url=url,
                        chat_id=command.chat_id,
                        user_id=int(command.user_id or 0),
                        dedup_text=dedup_text,
                    ),
                    reply_markup=_copy_link_kb(url, command.chat_id, int(command.user_id or 0)),
                )
            )
            continue

        if pre == "skip":
            if state.dup_persistent and cnt == 2:
                skip_dedup = "第2次已跳过"
                top2 = "🧾 第2次重复，已自动跳过"
            else:
                skip_dedup = f"{state.dup_window_min}分钟内重复" if state.dup_window_min > 0 else "重复已跳过"
                top2 = "🧾 重复提交，已跳过"
            out.append(
                TgOutMessage(
                    text=_render_magnet_receipt_card(
                        top1="⏭️ 已跳过重复链接",
                        top2=f"📁 目录：{state.label}\n{top2}",
                        title=title,
                        title_or_guess=title or brief,
                        url=url,
                        chat_id=command.chat_id,
                        user_id=int(command.user_id or 0),
                        dedup_text=skip_dedup,
                    ),
                    reply_markup=_copy_link_kb(url, command.chat_id, int(command.user_id or 0)),
                )
            )
            continue

        if key and succeeded_by_key.get(key):
            item = succeeded_by_key[key].popleft()
            display_title = str(item.get("title") or "").strip() or (title or "").strip() or (brief or "").strip()
            task_hint = str(item.get("task_hint") or "").strip() or "已进入队列"
            out.append(
                TgOutMessage(
                    text=_render_magnet_receipt_card(
                        top1="✅ 已提交离线任务",
                        top2=f"📁 目录：{state.label}\n➕ 已创建离线任务（{task_hint}）",
                        title=display_title,
                        title_or_guess=display_title,
                        url=url,
                        chat_id=command.chat_id,
                        user_id=int(command.user_id or 0),
                        dedup_text=dedup_text,
                    ),
                    reply_markup=_copy_link_kb(url, command.chat_id, int(command.user_id or 0)),
                )
            )
            continue

        out.append(
            TgOutMessage(
                text=_render_magnet_receipt_card(
                    top1="ℹ️ 已处理",
                    top2=f"📁 目录：{state.label}",
                    title=title,
                    title_or_guess=title or brief,
                    url=url,
                    chat_id=command.chat_id,
                    user_id=int(command.user_id or 0),
                    dedup_text="-",
                ),
                reply_markup=_copy_link_kb(url, command.chat_id, int(command.user_id or 0)),
            )
        )

    if state.poll_on_submit and state.confirm_msg:
        out.append(TgOutMessage.plain(state.confirm_msg))
    return out


def _summary_head(command: Cloud115OfflineCommand, state: Cloud115OfflineState) -> str:
    dedup_result = state.dedup_result
    skipped = list((dedup_result.skipped if dedup_result else []) or [])
    prompt_infos = list((dedup_result.prompt_infos if dedup_result else []) or [])
    uncertain = sum(1 for _url, reason in state.failed if reason == UNCERTAIN_SUBMIT_REASON)
    stats = [f"✅ 成功：{len(state.succeeded)}", f"❌ 失败：{len(state.failed) - uncertain}"]
    if uncertain:
        stats.append(f"⚠️ 结果不确定：{uncertain}")
    if skipped:
        stats.insert(1, f"🟡 自动跳过(第2次)：{len(skipped)}" if state.dup_persistent else f"🟡 重复：{len(skipped)}")
    if prompt_infos:
        stats.append(f"🟣 待确认(≥3次)：{len(prompt_infos)}")
    return "\n".join([f"📌 离线任务汇总（{len(command.urls)}）", f"📁 目录：{state.label}", "  ".join(stats)])


def _one_line_success(index: int, item: Dict[str, str]) -> str:
    title = str(item.get("title") or "").strip()
    brief = str(item.get("brief") or "").strip()
    url = str(item.get("url") or "").strip()
    head = title or "（未命名）"
    if head.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
        head = brief or magnet_btih_snippet(url) or head

    tag = ""
    try:
        if url.lower().startswith("magnet"):
            btih = _extract_magnet_btih(url)
            tag = _short_hash(btih) if btih else ""
        elif url.lower().startswith("ed2k://"):
            match = re.search(r"\|([0-9a-fA-F]{32})\|/?$", re.sub(r"\s+", "", url))
            if match:
                tag = _short_hash(match.group(1).lower())
        elif brief.lower().startswith("ed2k:"):
            tag = brief.split(" ", 1)[0].replace("ed2k:", "").strip()
    except (AttributeError, ValueError) as e:
        biz.detail(
            "ℹ️ [标签提取]失败：无法从离线链接中提取 BTIH 或 ED2K 哈希标签。"
            "可能原因：URL 格式不规范、正则匹配失败、或哈希值缺失。"
            "影响：成功列表中不会显示简短哈希标签，但不影响任务提交",
            url=url[:50],
            reason=type(e).__name__,
        )
    return f"{index} {head}" + (f" ({tag})" if tag else "")


def _one_line_skipped(index: int, url: str) -> str:
    title, brief = _offline_title_and_brief(url)
    head = (title or "").strip()
    if head.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
        head = (brief or "").strip() or magnet_btih_snippet(url) or head
    return f"{index} {head}"


def _one_line_failed(url: str, reason: str) -> str:
    title, brief = _offline_title_and_brief(url)
    head = (title or "").strip()
    if head.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
        head = (brief or "").strip()
    if (not head) or head.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
        head = magnet_btih_snippet(url) if str(url).lower().startswith("magnet") else (head or "link")
    normalized = (reason or "失败").strip()
    if len(normalized) > 120:
        normalized = normalized[:118] + "…"
    return f"- {head}（{normalized}）"


def _build_summary_receipts(command: Cloud115OfflineCommand, state: Cloud115OfflineState) -> List[TgOutMessage]:
    dedup_result = state.dedup_result
    skipped = list((dedup_result.skipped if dedup_result else []) or [])
    prompt_msgs = list((dedup_result.prompt_msgs if dedup_result else []) or [])

    success_lines: List[str] = [_summary_head(command, state), "", f"✅ 成功列表（{len(state.succeeded)}）"]
    if state.succeeded:
        for index, item in enumerate(state.succeeded, 1):
            success_lines.append(_one_line_success(index, item))
    else:
        success_lines.append("（空）")
    if skipped:
        success_lines.append("")
        success_lines.append(f"{'🟡 自动跳过(第2次)' if state.dup_persistent else '🟡 重复已跳过'}（{len(skipped)}）")
        for index, url in enumerate(skipped, 1):
            success_lines.append(_one_line_skipped(index, url))
    if prompt_msgs:
        success_lines.append("")
        success_lines.append(f"🟣 有 {len(prompt_msgs)} 条重复链接需要确认（第 3 次起），见下方按钮。")

    out = [TgOutMessage.plain("\n".join(success_lines).strip())]
    if state.failed:
        grouped: "OrderedDict[str, List[Tuple[str, str]]]" = OrderedDict()
        for url, reason in state.failed:
            group_key, normalized = failed_reason_group(reason)
            grouped.setdefault(group_key, []).append((url, normalized))
        circled = ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩"]
        failed_lines: List[str] = [_summary_head(command, state), "", f"❌ 失败列表（{len(state.failed)}）", ""]
        for index, (group_key, items) in enumerate(grouped.items()):
            prefix = circled[index] if index < len(circled) else f"{index + 1}."
            failed_lines.append(f"{prefix} {group_key}" if len(grouped) > 1 else group_key)
            for url, reason in items:
                failed_lines.append(_one_line_failed(url, reason))
            failed_lines.append("")
        failed_lines.append("💡 建议：磁力用代码块或 txt 发送，避免断行/空格/符号污染。")
        out.append(TgOutMessage.plain("\n".join(failed_lines).strip()))
    if state.poll_on_submit and state.confirm_msg:
        out.append(TgOutMessage.plain(state.confirm_msg))
    out.extend(prompt_msgs)
    return out


def build_offline_receipts(command: Cloud115OfflineCommand, state: Cloud115OfflineState) -> List[TgOutMessage]:
    dedup_result = state.dedup_result
    if dedup_result and dedup_result.early_msgs:
        return list(dedup_result.early_msgs)
    if len(command.urls) <= 3:
        return _build_small_batch_receipts(command, state)
    return _build_summary_receipts(command, state)
