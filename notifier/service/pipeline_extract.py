from __future__ import annotations

from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from core.secret_mask import redact_secrets_in_text
from domain.events import MetaContext, SourceEvent
from domain.models import EmbyItem, NfoMeta
from notifier.errors import categorize_exc
from notifier.metadata.av_nfo import parse_av_nfo
from notifier.metadata.emby_meta import extract_local_meta
from notifier.service.emby import (
    _build_emby_backdrop_url_for_item,
    _build_emby_primary_url_for_item,
    _extract_path_from_item_raw,
)
from notifier.service.enrich_merge import _merge_nfo_into_local
from notifier.service.local_files import _find_nfo_for_path
from notifier.service.process_utils import _inc_library_metric
from notifier.utils import extract_code, extract_tmdb_id_from_path, guess_actresses_from_path

biz = get_biz_logger(__name__)


def _normalize_source_payload(payload: Dict[str, Any] | SourceEvent) -> tuple[SourceEvent, Dict[str, Any], Dict[str, Any]]:
    if isinstance(payload, SourceEvent):
        source_event = payload
        payload_dict: Dict[str, Any] = dict(source_event.raw or {})
        if not (payload_dict.get("Item") or payload_dict.get("item")) and source_event.item_raw:
            payload_dict["Item"] = dict(source_event.item_raw)
        if source_event.library_name and not (payload_dict.get("LibraryName") or payload_dict.get("libraryName")):
            payload_dict["LibraryName"] = source_event.library_name
        if source_event.library_id and not (payload_dict.get("LibraryId") or payload_dict.get("libraryId")):
            payload_dict["LibraryId"] = source_event.library_id
    else:
        payload_dict = payload or {}
        source_event = SourceEvent.from_payload(payload_dict)
    item_raw = payload_dict.get("Item") or payload_dict.get("item") or {}
    return source_event, payload_dict, item_raw


def _parse_emby_item(item_raw: Dict[str, Any]) -> Optional[EmbyItem]:
    try:
        item = EmbyItem.model_validate(item_raw)
    except Exception as exc:
        biz.fail(
            "❌ 解析 Emby Item 失败：无法将 webhook 的 Item 字段解析为结构化模型。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查 Emby 版本/字段是否变更，并提供 payload 样本用于修复解析器。",
            阶段="提取元数据",
            错误类型=categorize_exc(exc),
            exc=exc,
            原因="Item 解析失败",
            reason="emby_item_validate_failed",
        )
        return None
    biz.ok(
        "✅ 解析事件载荷成功：已解析媒体项目信息（ID/名称/类型）。无需操作。",
        条目ID=item.Id,
        名称=item.Name,
        类型=item.Type,
    )
    return item


def _populate_emby_cover_urls(local_meta, item_raw: Dict[str, Any], item: EmbyItem) -> None:  # type: ignore[no-untyped-def]
    try:
        local_meta.emby_primary_url = _build_emby_primary_url_for_item(item_raw, item, local_meta)
    except (ValueError, TypeError, AttributeError):
        local_meta.emby_primary_url = None
    try:
        local_meta.emby_backdrop_url = _build_emby_backdrop_url_for_item(item_raw, item, local_meta)
    except (ValueError, TypeError, AttributeError):
        local_meta.emby_backdrop_url = None

    if local_meta.emby_primary_url:
        biz.ok(
            "✅ 构建 Emby 海报 URL 成功：已得到 Primary 图片地址，可用于 poster 兜底。无需操作。",
            地址=redact_secrets_in_text(str(local_meta.emby_primary_url))[:260],
        )
        local_meta.emby_image_url = local_meta.emby_primary_url
    else:
        biz.info("ℹ️ 构建 Emby 海报 URL 未命中：该条目未提供 Primary 图片地址。将继续使用 NFO/TMDB/本地文件。")

    if local_meta.emby_backdrop_url:
        biz.ok(
            "✅ 构建 Emby 背景图 URL 成功：已得到 Backdrop 图片地址，可用于 fanart 候选。无需操作。",
            地址=redact_secrets_in_text(str(local_meta.emby_backdrop_url))[:260],
        )
    else:
        biz.info("ℹ️ 构建 Emby 背景图 URL 未命中：该条目未提供 Backdrop 地址。后续将尝试 TMDB/本地 fanart。")


def _extract_actor_names(item_raw: Dict[str, Any]) -> list[str]:
    people = item_raw.get("People") or []
    try:
        return [p.get("Name") for p in people if isinstance(p, dict) and p.get("Type") == "Actor" and p.get("Name")]
    except (AttributeError, TypeError, KeyError):
        return []


def _load_optional_nfo(path: Optional[str], local_meta) -> Optional[NfoMeta]:  # type: ignore[no-untyped-def]
    if not path:
        biz.ok("✅ NFO 处理完成：NFO 解析流程已结束（存在则已合并到本地元数据）。无需操作。", 是否找到NFO=False)
        return None

    try:
        nfo_path = _find_nfo_for_path(path)
    except (OSError, ValueError):
        nfo_path = None

    if not nfo_path:
        biz.info(
            "ℹ️ 查找 NFO 未命中：媒体目录未找到 NFO 文件。将继续使用 Emby/TMDB 信息补全。",
            路径=str(path)[:260],
        )
        biz.ok("✅ NFO 处理完成：NFO 解析流程已结束（存在则已合并到本地元数据）。无需操作。", 是否找到NFO=False)
        return None

    biz.ok(
        "✅ 找到 NFO 文件：将解析以补充封面/番号/演员等信息。无需操作。",
        路径=str(nfo_path)[:260],
    )
    try:
        nfo_meta = parse_av_nfo(nfo_path)
    except (ValueError, TypeError, OSError) as exc:
        biz.warn(
            "⚠️ 解析 NFO 失败：将继续使用 Emby/TMDB 信息补全，不影响通知发送。建议检查 NFO 是否损坏或重新刮削生成。",
            路径=str(nfo_path)[:260],
            错误=type(exc).__name__,
            原因="NFO 解析失败",
            reason="nfo_parse_failed",
            exc=exc,
        )
        biz.ok("✅ NFO 处理完成：NFO 解析流程已结束（存在则已合并到本地元数据）。无需操作。", 是否找到NFO=False)
        return None

    biz.ok("✅ NFO 处理完成：NFO 解析流程已结束（存在则已合并到本地元数据）。无需操作。", 是否找到NFO=True)
    return nfo_meta


