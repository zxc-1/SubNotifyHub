"""Forward-Bridge: subscription cache.

- Owns the in-memory SUB_CACHE and refresh logic (singleflight + TTL gating)
- Provides read-only helpers for other modules

This module centralizes cache ownership to avoid accidental rebinding and to make
refresh logic independently testable.
"""

from __future__ import annotations

import asyncio
import copy
import time
from typing import Any, Dict, Optional

import httpx

from application.usecases.subscription_entrypoints import (
    LIBRARY_SCOPE,
    compatibility_view,
    get_native_subscription_backend,
    iter_subscriptions,
    library_actor,
    native_selected,
)
from core.logging import get_biz_logger
from core.loop_local import loop_local
from core.task_registry import create_task_logged
from domain.media_workflows.errors import MediaWorkflowError

from .config import get_enable_season_filter, get_sub_cache_min_interval_sec, get_sub_cache_ttl, log
from .errors import MediaHelpSubscriptionListUnavailable
from .http_client import have_token
from .mediahelp_instance import assert_mediahelp_target_current, mediahelp_instance_key, mediahelp_target
from .mh_api import mh_list_subscriptions
from .seasons import _parse_selected_seasons
from .sub_models import SubCacheEntryModel
from .subscription_identity import SubscriptionStateUnavailable, lookup_entry, normalize_media_type, remote_subscription_uuid

biz = get_biz_logger(__name__)


# 订阅缓存：tmdb_id -> { uuid, name, cron, selected_seasons, raw }
SUB_CACHE: Dict[tuple[str, int], Dict[str, Any]] = {}
SUB_CACHE_TIME: float = 0.0
SUB_CACHE_LAST_REFRESH_ATTEMPT: float = 0.0
SUB_CACHE_INSTANCE_KEY: str = ""
_NATIVE_CACHE: dict[tuple[str, str], dict] = {}


def _native_cache_key() -> tuple[str, str]:
    return get_native_subscription_backend().backend_instance_id, LIBRARY_SCOPE


def _native_snapshot() -> dict:
    try:
        return copy.deepcopy(_NATIVE_CACHE.get(_native_cache_key(), {}))
    except MediaWorkflowError:
        return {}


async def _refresh_native_cache() -> None:
    backend = get_native_subscription_backend()
    key = backend.backend_instance_id, LIBRARY_SCOPE
    result, ambiguous = {}, set()
    async for row in iter_subscriptions(library_actor("system", "subscription-cache"), backend=backend):
        media_key = (row["media_type"], row["tmdb_id"])
        if media_key in result or media_key in ambiguous:
            result.pop(media_key, None)
            ambiguous.add(media_key)
        else:
            result[media_key] = compatibility_view(row)
    if native_selected() and _native_cache_key() == key:
        _NATIVE_CACHE.clear()
        _NATIVE_CACHE[key] = result


def get_subscriptions_snapshot() -> dict:
    """Return a read-only snapshot of the current subscription cache."""
    if native_selected():
        return _native_snapshot()
    try:
        if SUB_CACHE_INSTANCE_KEY and SUB_CACHE_INSTANCE_KEY != mediahelp_instance_key():
            return {}
        return copy.deepcopy(SUB_CACHE or {})
    except (ValueError, TypeError, RecursionError) as e:
        biz.detail(
            "ℹ️ [缓存快照获取]失败：无法创建订阅缓存的只读副本。"
            "可能原因：缓存数据结构异常、内存不足、并发访问冲突。"
            "影响：返回空字典，调用方无法获取当前订阅状态",
            reason=type(e).__name__,
        )
        return {}


def get_sub_entry(tmdb_id: int, media_type: str = "") -> dict | None:
    """Read a single entry from the subscription cache (no mutation)."""
    if native_selected():
        return lookup_entry(_native_snapshot(), tmdb_id, media_type)
    try:
        if SUB_CACHE_INSTANCE_KEY and SUB_CACHE_INSTANCE_KEY != mediahelp_instance_key():
            return None
        entry = lookup_entry(SUB_CACHE, int(tmdb_id), media_type)
        return copy.deepcopy(entry) if entry is not None else None
    except (ValueError, TypeError, RecursionError) as e:
        biz.detail(
            "ℹ️ [缓存条目读取]失败：无法从订阅缓存中读取指定 TMDB ID 的条目。"
            "可能原因：TMDB ID 格式错误、缓存数据损坏、类型转换失败。"
            "影响：返回 None，调用方无法判断该媒体是否已订阅",
            tmdb_id=repr(tmdb_id),
            reason=type(e).__name__,
        )
        return None


