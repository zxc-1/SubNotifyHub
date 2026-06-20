from __future__ import annotations

import hashlib
import time
from typing import List, Optional, Tuple

from core.bool_flags import parse_bool_flag
from core.cache import kv_cache_get_json_async, kv_cache_set_json_async
from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from tg_bot.common.outmsg import TgOutMessage

from .extract import _offline_key
from .flow_types import Cloud115OfflineCommand, Cloud115OfflineState
from .persistence import _current_dir_label

biz = get_biz_logger(__name__)


def normalize_offline_urls(urls: List[str]) -> List[str]:
    return [u for u in (urls or []) if str(u or "").strip()]


def build_initial_label(wp_path_id_override: Optional[int]) -> str:
    label = _current_dir_label()
    if wp_path_id_override is None:
        return label
    try:
        wp_path_id = int(wp_path_id_override)
    except (TypeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：目录 ID 转换失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            input=wp_path_id_override,
            原因=type(e).__name__,
        )
        return label
    if wp_path_id > 0:
        return f"单次指定目录 (cid={wp_path_id})"
    return label


async def check_submit_throttle(urls: List[str]) -> Optional[List[TgOutMessage]]:
    try:
        raw_keys = [_offline_key(u) for u in urls]
        digest = hashlib.sha1("|".join(raw_keys).encode("utf-8", errors="ignore")).hexdigest()
        cache_key = f"tg_cloud115:offline_throttle:{digest}"
        now = time.time()
        prev = await kv_cache_get_json_async(cache_key) or {}
        try:
            last = float(prev.get("ts") or 0.0)
        except (TypeError, ValueError) as e:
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
    except Exception as e:
        biz.warn_once(
            "cloud115: 节流缓存失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )
    return None


def load_runtime_switches() -> Tuple[str, Cloud115OfflineState]:
    settings = get_settings()
    cookie = str(getattr(settings, "CLOUD115_COOKIE", "") or "").strip()
    poll_on_submit = parse_bool_flag(getattr(settings, "CLOUD115_POLL_ON_SUBMIT", False), default=False)
    dup_mode = str(getattr(settings, "CLOUD115_DUP_MODE", "") or "").strip().lower()
    dup_persistent = parse_bool_flag(getattr(settings, "CLOUD115_DUP_PERSISTENT", False), default=False)
    if dup_mode in {"count", "counter", "cnt"}:
        dup_persistent = True
    elif dup_mode in {"window", "ttl", "time"}:
        dup_persistent = False
    try:
        dup_window_min = int(getattr(settings, "CLOUD115_DUP_WINDOW_MINUTES", 0) or 0)
    except (AttributeError, TypeError, ValueError) as e:
        biz.detail(
            "ℹ️ [去重窗口配置读取]失败：无法读取 CLOUD115_DUP_WINDOW_MINUTES 配置。"
            "可能原因：配置值不是数字、配置项不存在、或类型转换失败。"
            "影响：将使用默认值 0（禁用时间窗口去重）",
            reason=type(e).__name__,
        )
        dup_window_min = 0
    return cookie, Cloud115OfflineState(
        label="",
        poll_on_submit=poll_on_submit,
        dup_persistent=dup_persistent,
        dup_window_min=dup_window_min,
    )


async def prepare_offline_command(command: Cloud115OfflineCommand) -> tuple[Cloud115OfflineState, Optional[List[TgOutMessage]]]:
    state = Cloud115OfflineState(label=build_initial_label(command.wp_path_id_override))
    throttle = await check_submit_throttle(command.urls)
    if throttle is not None:
        return state, throttle
    cookie, runtime_state = load_runtime_switches()
    state.cookie = cookie
    state.poll_on_submit = runtime_state.poll_on_submit
    state.dup_persistent = runtime_state.dup_persistent
    state.dup_window_min = runtime_state.dup_window_min
    return state, None
