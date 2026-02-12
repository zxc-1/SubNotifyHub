from __future__ import annotations

"""Deduplication pre-processing for Cloud115 offline submit.

This module centralizes dedup logic used before submitting offline tasks:

- Persistent count-based dedup (DB-backed):
  - 1st time: submit
  - 2nd time: auto-skip
  - 3rd+ times: prompt user (inline buttons)

- Time-window dedup (DB-backed TTL):
  - Skip if the same link was submitted within the configured minutes.

It returns a `DedupResult` that preserves the original order via `events`.
"""
import logging
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


import asyncio
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from tg_bot.common.outmsg import TgOutMessage

from tg_bot.storage import (
    init_db,
    offline_seen_bump,
    cleanup_pending_offline_dup,
    create_pending_offline_dup,
    offline_dedup_filter_new,
    offline_dedup_purge,
)

from .extract import _offline_key, _offline_title_and_brief
from .templates import _copy_link_kb, _render_magnet_receipt_card


@dataclass
class DedupResult:
    filtered: List[str]
    skipped: List[str]
    events: List[Dict[str, Any]]
    prompt_infos: List[Dict[str, Any]]
    prompt_msgs: List[TgOutMessage]
    early_msgs: Optional[List[TgOutMessage]] = None


async def apply_dedup(
    *,
    urls: List[str],
    chat_id: int,
    user_id: int,
    label: str,
    dup_persistent: bool,
    dup_window_min: int,
    dup_cb_prefix: str,
    wp_path_id_override: Optional[int],
) -> DedupResult:
    """Apply dedup strategy and return a DedupResult.

    The returned `early_msgs` is set when there's nothing to submit immediately
    (only skips and/or confirmation prompts).
    """

    filtered: List[str] = []
    skipped: List[str] = []
    prompt_infos: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []

    if dup_persistent:
        try:
            await asyncio.to_thread(init_db)
            await asyncio.to_thread(cleanup_pending_offline_dup, max_age_seconds=1800)
        except (RuntimeError, OSError) as e:
            # Best-effort init
            biz.detail(
                "ℹ️ [数据库初始化]失败：无法初始化离线去重数据库。"
                "可能原因：数据库文件损坏、权限不足、或磁盘空间不足。"
                "影响：去重功能可能无法正常工作，可能出现重复提交",
                reason=type(e).__name__
            )

        now_ts = time.time()
        keys = [_offline_key(u) for u in urls]
        try:
            counts = await asyncio.to_thread(offline_seen_bump, keys, now=now_ts)
        except (RuntimeError, OSError) as e:
            biz.warning(
                "⚠️ [离线去重计数]失败：无法更新离线链接的提交计数。"
                "可能原因：数据库锁定、写入失败、或数据库连接异常。"
                "影响：所有链接将被视为首次提交，去重功能失效",
                reason=type(e).__name__
            )
            counts = [1] * len(urls)

        wp_store: Optional[int] = None
        try:
            if wp_path_id_override is not None and int(wp_path_id_override) > 0:
                wp_store = int(wp_path_id_override)
        except (ValueError, TypeError) as e:
            biz.detail(
                "ℹ️ [存储目录 ID 转换]失败：无法将指定的目录 ID 转换为整数。"
                "可能原因：传入了非数字字符串、None 值、或其他无效类型。"
                "影响：去重记录不会关联到特定目录，可能影响跨目录去重准确性",
                input=wp_path_id_override, reason=type(e).__name__
            )
            wp_store = None

        for u, kkey, cnt in zip(urls, keys, counts):
            n = int(cnt or 0)
            if n <= 1:
                filtered.append(u)
                events.append({"url": u, "pre": "submit", "cnt": n, "key": kkey})
                continue
            if n == 2:
                skipped.append(u)
                events.append({"url": u, "pre": "skip", "cnt": n, "key": kkey})
                continue

            token = await asyncio.to_thread(
                create_pending_offline_dup,
                chat_id=chat_id,
                user_id=int(user_id or 0),
                url=u,
                key=kkey,
                cnt=n,
                wp_path_id=wp_store,
            )
            title, brief = _offline_title_and_brief(u)
            msg_text = "\n".join(
                [
                    x
                    for x in [
                        f"♻️ 检测到重复离线链接（第{n}次）：",
                        f"{title}",
                        f"（{brief}）" if brief else "",
                        "是否跳过？",
                    ]
                    if x
                ]
            ).strip()
            msg = TgOutMessage(
                text=msg_text,
                reply_markup={
                    "inline_keyboard": [
                        [
                            {"text": "⏭️ 跳过", "callback_data": f"{dup_cb_prefix}skip:{token}"},
                            {"text": "✅ 仍然提交", "callback_data": f"{dup_cb_prefix}force:{token}"},
                        ]
                    ]
                },
            )
            prompt_infos.append(
                {
                    "url": u,
                    "key": kkey,
                    "cnt": n,
                    "token": token,
                    "title": title,
                    "brief": brief,
                    "msg": msg,
                }
            )
            events.append({"url": u, "pre": "prompt", "cnt": n, "key": kkey})

        prompt_msgs = [p["msg"] for p in prompt_infos]

        if not filtered:
            # Nothing to submit right now, only skips + confirmations.
            if len(urls) <= 3:
                from collections import deque

                prompt_q: Dict[str, deque] = {}
                for p in prompt_infos:
                    kk = str(p.get("key") or "") or _offline_key(str(p.get("url") or ""))
                    prompt_q.setdefault(kk, deque()).append(p)

                out_msgs: List[TgOutMessage] = []
                for ev in events:
                    uu = str(ev.get("url") or "")
                    pre = str(ev.get("pre") or "")
                    kk = str(ev.get("key") or "") or _offline_key(uu)

                    if pre == "skip":
                        t0, b0 = _offline_title_and_brief(uu)
                        out_msgs.append(
                            TgOutMessage(
                                text=_render_magnet_receipt_card(
                                    top1="⏭️ 已跳过重复链接",
                                    top2=f"📁 目录：{label}\n🧾 第2次重复，已自动跳过",
                                    title=t0,
                                    title_or_guess=t0 or b0,
                                    url=uu,
                                    chat_id=chat_id,
                                    user_id=int(user_id or 0),
                                    dedup_text="第2次已跳过",
                                ),
                                reply_markup=_copy_link_kb(uu, chat_id, int(user_id or 0)),
                            )
                        )
                        continue

                    if pre == "prompt":
                        p = None
                        dq = prompt_q.get(kk)
                        if dq:
                            p = dq.popleft()
                        cnt = int((p or {}).get("cnt") or ev.get("cnt") or 3)
                        title = str((p or {}).get("title") or "")
                        brief = str((p or {}).get("brief") or "")
                        if not title:
                            title, brief = _offline_title_and_brief(uu)

                        confirm_row = [
                            {"text": "⏭️ 跳过", "callback_data": f"{dup_cb_prefix}skip:{(p or {}).get('token', '')}"},
                            {"text": "✅ 仍然提交", "callback_data": f"{dup_cb_prefix}force:{(p or {}).get('token', '')}"},
                        ]
                        kb = {"inline_keyboard": [confirm_row]}
                        try:
                            copy_kb = _copy_link_kb(uu, chat_id, int(user_id or 0))
                            if isinstance(copy_kb, dict) and copy_kb.get("inline_keyboard"):
                                kb["inline_keyboard"].extend(copy_kb["inline_keyboard"])
                        except (ValueError, TypeError, KeyError) as e:
                            biz.detail(
                                "ℹ️ [复制链接按钮生成]失败：无法为离线链接生成复制按钮。"
                                "可能原因：URL 格式异常、参数缺失、或按钮模板错误。"
                                "影响：用户无法通过按钮快速复制链接，但不影响核心功能",
                                url=uu[:50], reason=type(e).__name__
                            )

                        out_msgs.append(
                            TgOutMessage(
                                text=_render_magnet_receipt_card(
                                    top1=f"♻️ 检测到重复离线链接（第{cnt}次）",
                                    top2=f"📁 目录：{label}\n🟣 第{cnt}次重复，需要确认",
                                    title=title,
                                    title_or_guess=title or brief,
                                    url=uu,
                                    chat_id=chat_id,
                                    user_id=int(user_id or 0),
                                    dedup_text=f"第{cnt}次，需要确认",
                                ),
                                reply_markup=kb,
                            )
                        )
                        continue

                if not out_msgs:
                    return DedupResult(
                        filtered=filtered,
                        skipped=skipped,
                        events=events,
                        prompt_infos=prompt_infos,
                        prompt_msgs=prompt_msgs,
                        early_msgs=prompt_msgs,
                    )
                return DedupResult(
                    filtered=filtered,
                    skipped=skipped,
                    events=events,
                    prompt_infos=prompt_infos,
                    prompt_msgs=prompt_msgs,
                    early_msgs=out_msgs,
                )

            head = "\n".join(
                [
                    f"ℹ️ 本次 {len(urls)} 条链接：新 0  🟡 自动跳过(第2次) {len(skipped)}  🟣 待确认(≥3次) {len(prompt_infos)}",
                    "（计数去重已开启：第 2 次自动跳过，第 3 次起需要确认）",
                ]
            )
            msgs: List[TgOutMessage] = [TgOutMessage.plain(head)]

            def _chunks(seq: List[str], size: int = 5):
                for i in range(0, len(seq), size):
                    yield i, seq[i : i + size]

            def _fmt_url_chunk(start: int, chunk: List[str]) -> str:
                lines2: List[str] = []
                for off, uu in enumerate(chunk):
                    idx = start + off + 1
                    t, b = _offline_title_and_brief(uu)
                    title2 = (t or "").strip() or "link"
                    brief2 = (b or "").strip()
                    lines2.append(f"{idx} {title2}")
                    if brief2:
                        lines2.append(f"（{brief2}）")
                return "\n".join(lines2)

            if skipped and not prompt_infos and len(urls) <= 3:
                out_msgs: List[TgOutMessage] = []
                for uu in skipped:
                    t0, b0 = _offline_title_and_brief(uu)
                    out_msgs.append(
                        TgOutMessage(
                            text=_render_magnet_receipt_card(
                                top1="⏭️ 已跳过重复链接",
                                top2=f"📁 目录：{label}\n🧾 第2次重复，已自动跳过",
                                title=t0,
                                title_or_guess=t0 or b0,
                                url=uu,
                                chat_id=chat_id,
                                user_id=int(user_id or 0),
                                dedup_text="第2次已跳过",
                            ),
                            reply_markup=_copy_link_kb(uu, chat_id, int(user_id or 0)),
                        )
                    )
                return DedupResult(
                    filtered=filtered,
                    skipped=skipped,
                    events=events,
                    prompt_infos=prompt_infos,
                    prompt_msgs=prompt_msgs,
                    early_msgs=out_msgs,
                )

            if skipped:
                total_k = len(skipped)
                for start, chunk in _chunks(skipped, 5):
                    end = min(start + len(chunk), total_k)
                    msgs.append(
                        TgOutMessage.plain(
                            f"🟡 自动跳过(第2次)（{start+1}-{end}/{total_k}）：\n" + _fmt_url_chunk(start, chunk)
                        )
                    )

            msgs.extend(prompt_msgs)
            return DedupResult(
                filtered=filtered,
                skipped=skipped,
                events=events,
                prompt_infos=prompt_infos,
                prompt_msgs=prompt_msgs,
                early_msgs=msgs,
            )

        return DedupResult(
            filtered=filtered,
            skipped=skipped,
            events=events,
            prompt_infos=prompt_infos,
            prompt_msgs=prompt_msgs,
        )

    # Window-level dedup
    if dup_window_min > 0:
        try:
            await asyncio.to_thread(init_db)
        except (RuntimeError, OSError) as e:
            biz.detail(
                "ℹ️ [数据库初始化]失败：无法初始化离线去重数据库。"
                "可能原因：数据库文件损坏、权限不足、或磁盘空间不足。"
                "影响：时间窗口去重功能可能无法正常工作",
                reason=type(e).__name__
            )

        now_ts = time.time()
        ttl = float(dup_window_min) * 60.0
        try:
            await asyncio.to_thread(offline_dedup_purge, now=now_ts, ttl_seconds=ttl)
        except (RuntimeError, OSError) as e:
            biz.detail(
                "ℹ️ [离线去重清理]失败：无法清理过期的去重记录。"
                "可能原因：数据库锁定、删除操作失败、或数据库连接异常。"
                "影响：过期记录会累积，可能影响数据库性能",
                reason=type(e).__name__
            )

        keys2 = [_offline_key(u) for u in urls]
        try:
            mask = await asyncio.to_thread(offline_dedup_filter_new, keys2, now=now_ts, ttl_seconds=ttl)
        except (RuntimeError, OSError) as e:
            biz.warning(
                "⚠️ [离线去重过滤]失败：无法过滤时间窗口内的重复链接。"
                "可能原因：数据库查询失败、连接异常、或数据格式错误。"
                "影响：所有链接将被视为新链接，时间窗口去重功能失效",
                reason=type(e).__name__
            )
            mask = [True] * len(urls)

        for u, is_new in zip(urls, mask):
            if not is_new:
                skipped.append(u)
                events.append({"url": u, "pre": "skip", "cnt": 0, "key": _offline_key(u)})
            else:
                filtered.append(u)
                events.append({"url": u, "pre": "submit", "cnt": 1, "key": _offline_key(u)})
    else:
        filtered = list(urls)
        for u in urls:
            events.append({"url": u, "pre": "submit", "cnt": 1, "key": _offline_key(u)})

    if not filtered:
        if len(urls) <= 3:
            out_msgs: List[TgOutMessage] = []
            use_list = skipped or list(urls)
            for uu in use_list:
                t0, b0 = _offline_title_and_brief(uu)
                if dup_window_min > 0:
                    desc = f"🧾 {dup_window_min}分钟内重复，已忽略"
                    dedup_text = f"{dup_window_min}分钟内重复"
                else:
                    desc = "🧾 重复提交，已忽略"
                    dedup_text = "重复已忽略"
                out_msgs.append(
                    TgOutMessage(
                        text=_render_magnet_receipt_card(
                            top1="⏭️ 已跳过重复链接",
                            top2=f"📁 目录：{label}\n{desc}",
                            title=t0,
                            title_or_guess=t0 or b0,
                            url=uu,
                            chat_id=chat_id,
                            user_id=int(user_id or 0),
                            dedup_text=dedup_text,
                        ),
                        reply_markup=_copy_link_kb(uu, chat_id, int(user_id or 0)),
                    )
                )
            return DedupResult(
                filtered=filtered,
                skipped=skipped,
                events=events,
                prompt_infos=[],
                prompt_msgs=[],
                early_msgs=out_msgs,
            )

        if dup_window_min > 0:
            return DedupResult(
                filtered=filtered,
                skipped=skipped,
                events=events,
                prompt_infos=[],
                prompt_msgs=[],
                early_msgs=[TgOutMessage.plain(f"ℹ️ 本次 {len(urls)} 条链接均为重复提交（{dup_window_min} 分钟内），已忽略。")],
            )
        return DedupResult(
            filtered=filtered,
            skipped=skipped,
            events=events,
            prompt_infos=[],
            prompt_msgs=[],
            early_msgs=[TgOutMessage.plain("ℹ️ 已忽略重复提交。")],
        )

    return DedupResult(
        filtered=filtered,
        skipped=skipped,
        events=events,
        prompt_infos=[],
        prompt_msgs=[],
    )


__all__ = ["DedupResult", "apply_dedup"]