def _get_sub_cache_lock() -> asyncio.Lock:
    # Loop-local: asyncio.Lock is bound to the loop it was created in.
    return loop_local("forward_bridge:sub_cache_lock", asyncio.Lock)


def _get_sub_cache_inflight_box() -> Dict[str, Optional[asyncio.Task]]:
    # Loop-local: Task is also loop-bound.
    return loop_local(f"forward_bridge:sub_cache_inflight:{mediahelp_instance_key()}", lambda: {"task": None})


async def refresh_sub_cache(force: bool = False) -> None:
    """Refresh the backend-scoped subscription cache."""
    if native_selected():
        await _refresh_native_cache()
        return
    with mediahelp_target():
        await _refresh_sub_cache(force)


async def _refresh_sub_cache(force: bool) -> None:
    box = _get_sub_cache_inflight_box()
    t = box.get("task")
    if t and (not t.done()):
        try:
            await t
        except Exception:
            # Previous inflight refresh failed; do not propagate to all callers.
            # If force is requested, proceed with a new refresh attempt.
            biz.detail(
                "ℹ️ [订阅缓存刷新]等待上一轮刷新任务失败：上一轮刷新任务抛出异常。"
                "可能原因：网络连接失败、MediaHelp API 异常、或缓存解析错误。"
                "影响：本次刷新将继续尝试（force=True 时），否则返回并保留旧缓存",
                exc_info=True,
            )
            if not force:
                return
        if not force:
            return

    task = create_task_logged(_refresh_sub_cache_impl(force=force), name="sub_cache_refresh", log=biz)
    box["task"] = task
    try:
        await task
    finally:
        if box.get("task") is task:
            box["task"] = None


def _read_min_refresh_interval(*, locked: bool = False) -> float:
    try:
        return float(get_sub_cache_min_interval_sec())
    except (ValueError, TypeError) as exc:
        msg = "在锁内重新解析" if locked else "解析"
        biz.detail(
            f"ℹ️ [刷新间隔解析]失败：无法{msg}缓存最小刷新间隔配置值。"
            "可能原因：配置值不是数字、格式错误、环境变量未设置。影响：使用默认值 2.0 秒作为最小刷新间隔",
            reason=type(exc).__name__,
        )
        return 2.0


def _refresh_is_throttled(*, now: float, force: bool, locked: bool = False) -> bool:
    if force or (SUB_CACHE_INSTANCE_KEY and SUB_CACHE_INSTANCE_KEY != mediahelp_instance_key()):
        return False
    min_interval = _read_min_refresh_interval(locked=locked)
    if min_interval > 0 and (now - float(SUB_CACHE_LAST_REFRESH_ATTEMPT)) < min_interval:
        return True
    return bool(SUB_CACHE and (now - SUB_CACHE_TIME) < get_sub_cache_ttl())


def _first_text_value(*, sources: tuple[Dict[str, Any], ...], keys: tuple[str, ...]) -> str:
    for source in sources:
        for key in keys:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _extract_sub_name(item: Dict[str, Any], params: Dict[str, Any], sub_info: Dict[str, Any]) -> str:
    direct = _first_text_value(sources=(sub_info, params, item), keys=("name", "title"))
    if direct:
        return direct
    meta_keys = ("title", "name", "original_title", "original_name", "display_title", "display_name")
    for key in ("meta", "media", "tmdb", "tmdb_meta", "detail", "data"):
        meta = item.get(key)
        if isinstance(meta, dict) and (value := _first_text_value(sources=(meta,), keys=meta_keys)):
            return value
    return ""


def _extract_media_type(item: Dict[str, Any], params: Dict[str, Any], sub_info: Dict[str, Any]) -> str:
    return normalize_media_type(_first_text_value(sources=(sub_info, params, item), keys=("media_type", "type")))


def _extract_year(item: Dict[str, Any], params: Dict[str, Any], sub_info: Dict[str, Any]) -> str:
    for value in (sub_info.get("year"), params.get("year"), item.get("year")):
        if value is None:
            continue
        try:
            text = str(value).strip()
        except (ValueError, TypeError) as exc:
            biz.detail(
                "ℹ️ [年份解析]失败：无法将订阅数据中的年份字段转换为字符串。"
                "可能原因：年份值类型异常、包含非法字符、转换方法不支持。影响：该订阅条目的年份信息将为空，可能影响媒体匹配准确性",
                value=repr(value),
                reason=type(exc).__name__,
            )
            text = ""
        if text:
            return text
    return ""


