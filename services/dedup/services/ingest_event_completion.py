"""入库事件字段补全：library.new 没带文件路径 / 大小 / 判重键时，按条目 ID 回查 Emby 补上再判重。

- 只在事件缺字段时才回查，每次判重最多一次请求（超时由回查函数负责）；事件里已有的值优先，
  只补缺的；ProviderIds 两边合并。
- 补完还缺文件路径、剧集 Id / 季集号，或者电影既没有 TMDB ID、文件名里也没有番号：Emby 多半还没
  刮削完，入库监控按退避重查（见 ingest_event_retry）；次数用完仍补不上才跳过，记一条带「建议：」的告警。
- 只缺文件大小 / TMDB ID（有番号）：照常判重（大小按 0 记、电影改按文件名番号判重），同样说明原因。

同时兼容 Emby 原生 webhook（字段在 Item 里）和插件 / 旧版通知的扁平写法（ItemId / ItemPath 等在顶层）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Optional

from core.logging import get_biz_logger
from services.dedup.services.ingest_event_identity import FILE_ITEM_TYPES, media_size, non_negative_int, path_key, source_path
from services.dedup.services.ingest_library_lookup import ITEM_NOT_FOUND, NOT_CONFIGURED

biz = get_biz_logger(__name__)

ItemFetcher = Callable[[str], Awaitable[tuple[Optional[dict[str, Any]], Optional[str]]]]

# 缺失字段的展示名（写进日志字段）。
PATH = "文件路径"
SIZE = "文件大小"
SERIES_ID = "剧集 Id"
SEASON = "季号"
EPISODE = "集号"
PROVIDER_IDS = "TMDB ID"
# 明确是电影、却既没有 TMDB ID 也认不出番号：没有判重键
TMDB_OR_CODE = "TMDB ID（文件名里也没有番号）"

NO_ITEM_ID = "事件里没有条目 ID"
STILL_MISSING = "Emby 返回的条目也没有这些字段"
RETRY_QUEUE_FULL = "等待重查的入库事件已满"

_ADVICE = {
    NOT_CONFIGURED: "在配置页填好 Emby 地址和 API Key，入库监控才能按条目 ID 回查缺的字段",
    NO_ITEM_ID: "检查 Emby webhook / 通知插件的模板，确认推送里带了条目 ID（Item.Id 或 ItemId）",
    ITEM_NOT_FOUND: "确认 Emby 已扫描完这个条目；webhook 推送早于入库完成时会查不到",
    STILL_MISSING: "在 Emby 里补齐这个条目的元数据（剧集要能识别出季集号）后刷新元数据",
    RETRY_QUEUE_FULL: "整季 / 整库导入结束后，在媒体管理里跑一次重复扫描补上这些条目",
}
_MOVIE_ADVICE = "在 Emby 里给这部电影匹配上 TMDB（识别 → 选对条目）后刷新元数据"
_DEFAULT_ADVICE = "检查 Emby 地址、API Key 与网络连通性；Emby 恢复后推送的入库会照常检测"
# 这些原因是全局性的（Emby 没配置、重查排满），或者电影没匹配 TMDB 这种可能成批出现的情况：按 reason 节流，
# 其余跳过每条都单独提示。
_THROTTLED_SKIP_CAUSES = {NOT_CONFIGURED: "ingest_monitor_event_skipped_no_emby", RETRY_QUEUE_FULL: "ingest_monitor_retry_queue_full"}
_MOVIE_WITHOUT_KEY_REASON = "ingest_monitor_movie_without_tmdb"

# 扁平写法顶层字段 → Item 字段；后写的覆盖先写的，与判重键读字段的优先级一致（ItemType 优先于 Type）。
_FLAT_KEYS = (("Type", "Type"), ("ItemType", "Type"), ("ItemId", "Id"), ("ItemName", "Name"), ("ItemPath", "Path"))
_EPISODE_KEYS = ("SeriesId", "ParentIndexNumber", "IndexNumber", "IndexNumberEnd")


def _present(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def _item_fields(event: Mapping[str, Any]) -> dict[str, Any]:
    """事件里这个条目的字段，统一成 Item 的字段名。

    读取优先级与判重键 / 文件提取一致：Item 里的值优先，缺了才看顶层扁平字段；
    剧集 Id 与季集号只在没有 Item 时才读顶层（与 :func:`event_identity` 一致）。
    """
    item_payload = event.get("Item")
    item = item_payload if isinstance(item_payload, dict) else {}
    fields: dict[str, Any] = {key: event.get(flat_key) for flat_key, key in _FLAT_KEYS if _present(event.get(flat_key))}
    if not item:
        fields.update({key: event[key] for key in _EPISODE_KEYS if key in event})
    fields.update({key: value for key, value in item.items() if _present(value) and key not in ("ProviderIds", "Size")})
    provider_ids = item.get("ProviderIds") if isinstance(item.get("ProviderIds"), dict) else event.get("ProviderIds")
    if isinstance(provider_ids, dict):
        fields["ProviderIds"] = provider_ids
    fields["Size"] = item.get("Size") if "Size" in item else event.get("ItemSize")
    return fields


def missing_event_fields(event: Mapping[str, Any]) -> tuple[str, ...]:
    """判重要用、事件里却缺的字段；剧 / 季 / 合集等文件夹条目不判重，返回空。"""
    fields = _item_fields(event)
    item_type = str(fields.get("Type") or "").strip().lower()
    if item_type not in FILE_ITEM_TYPES:
        return ()
    missing: list[str] = []
    if not _present(fields.get("Path")):
        missing.append(PATH)
    if media_size(fields.get("Size")) <= 0:
        missing.append(SIZE)
    if item_type == "episode":
        if not _present(fields.get("SeriesId")):
            missing.append(SERIES_ID)
        if non_negative_int(fields.get("ParentIndexNumber")) is None:
            missing.append(SEASON)
        if non_negative_int(fields.get("IndexNumber")) is None:
            missing.append(EPISODE)
    elif not isinstance(fields.get("ProviderIds"), dict):
        missing.append(PROVIDER_IDS)
    return tuple(missing)


# 等待重查时记进磁盘的条目字段：判重和回查要用的这些就够了，MediaStreams / 服务器信息这类不存。
_PERSISTED_ITEM_KEYS = ("Id", "Type", "Name", "Path", "Size", "ProviderIds", "ProductionYear", *_EPISODE_KEYS)


def persistable_event(event: Mapping[str, Any]) -> dict[str, Any]:
    """精简后的事件（统一成 Item 写法），给重查记录存盘用；重查时会再按条目 ID 回查 Emby 补全。"""
    fields = _item_fields(event)
    item = {key: fields[key] for key in _PERSISTED_ITEM_KEYS if _present(fields.get(key))}
    return {"Event": "library.new", "Item": item}


def event_item_id(event: Mapping[str, Any]) -> str:
    """事件里的条目 ID（Item.Id，扁平写法是 ItemId）；没有时为空串。"""
    return str(_item_fields(event).get("Id") or "").strip()


def is_movie_event(event: Mapping[str, Any]) -> bool:
    """明确标成电影的条目。没有类型的旧 payload、个人视频（Video）不算：它们本来就可能没有 TMDB。"""
    return str(_item_fields(event).get("Type") or "").strip().lower() == "movie"


def merge_fetched_item(event: Mapping[str, Any], fetched: Mapping[str, Any]) -> dict[str, Any]:
    """把回查到的条目补进事件：事件里已有的值优先，ProviderIds 两边合并；结果统一放进 Item。"""
    current = _item_fields(event)
    kept = {key: value for key, value in current.items() if _present(value) and key not in ("Size", "ProviderIds")}
    merged: dict[str, Any] = {**fetched, **kept}
    if isinstance(fetched.get("ProviderIds"), dict) or isinstance(current.get("ProviderIds"), dict):
        merged["ProviderIds"] = {**_as_dict(fetched.get("ProviderIds")), **_as_dict(current.get("ProviderIds"))}
    sources = _media_sources(fetched)
    if not _present(merged.get("Path")) and len(sources) == 1:
        # .strm 条目的版本路径是远程播放地址，不能当文件路径用
        merged["Path"] = source_path(sources[0], fetched) or None
    current_size = media_size(current.get("Size"))
    merged["Size"] = current_size if current_size > 0 else _size_for_path(fetched, sources, merged.get("Path"))
    return {**event, "Item": merged}


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _media_sources(item: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    sources = item.get("MediaSources")
    return [source for source in sources if isinstance(source, dict)] if isinstance(sources, list) else []


def _size_for_path(fetched: Mapping[str, Any], sources: list[Mapping[str, Any]], path: Any) -> int:
    """新文件的大小：优先取路径相同的那个版本；条目只有一个版本时就是它（路径写法不同、.strm 的版本路径是播放地址时也取它的大小）。

    多个版本又都对不上路径（多版本 .strm）时分不清哪个是新文件，按 0 记。
    """
    key = path_key(path)
    for candidate in (*sources, fetched):
        if path_key(candidate.get("Path")) == key and media_size(candidate.get("Size")) > 0:
            return media_size(candidate.get("Size"))
    if len(sources) <= 1:
        return max([media_size(fetched.get("Size")), *(media_size(source.get("Size")) for source in sources)])
    return 0


@dataclass(frozen=True)
class EventCompletion:
    event: dict[str, Any]
    # 回查失败的原因；回查成功为 None。
    cause: Optional[str] = None


async def complete_event(event: dict[str, Any], fetch_item: ItemFetcher) -> EventCompletion:
    """按条目 ID 回查一次 Emby，把缺的字段补进事件；查不了时原样返回事件并带上原因。"""
    item_id = event_item_id(event)
    if not item_id:
        return EventCompletion(event, NO_ITEM_ID)
    fetched, cause = await fetch_item(item_id)
    if fetched is None:
        return EventCompletion(event, cause or ITEM_NOT_FOUND)
    return EventCompletion(merge_fetched_item(event, fetched))


def warn_incomplete_event(
    event: Mapping[str, Any],
    cause: Optional[str],
    *,
    skipped: bool,
    missing: tuple[str, ...] = (),
    attempts: int = 0,
) -> None:
    """补全后仍缺字段时说明原因。

    ``skipped`` 表示这条事件没有判重键（缺文件路径 / 季集号，或电影既没有 TMDB ID 也没有番号）、不判重；
    ``missing`` 是调用方另外算出的缺失项（如没有判重键的电影），会并进事件本身缺的字段；
    ``attempts`` 是已经按退避重查过的次数。
    """
    event_missing = missing_event_fields(event)
    missing = (*event_missing, *(field for field in missing if field not in event_missing))
    fields = _item_fields(event)
    reason = cause or STILL_MISSING
    if reason == STILL_MISSING and str(fields.get("Path") or "").lower().endswith(".strm"):
        # Emby 正常回答了、只是没有大小：.strm 在提取远程媒体信息前本来就不知道大小（实测 .strm 电影 87%、单集 47% 没有），
        # 不是能在 Emby 里补的元数据，不提示；回查失败导致的缺失照常提示。
        missing = tuple(field for field in missing if field != SIZE)
    if not missing:
        return
    kv: dict[str, Any] = {
        "条目ID": str(fields.get("Id") or ""),
        "条目名称": str(fields.get("Name") or "")[:120],
        "缺少": "、".join(missing),
        "原因": reason,
        "建议": _MOVIE_ADVICE if TMDB_OR_CODE in missing and reason == STILL_MISSING else _ADVICE.get(reason, _DEFAULT_ADVICE),
    }
    if attempts:
        kv["已重查"] = f"{attempts} 次"
    if not skipped:
        biz.warn(
            "⚠️ 入库监控没补全入库事件的字段：缺文件大小的按 0 记，缺 TMDB ID 的电影改按文件名番号判重，重复检测照常进行。建议：按日志字段里的「建议」处理。",
            **kv,
            reason="ingest_monitor_event_partially_completed",
        )
        return
    # 每条跳过都单独提示（这条入库没做重复检测）；Emby 未配置、重查排满、电影没匹配 TMDB 这类可能成批出现的按 reason 节流。
    throttle_reason = _THROTTLED_SKIP_CAUSES.get(reason) or (_MOVIE_WITHOUT_KEY_REASON if TMDB_OR_CODE in missing else None)
    throttle = {"reason": throttle_reason} if throttle_reason else {}
    biz.warn(
        "⚠️ 入库监控跳过一条入库事件：事件缺少判重要用的字段，也没能从 Emby 按条目 ID 补上，这条入库没做重复检测。"
        "建议：按日志字段里的「建议」处理；之后可在媒体管理里跑一次重复扫描补上这一条。",
        **kv,
        **throttle,
    )
