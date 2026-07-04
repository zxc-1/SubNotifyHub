"""Deduplication pre-processing for Cloud115 offline submit."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, Iterable, List, Optional

from core.logging import get_biz_logger
from tg_bot.common.outmsg import TgOutMessage

from .extract import _offline_key, _offline_title_and_brief
from .templates import _copy_link_kb, _render_magnet_receipt_card

biz = get_biz_logger(__name__)


def _offline_storage_module() -> ModuleType:
    return import_module("tg_bot.storage.tables.offline")


def _offline_dedup_flow_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.offline_dedup_flow")


def _init_db() -> None:
    _offline_storage_module().init_db()


def _cleanup_pending_offline_dup(*, max_age_seconds: int) -> int:
    return int(_offline_storage_module().cleanup_pending_offline_dup(max_age_seconds=max_age_seconds) or 0)


def _create_pending_offline_dup(*, chat_id: int, user_id: int, url: str, key: str, cnt: int, wp_path_id: Optional[int]) -> str:
    return str(
        _offline_storage_module().create_pending_offline_dup(
            chat_id=chat_id,
            user_id=user_id,
            url=url,
            key=key,
            cnt=cnt,
            wp_path_id=wp_path_id,
        )
        or ""
    )


def _offline_dedup_filter_new(keys: List[str], *, now: float, ttl_seconds: float) -> List[bool]:
    return list(_offline_storage_module().offline_dedup_filter_new(keys, now=now, ttl_seconds=ttl_seconds))


def _offline_dedup_purge(*, now: float, ttl_seconds: float) -> None:
    _offline_storage_module().offline_dedup_purge(now=now, ttl_seconds=ttl_seconds)


def _offline_seen_bump(keys: List[str], *, now: float) -> List[int]:
    return list(_offline_storage_module().offline_seen_bump(keys, now=now))


def _offline_seen_decr(keys: List[str], *, now: float) -> None:
    _offline_storage_module().offline_seen_decr(keys, now=now)


async def rollback_failed_seen_counts(failed_urls: List[str]) -> None:
    """Roll back the persistent seen-count bumped during dedup for URLs that failed to submit.

    去重阶段会对每条链接提前 bump seen 计数（见 _apply_persistent_dedup）。若提交实际失败，
    该计数不应保留，否则用户重发同一链接会被误判为“第 2 次=已提交过”而静默跳过（H5 数据丢失）。
    这里对失败链接按与去重一致的 key 归一（_offline_key）后回退计数，使其可正常重试。
    仅在持久化去重（dup_persistent）路径调用；窗口去重不使用 seen 计数。
    """
    keys = [_offline_key(str(url or "")) for url in (failed_urls or []) if str(url or "").strip()]
    if not keys:
        return
    await asyncio.to_thread(_offline_seen_decr, keys, now=time.time())


@dataclass
class DedupResult:
    filtered: List[str]
    skipped: List[str]
    events: List[Dict[str, Any]]
    prompt_infos: List[Dict[str, Any]]
    prompt_msgs: List[TgOutMessage]
    early_msgs: Optional[List[TgOutMessage]] = None


def _build_skip_card(*, url: str, label: str, chat_id: int, user_id: int, desc: str, dedup_text: str) -> TgOutMessage:
    title, brief = _offline_title_and_brief(url)
    return TgOutMessage(
        text=_render_magnet_receipt_card(
            top1="⏭️ 已跳过重复链接",
            top2=f"📁 目录：{label}\n{desc}",
            title=title,
            title_or_guess=title or brief,
            url=url,
            chat_id=chat_id,
            user_id=int(user_id or 0),
            dedup_text=dedup_text,
        ),
        reply_markup=_copy_link_kb(url, chat_id, int(user_id or 0)),
    )


def _build_prompt_info(
    *,
    url: str,
    key: str,
    cnt: int,
    token: str,
    dup_cb_prefix: str,
) -> Dict[str, Any]:
    title, brief = _offline_title_and_brief(url)
    msg_text = "\n".join(x for x in [f"♻️ 检测到重复离线链接（第{cnt}次）：", title, f"（{brief}）" if brief else "", "是否跳过？"] if x).strip()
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
    return {"url": url, "key": key, "cnt": cnt, "token": token, "title": title, "brief": brief, "msg": msg}


def _build_prompt_card(
    *,
    url: str,
    label: str,
    cnt: int,
    token: str,
    dup_cb_prefix: str,
    chat_id: int,
    user_id: int,
    title: str,
    brief: str,
) -> TgOutMessage:
    kb = {
        "inline_keyboard": [
            [
                {"text": "⏭️ 跳过", "callback_data": f"{dup_cb_prefix}skip:{token}"},
                {"text": "✅ 仍然提交", "callback_data": f"{dup_cb_prefix}force:{token}"},
            ]
        ]
    }
    copy_kb = _copy_link_kb(url, chat_id, int(user_id or 0))
    if isinstance(copy_kb, dict) and copy_kb.get("inline_keyboard"):
        kb["inline_keyboard"].extend(copy_kb["inline_keyboard"])
    return TgOutMessage(
        text=_render_magnet_receipt_card(
            top1=f"♻️ 检测到重复离线链接（第{cnt}次）",
            top2=f"📁 目录：{label}\n🟣 第{cnt}次重复，需要确认",
            title=title,
            title_or_guess=title or brief,
            url=url,
            chat_id=chat_id,
            user_id=int(user_id or 0),
            dedup_text=f"第{cnt}次，需要确认",
        ),
        reply_markup=kb,
    )


async def _init_persistent_dedup() -> None:
    try:
        await asyncio.to_thread(_init_db)
        await asyncio.to_thread(_cleanup_pending_offline_dup, max_age_seconds=1800)
    except (OSError, RuntimeError) as e:
        biz.detail(
            "ℹ️ [数据库初始化]失败：无法初始化离线去重数据库。"
            "可能原因：数据库文件损坏、权限不足、或磁盘空间不足。"
            "影响：去重功能可能无法正常工作，可能出现重复提交",
            reason=type(e).__name__,
        )


async def _load_persistent_counts(keys: List[str]) -> List[int]:
    try:
        return list(await asyncio.to_thread(_offline_seen_bump, keys, now=time.time()))
    except (OSError, RuntimeError) as e:
        biz.warn(
            "⚠️ [离线去重计数]失败：无法更新离线链接的提交计数。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：数据库锁定、写入失败、或数据库连接异常。"
            "影响：所有链接将被视为首次提交，去重功能失效",
            reason=type(e).__name__,
        )
        return [1] * len(keys)


def _resolve_wp_store(wp_path_id_override: Optional[int]) -> Optional[int]:
    try:
        if wp_path_id_override is not None and int(wp_path_id_override) > 0:
            return int(wp_path_id_override)
    except (TypeError, ValueError) as e:
        biz.detail(
            "ℹ️ [存储目录 ID 转换]失败：无法将指定的目录 ID 转换为整数。"
            "可能原因：传入了非数字字符串、None 值、或其他无效类型。"
            "影响：去重记录不会关联到特定目录，可能影响跨目录去重准确性",
            input=wp_path_id_override,
            reason=type(e).__name__,
        )
    return None


async def _apply_persistent_dedup(
    *,
    urls: List[str],
    chat_id: int,
    user_id: int,
    dup_cb_prefix: str,
    wp_path_id_override: Optional[int],
) -> tuple[List[str], List[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    await _init_persistent_dedup()
    keys = [_offline_key(url) for url in urls]
    counts = await _load_persistent_counts(keys)
    wp_store = _resolve_wp_store(wp_path_id_override)
    filtered: List[str] = []
    skipped: List[str] = []
    events: List[Dict[str, Any]] = []
    prompt_infos: List[Dict[str, Any]] = []
    for url, key, count in zip(urls, keys, counts, strict=False):
        current = int(count or 0)
        if current <= 1:
            filtered.append(url)
            events.append({"url": url, "pre": "submit", "cnt": current, "key": key})
            continue
        if current == 2:
            skipped.append(url)
            events.append({"url": url, "pre": "skip", "cnt": current, "key": key})
            continue
        token = await asyncio.to_thread(
            _create_pending_offline_dup,
            chat_id=chat_id,
            user_id=int(user_id or 0),
            url=url,
            key=key,
            cnt=current,
            wp_path_id=wp_store,
        )
        prompt_infos.append(_build_prompt_info(url=url, key=key, cnt=current, token=token, dup_cb_prefix=dup_cb_prefix))
        events.append({"url": url, "pre": "prompt", "cnt": current, "key": key, "token": token})
    return filtered, skipped, events, prompt_infos


def _iter_chunks(items: List[str], size: int = 5) -> Iterable[tuple[int, List[str]]]:
    for index in range(0, len(items), size):
        yield index, items[index : index + size]


def _format_url_chunk(start: int, items: List[str]) -> str:
    lines: List[str] = []
    for offset, url in enumerate(items):
        idx = start + offset + 1
        title, brief = _offline_title_and_brief(url)
        lines.append(f"{idx} {(title or '').strip() or 'link'}")
        if brief:
            lines.append(f"（{brief.strip()}）")
    return "\n".join(lines)


def _build_small_persistent_msgs(
    *,
    urls: List[str],
    events: List[Dict[str, Any]],
    skipped: List[str],
    prompt_infos: List[Dict[str, Any]],
    label: str,
    dup_cb_prefix: str,
    chat_id: int,
    user_id: int,
) -> List[TgOutMessage]:
    prompt_q: Dict[str, deque[Dict[str, Any]]] = {}
    for prompt in prompt_infos:
        prompt_q.setdefault(str(prompt.get("key") or ""), deque()).append(prompt)
    out: List[TgOutMessage] = []
    for event in events:
        url = str(event.get("url") or "")
        pre = str(event.get("pre") or "")
        key = str(event.get("key") or "") or _offline_key(url)
        if pre == "skip":
            out.append(
                _build_skip_card(
                    url=url,
                    label=label,
                    chat_id=chat_id,
                    user_id=user_id,
                    desc="🧾 第2次重复，已自动跳过",
                    dedup_text="第2次已跳过",
                )
            )
            continue
        if pre == "prompt":
            prompt = prompt_q.get(key, deque()).popleft() if prompt_q.get(key) else None
            cnt = int((prompt or {}).get("cnt") or event.get("cnt") or 3)
            title = str((prompt or {}).get("title") or "")
            brief = str((prompt or {}).get("brief") or "")
            if not title:
                title, brief = _offline_title_and_brief(url)
            out.append(
                _build_prompt_card(
                    url=url,
                    label=label,
                    cnt=cnt,
                    token=str((prompt or {}).get("token") or event.get("token") or ""),
                    dup_cb_prefix=dup_cb_prefix,
                    chat_id=chat_id,
                    user_id=user_id,
                    title=title,
                    brief=brief,
                )
            )
    if out:
        return out
    return [prompt["msg"] for prompt in prompt_infos]


def _build_persistent_early_msgs(
    *,
    urls: List[str],
    skipped: List[str],
    events: List[Dict[str, Any]],
    prompt_infos: List[Dict[str, Any]],
    label: str,
    dup_cb_prefix: str,
    chat_id: int,
    user_id: int,
) -> List[TgOutMessage]:
    prompt_msgs = [prompt["msg"] for prompt in prompt_infos]
    if len(urls) <= 3:
        return _build_small_persistent_msgs(
            urls=urls,
            events=events,
            skipped=skipped,
            prompt_infos=prompt_infos,
            label=label,
            dup_cb_prefix=dup_cb_prefix,
            chat_id=chat_id,
            user_id=user_id,
        )
    if skipped and not prompt_infos and len(urls) <= 3:
        return [
            _build_skip_card(
                url=url,
                label=label,
                chat_id=chat_id,
                user_id=user_id,
                desc="🧾 第2次重复，已自动跳过",
                dedup_text="第2次已跳过",
            )
            for url in skipped
        ]
    head = "\n".join(
        [
            f"ℹ️ 本次 {len(urls)} 条链接：新 0  🟡 自动跳过(第2次) {len(skipped)}  🟣 待确认(≥3次) {len(prompt_infos)}",
            "（计数去重已开启：第 2 次自动跳过，第 3 次起需要确认）",
        ]
    )
    msgs: List[TgOutMessage] = [TgOutMessage.plain(head)]
    if skipped:
        total = len(skipped)
        for start, chunk in _iter_chunks(skipped, 5):
            end = min(start + len(chunk), total)
            msgs.append(TgOutMessage.plain(f"🟡 自动跳过(第2次)（{start + 1}-{end}/{total}）：\n" + _format_url_chunk(start, chunk)))
    msgs.extend(prompt_msgs)
    return msgs


async def _apply_window_dedup(*, urls: List[str], dup_window_min: int) -> tuple[List[str], List[str], List[Dict[str, Any]]]:
    filtered: List[str] = []
    skipped: List[str] = []
    events: List[Dict[str, Any]] = []
    if dup_window_min > 0:
        try:
            await asyncio.to_thread(_init_db)
        except (OSError, RuntimeError) as e:
            biz.detail(
                "ℹ️ [数据库初始化]失败：无法初始化离线去重数据库。可能原因：数据库文件损坏、权限不足、或磁盘空间不足。影响：时间窗口去重功能可能无法正常工作",
                reason=type(e).__name__,
            )
        now_ts = time.time()
        ttl = float(dup_window_min) * 60.0
        try:
            await asyncio.to_thread(_offline_dedup_purge, now=now_ts, ttl_seconds=ttl)
        except (OSError, RuntimeError) as e:
            biz.detail(
                "ℹ️ [离线去重清理]失败：无法清理过期的去重记录。可能原因：数据库锁定、删除操作失败、或数据库连接异常。影响：过期记录会累积，可能影响数据库性能",
                reason=type(e).__name__,
            )
        keys = [_offline_key(url) for url in urls]
        try:
            mask = list(await asyncio.to_thread(_offline_dedup_filter_new, keys, now=now_ts, ttl_seconds=ttl))
        except (OSError, RuntimeError) as e:
            biz.warn(
                "⚠️ [离线去重过滤]失败：无法过滤时间窗口内的重复链接。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "可能原因：数据库查询失败、连接异常、或数据格式错误。"
                "影响：所有链接将被视为新链接，时间窗口去重功能失效",
                reason=type(e).__name__,
            )
            mask = [True] * len(urls)
        for url, is_new in zip(urls, mask, strict=False):
            if is_new:
                filtered.append(url)
                events.append({"url": url, "pre": "submit", "cnt": 1, "key": _offline_key(url)})
            else:
                skipped.append(url)
                events.append({"url": url, "pre": "skip", "cnt": 0, "key": _offline_key(url)})
        return filtered, skipped, events
    filtered = list(urls)
    for url in urls:
        events.append({"url": url, "pre": "submit", "cnt": 1, "key": _offline_key(url)})
    return filtered, skipped, events


def _window_early_msgs(*, urls: List[str], skipped: List[str], label: str, dup_window_min: int, chat_id: int, user_id: int) -> List[TgOutMessage]:
    if len(urls) <= 3:
        use_list = skipped or list(urls)
        desc = f"🧾 {dup_window_min}分钟内重复，已忽略" if dup_window_min > 0 else "🧾 重复提交，已忽略"
        dedup_text = f"{dup_window_min}分钟内重复" if dup_window_min > 0 else "重复已忽略"
        return [
            _build_skip_card(
                url=url,
                label=label,
                chat_id=chat_id,
                user_id=user_id,
                desc=desc,
                dedup_text=dedup_text,
            )
            for url in use_list
        ]
    if dup_window_min > 0:
        return [TgOutMessage.plain(f"ℹ️ 本次 {len(urls)} 条链接均为重复提交（{dup_window_min} 分钟内），已忽略。")]
    return [TgOutMessage.plain("ℹ️ 已忽略重复提交。")]


async def _apply_dedup_impl(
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
    """兼容旧私有入口，实际逻辑委托给 exact-name flow。"""
    return await _offline_dedup_flow_module().apply_dedup(
        urls=urls,
        chat_id=chat_id,
        user_id=user_id,
        label=label,
        dup_persistent=dup_persistent,
        dup_window_min=dup_window_min,
        dup_cb_prefix=dup_cb_prefix,
        wp_path_id_override=wp_path_id_override,
    )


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
    return await _offline_dedup_flow_module().apply_dedup(
        urls=urls,
        chat_id=chat_id,
        user_id=user_id,
        label=label,
        dup_persistent=dup_persistent,
        dup_window_min=dup_window_min,
        dup_cb_prefix=dup_cb_prefix,
        wp_path_id_override=wp_path_id_override,
    )


__all__ = ["DedupResult", "apply_dedup"]