def _parse_tmdb_id(item: Dict[str, Any], params: Dict[str, Any], sub_info: Dict[str, Any]) -> int | None:
    raw_tmdb = params.get("tmdb_id") or sub_info.get("tmdb_id") or item.get("tmdb_id")
    if isinstance(raw_tmdb, bool) or not isinstance(raw_tmdb, (int, str)):
        return None
    try:
        number = int(raw_tmdb)
        return number if number > 0 else None
    except (ValueError, TypeError):
        biz.detail(
            "ℹ️ [TMDB ID解析]失败：订阅数据中的 TMDB ID 无法转换为整数，跳过该条目。"
            "可能原因：TMDB ID 字段为空、包含非数字字符、类型不匹配。影响：该订阅条目将被忽略，不会加入缓存，可能导致重复订阅",
            值=repr(raw_tmdb),
        )
        return None


def _merge_selected_seasons(existing: Dict[str, Any], *, is_all: bool, seasons_int: list[int]) -> None:
    is_all_old, seasons_old = _parse_selected_seasons(existing.get("selected_seasons"))
    existing["selected_seasons"] = [] if is_all_old or is_all else sorted(set(seasons_old).union(seasons_int))


def _sub_record(
    item: Dict[str, Any],
    params: Dict[str, Any],
    sub_info: Dict[str, Any],
    selected: list[int],
) -> Dict[str, Any]:
    return {
        "tmdb_id": _parse_tmdb_id(item, params, sub_info),
        "uuid": remote_subscription_uuid(item),
        "name": _extract_sub_name(item, params, sub_info),
        "cron": params.get("cron") or sub_info.get("cron") or item.get("cron"),
        "selected_seasons": list(selected or []),
        "media_type": _extract_media_type(item, params, sub_info),
        "year": _extract_year(item, params, sub_info),
        "raw": item if isinstance(item, dict) else {},
    }


def _append_subscription_identity(existing: Dict[str, Any], sub_record: Dict[str, Any]) -> None:
    uuid = sub_record.get("uuid")
    uuids = list(existing.get("uuids") or ([existing.get("uuid")] if existing.get("uuid") else []))
    if uuid and str(uuid) not in {str(item) for item in uuids}:
        uuids.append(str(uuid))
    existing["uuids"] = uuids

    subscriptions = list(existing.get("subscriptions") or [])
    if not uuid or not any(str(record.get("uuid") or "") == str(uuid) for record in subscriptions if isinstance(record, dict)):
        subscriptions.append(sub_record)
    existing["subscriptions"] = subscriptions


def _sub_cache_entry(item: Dict[str, Any], params: Dict[str, Any], sub_info: Dict[str, Any], selected: list[int]) -> Dict[str, Any]:
    sub_record = _sub_record(item, params, sub_info, selected)
    uuid = sub_record.get("uuid")
    entry = {
        **sub_record,
        "uuids": [str(uuid)] if uuid else [],
        "subscriptions": [sub_record],
    }
    try:
        return SubCacheEntryModel(**entry).model_dump()
    except Exception:
        biz.detail(
            "ℹ️ [缓存条目验证]失败：订阅条目数据结构不符合模型定义，使用原始数据。"
            "可能原因：必需字段缺失、字段类型不匹配、数据格式变化。影响：该条目将以原始格式存储，可能导致后续访问时字段缺失",
            exc_info=True,
        )
        return entry


def _add_subscription_item(new_cache: Dict[tuple[str, int], Dict[str, Any]], item: Dict[str, Any]) -> None:
    params = item.get("params") or {}
    if not isinstance(params, dict):
        params = {}
    sub_info = item.get("subscription_info") or {}
    if not isinstance(sub_info, dict):
        sub_info = {}
    tmdb_id = _parse_tmdb_id(item, params, sub_info)
    if tmdb_id is None:
        return
    is_all, seasons_int = _parse_selected_seasons(params.get("selected_seasons"))
    selected = [] if is_all else seasons_int
    key = (_extract_media_type(item, params, sub_info), tmdb_id)
    if existing := new_cache.get(key):
        _merge_selected_seasons(existing, is_all=is_all, seasons_int=seasons_int)
        _append_subscription_identity(existing, _sub_record(item, params, sub_info, selected))
        return
    new_cache[key] = _sub_cache_entry(item, params, sub_info, selected)