def _apply_path_guesses(local_meta, path: Optional[str]) -> None:  # type: ignore[no-untyped-def]
    if not path:
        biz.ok(
            "✅ 路径推断完成：已尽力补齐演员/番号等字段（若缺失则保持为空）。无需操作。",
            演员数=len(getattr(local_meta, "actresses", []) or []),
            番号=str(getattr(local_meta, "code", "") or "")[:80],
        )
        return

    try:
        actresses_from_path = guess_actresses_from_path(path)
        for name in actresses_from_path:
            if name and name not in local_meta.actresses:
                local_meta.actresses.append(name)
    except (ValueError, TypeError, OSError):
        biz.warn(
            "⚠️ 路径推断演员失败：将跳过该推断，不影响通知发送。建议检查路径编码/命名规则是否符合解析器预期。",
            路径=str(path)[:260],
            原因="演员推断异常",
            reason="guess_actresses_failed",
            exc_info=True,
        )

    if not local_meta.code:
        try:
            code = extract_code(path)
            if code:
                local_meta.code = code
        except (ValueError, TypeError):
            biz.warn(
                "⚠️ 路径推断番号失败：将跳过该推断，不影响通知发送。建议检查路径命名是否包含可识别的番号格式。",
                路径=str(path)[:260],
                原因="番号推断异常",
                reason="extract_code_failed",
                exc_info=True,
            )

    if not getattr(local_meta, "tmdb_id", None):
        try:
            tmdb_id_from_path = extract_tmdb_id_from_path(path)
        except Exception:
            tmdb_id_from_path = None
        if tmdb_id_from_path:
            local_meta.tmdb_id = str(tmdb_id_from_path)
            biz.ok(
                "✅ 提取 TMDB_ID 成功：从路径标记解析到 TMDB_ID，将优先用于 TMDB 兜底横图。无需操作。",
                TMDB_ID=str(tmdb_id_from_path),
                来源="path",
            )

    biz.ok(
        "✅ 路径推断完成：已尽力补齐演员/番号等字段（若缺失则保持为空）。无需操作。",
        演员数=len(getattr(local_meta, "actresses", []) or []),
        番号=str(getattr(local_meta, "code", "") or "")[:80],
    )


async def extract_meta(payload: Dict[str, Any] | SourceEvent) -> Optional[MetaContext]:
    """extract_meta: webhook payload -> parsed EmbyItem + LocalMeta + NFO merge + path guesses.

    This step is mostly pure parsing/IO-light logic so it is easy to unit test with small payload fixtures.
    """
    with biz.entry(domain="通知流水线", action="提取元数据", group_title="提取元数据"):
        biz.step("解析事件载荷（Payload）", i=1, total=5)
        source_event, payload_dict, item_raw = _normalize_source_payload(payload)
        payload = payload_dict
        if not item_raw:
            biz.fail(
                "❌ 解析事件载荷失败：Webhook payload 缺少 Item 字段，无法继续构建通知。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议检查 Emby Webhook 配置是否包含 Item 信息，或检查上游是否发送了完整 payload。",
                阶段="提取元数据",
                原因="缺少 Item 字段",
                reason="missing_item",
            )
            return None

        library_name = payload.get("LibraryName")
        _inc_library_metric(library_name)

        item = _parse_emby_item(item_raw)
        if item is None:
            return None

        path = _extract_path_from_item_raw(item_raw)

        # 1) 本地 meta（来自 Emby）
        biz.step("提取本地 Meta（来自 Emby）", i=2, total=5)
        local_meta = extract_local_meta(item, library_name)
        local_meta.path = path
        biz.ok(
            "✅ 提取本地 Meta 成功：已获得媒体类型与路径等基础字段。无需操作。",
            媒体类型=getattr(local_meta, "media_type", None),
            路径=str(path or "")[:260],
        )
        _populate_emby_cover_urls(local_meta, item_raw, item)
        local_meta.actors = _extract_actor_names(item_raw)

        # 2) NFO
        biz.step("解析 NFO 文件（可选）", i=3, total=5)
        nfo_meta = _load_optional_nfo(path, local_meta)
        if nfo_meta:
            try:
                local_meta = _merge_nfo_into_local(local_meta, nfo_meta)
            except (ValueError, TypeError, AttributeError):
                pass

        # 3) 路径推断演员 & 番号
        biz.step("路径推断（演员/番号，兜底）", i=4, total=5)
        _apply_path_guesses(local_meta, path)

        biz.step("构建 MetaContext", i=5, total=5)
        return MetaContext(
            source_event=source_event,
            payload=payload,
            library_name=library_name,
            item_raw=item_raw,
            item=item,
            path=path,
            local_meta=local_meta,
            nfo_meta=nfo_meta,
        )
