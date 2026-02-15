"""Cloud115 offline submit flow.

Responsibilities:
- offline URL dedup logic
- submit tasks to Cloud115
- compose receipt messages

This module is extracted from the previous monolithic `service.py`.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from core.cache import kv_cache_get_json_async, kv_cache_set_json_async
from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client
from ports.settings_provider import get_settings
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common.outmsg import TgOutMessage

# storage (persistent dedup)
from tg_bot.storage import (
    cleanup_pending_offline_dup,
    create_pending_offline_dup,
    init_db,
    offline_dedup_filter_new,
    offline_dedup_purge,
    offline_seen_bump,
)

from .extract import (
    _extract_magnet_btih,
    _extract_magnet_btih_with_reason,
    _extract_task_hint_from_resp,
    _offline_key,
    _offline_title_and_brief,
    _short_hash,
)
from .offline_submit_poll import poll_confirm
from .offline_submit_resp import extract_title_from_resp as _extract_title_from_resp
from .persistence import _cloud115_resolve_wp_path_id, _current_dir_label
from .templates import (
    _COPY_CB_PREFIX,
    _copy_link_kb,
    _render_magnet_receipt_card,
)

biz = get_biz_logger(__name__)

# callback prefixes (keep identical to service.py)
_DUP_CB_PREFIX = CBPrefix.C115_DUP


# -----------------------------------------------------------------------------
# Public small helpers (used by callbacks)
# -----------------------------------------------------------------------------

# -----------------------------------------------------------------------------
# Additional helpers imported by the original implementation
# -----------------------------------------------------------------------------

# Keep public alias for copy prefix (used by receipt keyboard composition)
COPY_CB_PREFIX = _COPY_CB_PREFIX

# Some branches reference these globals from the old module namespace
# (kept here to avoid behavior drift)


async def handle_cloud115_offline(
    chat_id: int,
    urls: List[str],
    *,
    wp_path_id_override: Optional[int] = None,
    user_id: int = 0,
) -> List[TgOutMessage]:
    """Create offline tasks in 115 and return user-facing message(s).

    Returns: a list of TgOutMessage.

    Notes:
    - Result list is chunked by 5 items per message for better readability.
    - When CLOUD115_DUP_PERSISTENT is enabled:
        * 1st time: submit
        * 2nd time: auto-skip
        * 3rd+ time: prompt user (inline buttons)
    """
    urls = [u for u in (urls or []) if str(u or "").strip()]
    if not urls:
        return [TgOutMessage.plain("❌ 未识别到离线链接（magnet/ed2k/http(s)/ftp/thunder/qqdl/flashget）")]

    # Safe default label for UI rendering.
    # NOTE: Some branches (e.g. small-batch dedup-only receipts) may render cards
    # before the Cloud115 client is created / directory is resolved. Ensure the
    # variable is always defined to avoid leaving the user with a stuck
    # "正在提交..." placeholder due to an exception.
    label = _current_dir_label()
    if wp_path_id_override is not None:
        try:
            _wp0 = int(wp_path_id_override)
        except (ValueError, TypeError) as e:
            biz.detail("目录 ID 转换失败（已忽略）", input=wp_path_id_override, reason=type(e).__name__)
            _wp0 = 0
        if _wp0 > 0:
            label = f"单次指定目录 (cid={_wp0})"

    # simple throttle to avoid repeated multi-line resend spam (2 seconds)
    # Use persistent kv cache to avoid module-level globals (works across workers).
    try:
        raw_keys = [_offline_key(u) for u in urls]
        digest = hashlib.sha1("|".join(raw_keys).encode("utf-8", errors="ignore")).hexdigest()
        cache_key = f"tg_cloud115:offline_throttle:{digest}"
        now = time.time()
        prev = await kv_cache_get_json_async(cache_key) or {}
        try:
            last = float(prev.get("ts") or 0.0)
        except (ValueError, TypeError) as e:
            biz.detail(
                "ℹ️ [时间戳转换]失败：无法将缓存中的时间戳转换为浮点数。"
                "可能原因：缓存数据损坏、格式异常、或首次运行缓存为空。"
                "影响：节流检查将被跳过，允许本次提交通过",
                input=prev.get("ts"),
                reason=type(e).__name__,
            )
            last = 0.0
        if last and (now - last) < 2.0:
            return [TgOutMessage.plain("ℹ️ 已忽略重复提交（2 秒内）")]
        await kv_cache_set_json_async(cache_key, {"ts": now}, ttl_sec=3)
    except Exception:
        # Best-effort throttle; never block submission.
        biz.detail("cloud115: 节流缓存失败", exc_info=True)

    s = get_settings()
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    if not cookie:
        return [TgOutMessage.plain("❌ 未配置 CLOUD115_COOKIE，请先 /lixian → 115 扫码登录")]

    # Runtime switches
    poll_on_submit = bool(getattr(s, "CLOUD115_POLL_ON_SUBMIT", False))

    # Dedup mode (UI selectable): count / window
    dup_mode = str(getattr(s, "CLOUD115_DUP_MODE", "") or "").strip().lower()
    dup_persistent = bool(getattr(s, "CLOUD115_DUP_PERSISTENT", False))
    if dup_mode in {"count", "counter", "cnt"}:
        dup_persistent = True
    elif dup_mode in {"window", "ttl", "time"}:
        dup_persistent = False

    try:
        dup_window_min = int(getattr(s, "CLOUD115_DUP_WINDOW_MINUTES", 0) or 0)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ [去重窗口配置读取]失败：无法读取 CLOUD115_DUP_WINDOW_MINUTES 配置。"
            "可能原因：配置值不是数字、配置项不存在、或类型转换失败。"
            "影响：将使用默认值 0（禁用时间窗口去重）",
            reason=type(e).__name__,
        )
        dup_window_min = 0

    # Dedup outputs
    filtered: List[str] = []
    skipped: List[str] = []  # auto-skipped (either window dup, or persistent 2nd time)
    # Inline confirmation for 3rd+ times.
    # Keep structured info so we can render per-item receipt cards (<=3)
    # instead of a confusing "统计" header-only message.
    prompts: List[Dict[str, Any]] = []

    events: List[Dict[str, Any]] = []  # preserve original order (for <=3 receipt cards)

    if dup_persistent:
        # Count-based persistent dedup (survives restarts)
        try:
            await asyncio.to_thread(init_db)
            await asyncio.to_thread(cleanup_pending_offline_dup, max_age_seconds=1800)
        except Exception:
            biz.detail("cloud115: 数据库初始化/清理失败", exc_info=True)

        now_ts = time.time()
        keys = [_offline_key(u) for u in urls]
        try:
            counts = await asyncio.to_thread(offline_seen_bump, keys, now=now_ts)
        except Exception:
            biz.fail("cloud115: 离线去重计数失败，允许所有项目通过", exc_info=True)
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
                input=wp_path_id_override,
                reason=type(e).__name__,
            )
            wp_store = None

        for u, kkey, cnt in zip(urls, keys, counts, strict=False):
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
                            {"text": "⏭️ 跳过", "callback_data": f"{_DUP_CB_PREFIX}skip:{token}"},
                            {"text": "✅ 仍然提交", "callback_data": f"{_DUP_CB_PREFIX}force:{token}"},
                        ]
                    ]
                },
            )
            prompts.append({"url": u, "key": kkey, "cnt": n, "token": token, "title": title, "brief": brief, "msg": msg})
            events.append({"url": u, "pre": "prompt", "cnt": n, "key": kkey})

        if not filtered:
            # Nothing to submit right now, only skips + confirmations.
            # For small batches (<=3), prefer per-item receipt cards and avoid
            # the summary header that looks like a "统计卡片".
            if len(urls) <= 3:
                from collections import deque

                prompt_q: Dict[str, deque] = {}
                for p in prompts:
                    kk = str(p.get("key") or "")
                    if not kk:
                        kk = _offline_key(str(p.get("url") or ""))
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
                            {"text": "⏭️ 跳过", "callback_data": f"{_DUP_CB_PREFIX}skip:{(p or {}).get('token', '')}"},
                            {
                                "text": "✅ 仍然提交",
                                "callback_data": f"{_DUP_CB_PREFIX}force:{(p or {}).get('token', '')}",
                            },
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
                                url=uu[:50],
                                reason=type(e).__name__,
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

                # Fallback: if events were empty for some reason, return the raw prompt messages.
                if not out_msgs:
                    return [p["msg"] for p in prompts]
                return out_msgs

            head = "\n".join(
                [
                    f"ℹ️ 本次 {len(urls)} 条链接：新 0  🟡 自动跳过(第2次) {len(skipped)}  🟣 待确认(≥3次) {len(prompts)}",
                    "（计数去重已开启：第 2 次自动跳过，第 3 次起需要确认）",
                ]
            )
            msgs: List[TgOutMessage] = [TgOutMessage.plain(head)]

            def _chunks(seq, size: int = 5):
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

            # If everything is skipped and we have no confirmations, prefer per-item receipt cards
            # (avoids confusing "统计模版" for a single link).
            if skipped and not prompts and len(urls) <= 3:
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
                return out_msgs

            # If we have confirmations (3rd+), and total links are small, prefer per-item cards
            # and suppress the header-only "统计" message.
            if len(urls) <= 3:
                out_msgs2: List[TgOutMessage] = []
                prompt_by_key: Dict[str, List[Dict[str, Any]]] = {}
                for p in prompts:
                    prompt_by_key.setdefault(str(p.get("key") or ""), []).append(p)

                def _pop_prompt_for(ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
                    k = str(ev.get("key") or "")
                    lst = prompt_by_key.get(k) or []
                    if lst:
                        return lst.pop(0)
                    return None

                for ev in events:
                    uu = str(ev.get("url") or "")
                    if ev.get("pre") == "skip":
                        t0, b0 = _offline_title_and_brief(uu)
                        out_msgs2.append(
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

                    if ev.get("pre") == "prompt":
                        pinfo = _pop_prompt_for(ev)
                        if pinfo is None:
                            # Fallback: keep original prompt if mapping fails
                            continue
                        t0 = (pinfo.get("title") or "").strip()
                        b0 = (pinfo.get("brief") or "").strip()
                        n0 = int(pinfo.get("cnt") or ev.get("cnt") or 3)
                        # Merge confirm buttons + copy link button
                        kb = pinfo.get("msg").reply_markup or {}
                        try:
                            kb2 = _copy_link_kb(uu, chat_id, int(user_id or 0)) or {}
                            rows = list((kb.get("inline_keyboard") or [])) + list((kb2.get("inline_keyboard") or []))
                            kb = {"inline_keyboard": rows} if rows else kb
                        except (ValueError, TypeError, KeyError) as e:
                            biz.detail("合并按钮失败（已忽略）", url=uu[:50], reason=type(e).__name__)
                        out_msgs2.append(
                            TgOutMessage(
                                text=_render_magnet_receipt_card(
                                    top1=f"♻️ 检测到重复离线链接（第{n0}次）",
                                    top2=f"📁 目录：{label}\n🟣 第{n0}次重复，需要确认",
                                    title=t0,
                                    title_or_guess=t0 or b0,
                                    url=uu,
                                    chat_id=chat_id,
                                    user_id=int(user_id or 0),
                                    dedup_text=f"第{n0}次，需要确认",
                                ),
                                reply_markup=kb,
                            )
                        )
                        continue

                # Add any prompts we failed to render as cards
                {m.text for m in out_msgs2}
                for p in prompts:
                    out_msgs2.append(p["msg"])
                return out_msgs2

            if skipped:
                total_k = len(skipped)
                for start, chunk in _chunks(skipped, 5):
                    end = min(start + len(chunk), total_k)
                    msgs.append(TgOutMessage.plain(f"🟡 自动跳过(第2次)（{start + 1}-{end}/{total_k}）：\n" + _fmt_url_chunk(start, chunk)))

            msgs.extend([p["msg"] for p in prompts])
            return msgs

    else:
        # Window-level dedup (persistent; survives restarts)
        if dup_window_min > 0:
            try:
                await asyncio.to_thread(init_db)
            except Exception:
                biz.detail("cloud115: 数据库初始化失败", exc_info=True)

            now_ts = time.time()
            ttl = float(dup_window_min) * 60.0
            try:
                await asyncio.to_thread(offline_dedup_purge, now=now_ts, ttl_seconds=ttl)
            except Exception:
                biz.detail("cloud115: 离线去重清理失败", exc_info=True)

            keys = [_offline_key(u) for u in urls]
            try:
                mask = await asyncio.to_thread(offline_dedup_filter_new, keys, now=now_ts, ttl_seconds=ttl)
            except Exception:
                biz.fail("cloud115: 离线去重过滤失败，允许所有项目通过", exc_info=True)
                mask = [True] * len(urls)

            for u, is_new in zip(urls, mask, strict=False):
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
            # For small batches (<=3), prefer per-item receipt cards (avoid confusing summary-only templates).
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
                return out_msgs

            if dup_window_min > 0:
                return [TgOutMessage.plain(f"ℹ️ 本次 {len(urls)} 条链接均为重复提交（{dup_window_min} 分钟内），已忽略。")]
            return [TgOutMessage.plain("ℹ️ 已忽略重复提交。")]

    cl = Cloud115Client(cookie)
    try:
        # Resolve directory label
        label = "115 默认目录"
        wp_path_id: Optional[int] = None
        if wp_path_id_override is not None and int(wp_path_id_override) > 0:
            wp_path_id = int(wp_path_id_override)
            label = f"单次指定目录 (cid={wp_path_id})"
        else:
            try:
                _mode, wp, label2 = await _cloud115_resolve_wp_path_id(cl)
                label = label2
                try:
                    wp_int = int(wp or 0)
                except (ValueError, TypeError) as e:
                    biz.detail(
                        "ℹ️ [工作路径 ID 转换]失败：无法将解析的工作路径 ID 转换为整数。"
                        "可能原因：解析返回了非数字值、None、或其他无效类型。"
                        "影响：将使用默认目录 (0)，任务会提交到 115 默认目录",
                        input=wp,
                        reason=type(e).__name__,
                    )
                    wp_int = 0
                wp_path_id = wp_int if wp_int > 0 else None
            except Exception:
                biz.detail("cloud115: 解析工作目录失败", exc_info=True)
                wp_path_id = None
                label = "115 默认目录"

        succeeded: List[Dict[str, str]] = []
        failed: List[Tuple[str, str]] = []

        for u in filtered:
            # Keep original url for display/matching; use a separate canonical submit url for 115.
            u_orig = str(u or "").strip()
            if not u_orig:
                continue

            key = _offline_key(u_orig)
            u_submit = u_orig

            # Conservative magnet pre-validate: do not submit polluted BTIH to 115
            if u_orig.lower().startswith("magnet"):
                btih, why = _extract_magnet_btih_with_reason(u_orig)
                if not btih:
                    failed.append((u_orig, f"错误的链接（{why}）"))
                    continue
                # Submit a minimal canonical magnet to reduce extra parameter noise
                u_submit = f"magnet:?xt=urn:btih:{btih}"
                # Force a stable key even if original magnet was polluted
                key = f"magnet:{btih.lower()}"

            try:
                resp = await cl.add_offline_url(u_submit, wp_path_id=wp_path_id)
                task_hint = _extract_task_hint_from_resp(resp)

                # Title/brief should be derived from the ORIGINAL url (preserve magnet dn=, etc.)
                t, b = _offline_title_and_brief(u_orig)
                title = _extract_title_from_resp(resp) or t
                title = (title or "").strip() or (b or "").strip() or "link"

                succeeded.append(
                    {
                        "url": u_orig,  # display url (original)
                        "submit_url": u_submit,  # actual submitted url (canonical)
                        "key": key,  # stable dedup/match key (btih/hash)
                        "title": title,
                        "brief": b,
                        "task_hint": task_hint,
                    }
                )
            except Exception as e:
                reason = ""
                try:
                    if isinstance(e, OSError) and len(getattr(e, "args", [])) >= 2 and isinstance(e.args[1], dict):
                        d = e.args[1]
                        reason = str(d.get("message") or d.get("msg") or d.get("error") or d.get("state") or "").strip()
                    if not reason:
                        reason = str(e).strip()
                except (AttributeError, TypeError, KeyError) as parse_err:
                    biz.detail(
                        "ℹ️ [错误信息解析]失败：无法从异常对象中提取详细错误信息。"
                        "可能原因：异常对象结构异常、缺少预期字段、或类型不匹配。"
                        "影响：将使用异常的字符串表示作为错误原因",
                        reason=type(parse_err).__name__,
                    )
                    reason = str(e).strip()

                if "错误的链接" in reason:
                    reason = "错误的链接（可能被 TG 换行/空格打断，建议重新复制发送）"
                elif "cookie" in reason.lower() or "login" in reason.lower() or "重新登录" in reason:
                    reason = "登录已失效（请先 /115login 刷新）"
                else:
                    if len(reason) > 90:
                        reason = reason[:88] + "…"

                # Record failure on ORIGINAL url so per-item receipts can match reliably.
                failed.append((u_orig, reason or "失败"))
        total = len(urls)

        confirm_msg: str = ""
        if poll_on_submit:
            try:
                # Poll once to both confirm queue and enrich succeeded titles (placeholder -> real task name)
                confirm_msg = await poll_confirm(cl, succeeded=succeeded)
            except Exception:
                biz.detail("异常已抑制", exc_info=True)
                confirm_msg = ""

        # Small batch: if total <= 3, render per-item receipt cards (universal; all protocols)
        if total <= 3:
            from collections import defaultdict, deque

            succ_by_key: Dict[str, deque] = defaultdict(deque)
            for it in succeeded or []:
                kk = str(it.get("key") or "").strip()
                if not kk:
                    kk = _offline_key(str(it.get("submit_url") or it.get("url") or ""))
                if kk:
                    succ_by_key[kk].append(it)

            fail_by_key: Dict[str, deque] = defaultdict(deque)
            for u0, r0 in failed or []:
                kk = _offline_key(str(u0 or ""))
                if kk:
                    fail_by_key[kk].append(str(r0 or ""))

            # Build per-url msgs in original order using `events` (fallback to urls order)
            ord_events = events or [{"url": u, "pre": "submit", "cnt": 1} for u in urls]
            out_msgs: List[TgOutMessage] = []

            for ev in ord_events:
                u = str(ev.get("url") or "").strip()
                pre = str(ev.get("pre") or "submit")
                cnt = int(ev.get("cnt") or 0)
                token = str(ev.get("token") or "")

                key = str(ev.get("key") or "").strip() or _offline_key(u)

                t0, b0 = _offline_title_and_brief(u)
                dedup_text = "首次" if (not cnt or cnt <= 1) else f"重复第{cnt}次"

                # Prompt (3rd+ in persistent mode)
                if pre == "prompt":
                    dedup_p = f"第{cnt}次待确认" if cnt > 0 else "待确认"
                    card = _render_magnet_receipt_card(
                        top1=f"❓ 检测到重复离线链接（第{cnt}次）",
                        top2=f"📁 目录：{label}\n请选择是否仍然提交：",
                        title=t0,
                        title_or_guess=t0 or b0,
                        url=u,
                        chat_id=chat_id,
                        user_id=int(user_id or 0),
                        dedup_text=dedup_p,
                    )
                    base_rows = (
                        [
                            [
                                {"text": "⏭️ 跳过", "callback_data": f"{_DUP_CB_PREFIX}skip:{token}"},
                                {"text": "✅ 仍然提交", "callback_data": f"{_DUP_CB_PREFIX}force:{token}"},
                            ]
                        ]
                        if token
                        else []
                    )
                    kb = _copy_link_kb(u, chat_id, int(user_id or 0), extra_rows=base_rows)
                    out_msgs.append(TgOutMessage(text=card, reply_markup=kb))
                    continue
                # Failed after attempt
                if key and key in fail_by_key and fail_by_key[key]:
                    reason = fail_by_key[key].popleft() or "失败"
                    out_msgs.append(
                        TgOutMessage(
                            text=_render_magnet_receipt_card(
                                top1="❌ 离线提交失败",
                                top2=f"📁 目录：{label}\n⚠️ 原因：{reason}",
                                title=t0,
                                title_or_guess=t0 or b0,
                                url=u,
                                chat_id=chat_id,
                                user_id=int(user_id or 0),
                                dedup_text=dedup_text,
                            ),
                            reply_markup=_copy_link_kb(u, chat_id, int(user_id or 0)),
                        )
                    )
                    continue

                # Auto skipped
                if pre == "skip":
                    if dup_persistent and cnt == 2:
                        dedup_s = "第2次已跳过"
                        top2 = "🧾 第2次重复，已自动跳过"
                    else:
                        dedup_s = f"{dup_window_min}分钟内重复" if dup_window_min > 0 else "重复已跳过"
                        top2 = "🧾 重复提交，已跳过"
                    out_msgs.append(
                        TgOutMessage(
                            text=_render_magnet_receipt_card(
                                top1="⏭️ 已跳过重复链接",
                                top2=f"📁 目录：{label}\n{top2}",
                                title=t0,
                                title_or_guess=t0 or b0,
                                url=u,
                                chat_id=chat_id,
                                user_id=int(user_id or 0),
                                dedup_text=dedup_s,
                            ),
                            reply_markup=_copy_link_kb(u, chat_id, int(user_id or 0)),
                        )
                    )
                    continue
                # Submitted success
                if key and key in succ_by_key and succ_by_key[key]:
                    it = succ_by_key[key].popleft()
                    title2 = str(it.get("title") or "").strip() or (t0 or "").strip() or (b0 or "").strip()
                    task_hint = str(it.get("task_hint") or "").strip() or "已进入队列"
                    out_msgs.append(
                        TgOutMessage(
                            text=_render_magnet_receipt_card(
                                top1="✅ 已提交离线任务",
                                top2=f"📁 目录：{label}\n➕ 已创建离线任务（{task_hint}）",
                                title=title2,
                                title_or_guess=title2,
                                url=u,
                                chat_id=chat_id,
                                user_id=int(user_id or 0),
                                dedup_text=dedup_text,
                            ),
                            reply_markup=_copy_link_kb(u, chat_id, int(user_id or 0)),
                        )
                    )
                    continue

                # Fallback
                out_msgs.append(
                    TgOutMessage(
                        text=_render_magnet_receipt_card(
                            top1="ℹ️ 已处理",
                            top2=f"📁 目录：{label}",
                            title=t0,
                            title_or_guess=t0 or b0,
                            url=u,
                            chat_id=chat_id,
                            user_id=int(user_id or 0),
                            dedup_text=("-"),
                        ),
                        reply_markup=_copy_link_kb(u, chat_id, int(user_id or 0)),
                    )
                )
            # Append poll confirmation if enabled
            if poll_on_submit and confirm_msg:
                out_msgs.append(TgOutMessage.plain(confirm_msg))

            return out_msgs

        def _summary_head() -> str:
            stats = [f"✅ 成功：{len(succeeded)}", f"❌ 失败：{len(failed)}"]
            if skipped:
                if dup_persistent:
                    stats.insert(1, f"🟡 自动跳过(第2次)：{len(skipped)}")
                else:
                    stats.insert(1, f"🟡 重复：{len(skipped)}")
            if prompts:
                stats.append(f"🟣 待确认(≥3次)：{len(prompts)}")
            return "\n".join(
                [
                    f"📌 离线任务汇总（{total}）",
                    f"📁 目录：{label}",
                    "  ".join(stats),
                ]
            )

        def _magnet_btih_snippet(u: str) -> str:
            low = (u or "").lower()
            if "btih" not in low:
                return "magnet"
            m2 = re.search(r"(?i)btih\s*[:：]\s*([^&\s]+)", u)
            if not m2:
                m2 = re.search(r"(?i)xt=urn:btih:([^&\s]+)", u)
            if not m2:
                return "magnet"
            raw = m2.group(1)
            clean = re.sub(r"[\s+]+", "", raw or "")
            if not clean:
                return "magnet"
            if len(clean) <= 16:
                return f"btih:{clean}"
            return f"btih:{clean[:8]}…{clean[-8:]}"

        def _one_line_success(i: int, it: Dict[str, str]) -> str:
            title3 = str(it.get("title") or "").strip()
            brief3 = str(it.get("brief") or "").strip()
            u3 = str(it.get("url") or "").strip()
            head3 = title3 or "（未命名）"
            if head3.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
                head3 = brief3 or _magnet_btih_snippet(u3) or head3

            tag = ""
            try:
                if u3.lower().startswith("magnet"):
                    h = _extract_magnet_btih(u3)
                    tag = _short_hash(h) if h else ""
                elif u3.lower().startswith("ed2k://"):
                    mm = re.search(r"\|([0-9a-fA-F]{32})\|/?$", re.sub(r"\s+", "", u3))
                    if mm:
                        tag = _short_hash(mm.group(1).lower())
                elif brief3.lower().startswith("ed2k:"):
                    tag = brief3.split(" ", 1)[0].replace("ed2k:", "").strip()
            except (ValueError, AttributeError) as e:
                biz.detail(
                    "ℹ️ [标签提取]失败：无法从离线链接中提取 BTIH 或 ED2K 哈希标签。"
                    "可能原因：URL 格式不规范、正则匹配失败、或哈希值缺失。"
                    "影响：成功列表中不会显示简短哈希标签，但不影响任务提交",
                    url=u3[:50],
                    reason=type(e).__name__,
                )
                tag = ""
            return f"{i} {head3}" + (f" ({tag})" if tag else "")

        def _one_line_skipped(i: int, u: str) -> str:
            t, b = _offline_title_and_brief(u)
            head = (t or "").strip()
            if head.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
                head = (b or "").strip() or _magnet_btih_snippet(u) or head
            return f"{i} {head}"

        def _classify_reason(reason: str) -> Tuple[str, str]:
            r = (reason or "").strip()
            rl = r.lower()
            if ("btih" in rl and "长度" in r) or ("长度异常" in r):
                return "BTIH 长度不对（应为 40HEX 或 32Base32）", r
            if "btih" in rl and ("非法字符" in r or "含非法" in r):
                return "BTIH 含非法字符（不是 HEX/Base32）", r
            if "btih" in rl and ("未找到" in r or "为空" in r or "缺" in r):
                return "缺少 BTIH", r
            return "其他错误", r

        def _one_line_failed(u: str, reason: str) -> str:
            t, b = _offline_title_and_brief(u)
            head = (t or "").strip()
            if head.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
                head = (b or "").strip()
            if (not head) or head.lower() in {"magnet", "link", "url", "unknown", "未知标题"}:
                head = _magnet_btih_snippet(u) if str(u).lower().startswith("magnet") else (head or "link")
            rr = (reason or "失败").strip()
            if len(rr) > 120:
                rr = rr[:118] + "…"
            return f"- {head}（{rr}）"

        head = _summary_head()

        # Card 1: success (and skipped note)
        succ_lines: List[str] = [head, "", f"✅ 成功列表（{len(succeeded)}）"]
        if succeeded:
            for i, it in enumerate(succeeded, 1):
                succ_lines.append(_one_line_success(i, it))
        else:
            succ_lines.append("（空）")

        if skipped:
            title_skip = "🟡 自动跳过(第2次)" if dup_persistent else "🟡 重复已跳过"
            succ_lines.append("")
            succ_lines.append(f"{title_skip}（{len(skipped)}）")
            for i, u in enumerate(skipped, 1):
                succ_lines.append(_one_line_skipped(i, u))

        if prompts:
            succ_lines.append("")
            succ_lines.append(f"🟣 有 {len(prompts)} 条重复链接需要确认（第 3 次起），见下方按钮。")

        msg_success = "\n".join([x for x in succ_lines if x is not None]).strip()

        out: List[TgOutMessage] = [TgOutMessage.plain(msg_success)]

        # Card 2: failed (grouped reasons)
        if failed:
            from collections import OrderedDict

            grouped: "OrderedDict[str, List[Tuple[str, str]]]" = OrderedDict()
            for uu, rr in failed:
                gk, rr2 = _classify_reason(rr)
                grouped.setdefault(gk, []).append((uu, rr2))

            fail_lines: List[str] = [head, "", f"❌ 失败列表（{len(failed)}，解析失败未提交）", ""]
            circled = ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩"]
            for gi, (gk, items) in enumerate(grouped.items()):
                prefix = circled[gi] if gi < len(circled) else f"{gi + 1}."
                fail_lines.append(f"{prefix} {gk}" if len(grouped) > 1 else gk)
                for uu, rr2 in items:
                    fail_lines.append(_one_line_failed(uu, rr2))
                fail_lines.append("")
            fail_lines.append("💡 建议：磁力用代码块或 txt 发送，避免断行/空格/符号污染。")
            msg_failed = "\n".join([x for x in fail_lines if x is not None]).strip()
            out.append(TgOutMessage.plain(msg_failed))

        # Poll confirmation (optional) as a separate message
        if poll_on_submit and confirm_msg:
            out.append(TgOutMessage.plain(confirm_msg))

        # Prompts (3rd+ duplicates) must carry keyboards
        if prompts:
            out.extend([p["msg"] for p in prompts if isinstance(p, dict) and p.get("msg") is not None])

        return out
    finally:
        try:
            await cl.close()
        except Exception:
            biz.detail("异常已抑制", exc_info=True)