def _build_subscription_cache(items: list[Dict[str, Any]]) -> Dict[tuple[str, int], Dict[str, Any]]:
    new_cache: Dict[tuple[str, int], Dict[str, Any]] = {}
    for item in items:
        if isinstance(item, dict):
            _add_subscription_item(new_cache, item)
    return new_cache


def _commit_subscription_cache(new_cache: Dict[tuple[str, int], Dict[str, Any]], *, now: float, force: bool) -> None:
    global SUB_CACHE_TIME, SUB_CACHE_INSTANCE_KEY
    if not new_cache and SUB_CACHE and not force and (not SUB_CACHE_INSTANCE_KEY or SUB_CACHE_INSTANCE_KEY == mediahelp_instance_key()):
        log("⚠️ SUB_CACHE 刷新结果为空，保留旧缓存（可能是临时异常或返回结构变化）")
        return
    SUB_CACHE.clear()
    SUB_CACHE.update(new_cache)
    SUB_CACHE_TIME = now
    SUB_CACHE_INSTANCE_KEY = mediahelp_instance_key()
    log(f"✅ SUB_CACHE 刷新完成，共 {len(SUB_CACHE)} 条记录")


async def _refresh_sub_cache_impl(force: bool = False) -> None:
    """Actual refresh implementation under the cache lock."""
    global SUB_CACHE_LAST_REFRESH_ATTEMPT

    biz.detail("开始刷新订阅缓存")
    if not have_token():
        log("⚠️ 当前没有 MEDIAHELP_TOKEN，跳过刷新 SUB_CACHE")
        return
    if _refresh_is_throttled(now=time.time(), force=force):
        return

    async with _get_sub_cache_lock():
        now = time.time()
        if _refresh_is_throttled(now=now, force=force, locked=True):
            return
        SUB_CACHE_LAST_REFRESH_ATTEMPT = now
        items = await mh_list_subscriptions()
        assert_mediahelp_target_current()
        if not isinstance(items, list):
            _keep_cache_after_incomplete_listing(items, force=force)
            return
        _commit_subscription_cache(_build_subscription_cache(items), now=now, force=force)


def _keep_cache_after_incomplete_listing(items: object, *, force: bool) -> None:
    """订阅列表没读全：缓存原样保留，不清空、不截断，也不记成刚刷新过。

    缓存还是换 MediaHelp 之前那个实例的就清掉：订阅菜单这类直接读缓存的地方不能显示旧实例的订阅。
    强制刷新的调用方要在刷新后的缓存上做决定（Forward 订阅任务据此清 pending、分享链接据此判断要不要新建订阅），
    所以抛错让它们知道这次没刷新成；后台刷新只记日志，继续用旧缓存。
    """
    global SUB_CACHE_INSTANCE_KEY
    if SUB_CACHE_INSTANCE_KEY and SUB_CACHE_INSTANCE_KEY != mediahelp_instance_key():
        SUB_CACHE.clear()
        SUB_CACHE_INSTANCE_KEY = mediahelp_instance_key()
    fields = {"旧缓存条数": len(SUB_CACHE), "强制刷新": force, "返回类型": type(items).__name__}
    if not force:
        biz.detail("ℹ️ 订阅缓存这次没刷新：MediaHelp 订阅列表没读全，继续用旧缓存。", **fields)
        return
    biz.warn("⚠️ 订阅缓存这次没刷新：MediaHelp 订阅列表没读全，旧缓存原样保留。建议检查 MediaHelp 是否可用。", **fields)
    raise MediaHelpSubscriptionListUnavailable("读取 MediaHelp 订阅列表失败（有一页没拿到），请稍后重试")


def is_season_subscribed_from_cache(tmdb_id: int, season: Optional[int], media_type: str = "") -> bool:
    try:
        tmdb_num = int(tmdb_id)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [订阅缓存季数判断]忽略无效 TMDB ID：无法将输入转换为整数。"
            "可能原因：调用方传入了非数字 mediaid 或异常类型。"
            "影响：返回未订阅，避免状态查询因坏输入中断",
            tmdb_id=repr(tmdb_id),
            reason=type(e).__name__,
        )
        return False

    entry = get_sub_entry(tmdb_num, media_type)
    if not entry:
        return False

    if not get_enable_season_filter():
        return True

    is_all, seasons_int = _parse_selected_seasons(entry.get("selected_seasons"))
    if is_all:
        return True

    if season is None:
        return True

    try:
        season_num = int(season)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [订阅缓存季数判断]忽略无效 season：无法将输入转换为季数。"
            "可能原因：调用方传入了非数字季数字符串或异常类型。"
            "影响：返回未订阅，避免状态查询因坏输入中断",
            season=repr(season),
            reason=type(e).__name__,
        )
        return False

    return season_num in set(int(x) for x in seasons_int)


__all__ = [
    "SUB_CACHE",
    "SUB_CACHE_TIME",
    "SUB_CACHE_LAST_REFRESH_ATTEMPT",
    "get_subscriptions_snapshot",
    "get_sub_entry",
    "refresh_sub_cache",
    "is_season_subscribed_from_cache",
]


def get_cached_count() -> int:
    """Return number of cached subscriptions in memory."""
    if native_selected():
        return len(_native_snapshot())
    try:
        return int(len(SUB_CACHE or {}))
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：get_cached_count 内部发生异常，已降级继续（不影响主流程）。"
            "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:get_cached_count",
            site="get_cached_count",
            exc_info=True,
        )
        return 0


async def refresh_sub_cache_strict() -> dict:
    """Return a complete list after a validated refresh."""
    if native_selected():
        await _refresh_native_cache()
        return _native_snapshot()
    with mediahelp_target():
        return await _refresh_sub_cache_strict()


async def _refresh_sub_cache_strict() -> dict:
    if not have_token():
        raise SubscriptionStateUnavailable("state_unavailable: MediaHelp token missing")
    async with _get_sub_cache_lock():
        try:
            items = await mh_list_subscriptions(strict=True)
        except (httpx.HTTPError, OSError, RuntimeError, ValueError, TypeError) as exc:
            raise SubscriptionStateUnavailable(f"state_unavailable: strict subscription refresh failed ({type(exc).__name__})") from exc
        assert_mediahelp_target_current()
        if not isinstance(items, list):
            raise SubscriptionStateUnavailable("state_unavailable: invalid subscription list")
        for item in items:
            if not isinstance(item, dict):
                raise SubscriptionStateUnavailable("state_unavailable: invalid remote subscription record")
            params = item.get("params") or {}
            info = item.get("subscription_info") or {}
            if not isinstance(params, dict) or not isinstance(info, dict) or _parse_tmdb_id(item, params, info) is None:
                raise SubscriptionStateUnavailable("state_unavailable: unverifiable remote subscription record")
        snapshot = _build_subscription_cache(items)
        _commit_subscription_cache(snapshot, now=time.time(), force=True)
        return copy.deepcopy(snapshot)


def confirm_sub_entry(tmdb_id: int, media_type: str, entry: dict) -> None:
    global SUB_CACHE_INSTANCE_KEY
    assert_mediahelp_target_current()
    if SUB_CACHE_INSTANCE_KEY and SUB_CACHE_INSTANCE_KEY != mediahelp_instance_key():
        SUB_CACHE.clear()
    SUB_CACHE_INSTANCE_KEY = mediahelp_instance_key()
    verified = copy.deepcopy(entry)
    verified.update(tmdb_id=int(tmdb_id), media_type=media_type)
    previous = SUB_CACHE.get((media_type, int(tmdb_id)), {})
    records = previous.get("subscriptions") or []
    if len(records) > 1 and verified.get("raw") and not verified.get("subscriptions"):
        rows = [verified["raw"] if record.get("uuid") == verified["uuid"] else record["raw"] for record in records]
        if any(record.get("uuid") == verified["uuid"] for record in records):
            SUB_CACHE.update(_build_subscription_cache(rows))
            return
    SUB_CACHE[(media_type, int(tmdb_id))] = verified


def invalidate_sub_entry(tmdb_id: int, media_type: str = "") -> None:
    """Invalidate the active backend's cache."""
    if native_selected():
        _NATIVE_CACHE.clear()
        return
    for key, entry in list(SUB_CACHE.items()):
        number = key[1] if isinstance(key, tuple) else key
        if number == int(tmdb_id) and (not media_type or entry.get("media_type") == media_type):
            SUB_CACHE.pop(key, None)


def remove_sub_uuid(tmdb_id: int, media_type: str, uuid: str) -> None:
    if native_selected():
        _NATIVE_CACHE.clear()
        return
    entry = get_sub_entry(tmdb_id, media_type) or {}
    records = entry.get("subscriptions") or [entry]
    remaining = [record for record in records if record.get("uuid") != uuid]
    invalidate_sub_entry(tmdb_id, media_type)
    if remaining:
        cache = _build_subscription_cache([record["raw"] for record in remaining])
        SUB_CACHE.update(cache)
