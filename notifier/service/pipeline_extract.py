from __future__ import annotations

from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from domain.events import MetaContext, SourceEvent
from notifier.errors import categorize_exc
from notifier.metadata.av_nfo import parse_av_nfo
from notifier.metadata.emby_meta import extract_local_meta
from notifier.models import EmbyItem, NfoMeta
from notifier.service.emby import (
    _build_emby_backdrop_url_for_item,
    _build_emby_primary_url_for_item,
    _extract_path_from_item_raw,
)
from notifier.service.enrich_merge import _merge_nfo_into_local
from notifier.service.local_files import _find_nfo_for_path
from notifier.service.process_utils import _inc_library_metric
from notifier.utils import extract_code, guess_actresses_from_path

biz = get_biz_logger(__name__)


async def extract_meta(payload: Dict[str, Any] | SourceEvent) -> Optional[MetaContext]:
    """extract_meta: webhook payload -> parsed EmbyItem + LocalMeta + NFO merge + path guesses.

    This step is mostly pure parsing/IO-light logic so it is easy to unit test with small payload fixtures.
    """
    with biz.entry(domain="Pipeline", action="extract_meta", group_title="提取元数据"):
        biz.step("解析 Payload", i=1, total=5)

        # Accept both raw dict payload and typed SourceEvent.
        source_event: SourceEvent
        if isinstance(payload, SourceEvent):
            source_event = payload
            payload_dict: Dict[str, Any] = dict(source_event.raw or {})
        else:
            payload_dict = payload or {}
            source_event = SourceEvent.from_payload(payload_dict)

        item_raw = payload_dict.get("Item") or {}
        payload = payload_dict
        if not item_raw:
            biz.warning("Webhook payload 中没有 Item 字段", stage="pipeline_extract", reason="missing_item")
            return None

        library_name = payload.get("LibraryName")
        _inc_library_metric(library_name)

        try:
            item = EmbyItem.model_validate(item_raw)
        except Exception as exc:
            biz.fail("解析 Emby Item 失败", exc=exc, category=categorize_exc(exc))
            return None

        path = _extract_path_from_item_raw(item_raw)
        biz.detail(
            "ℹ️ [Emby Item 解析]完成：成功解析 Emby webhook 中的媒体项目信息。包含：项目 ID、名称、类型等基础元数据",
            id=item.Id,
            name=item.Name,
            type=item.Type,
        )

        # 1) 本地 meta（来自 Emby）
        biz.step("提取本地 Meta", i=2, total=5)
        local_meta = extract_local_meta(item, library_name)
        local_meta.path = path
        biz.detail("本地 Meta 提取完成", media_type=getattr(local_meta, "media_type", None), path=path)

        # 预先构造 Emby 图片 URL（poster / fanart）
        try:
            local_meta.emby_primary_url = _build_emby_primary_url_for_item(item_raw, item, local_meta)
        except (ValueError, TypeError, AttributeError):
            local_meta.emby_primary_url = None
        try:
            local_meta.emby_backdrop_url = _build_emby_backdrop_url_for_item(item_raw, item, local_meta)
        except (ValueError, TypeError, AttributeError):
            local_meta.emby_backdrop_url = None

        # 兼容字段：历史上 emby_image_url 用作"远程兜底图"，这里保持为 primary
        if getattr(local_meta, "emby_primary_url", None):
            local_meta.emby_image_url = local_meta.emby_primary_url

        # 从 payload 里提取演员列表（People 字段）
        people = item_raw.get("People") or []
        try:
            local_meta.actors = [p.get("Name") for p in people if isinstance(p, dict) and p.get("Type") == "Actor" and p.get("Name")]
        except (AttributeError, TypeError, KeyError):
            local_meta.actors = []

        # 2) NFO
        biz.step("解析 NFO 文件", i=3, total=5)
        nfo_meta: Optional[NfoMeta] = None
        if path:
            try:
                nfo_path = _find_nfo_for_path(path)
            except (OSError, ValueError):
                nfo_path = None
            if nfo_path:
                biz.detail("找到 NFO 文件", path=nfo_path)
                try:
                    nfo_meta = parse_av_nfo(nfo_path)
                except (ValueError, TypeError, OSError) as exc:
                    biz.detail(f"解析 NFO 失败 - path={nfo_path}, 原因={type(exc).__name__}")
                    nfo_meta = None
                if nfo_meta:
                    try:
                        local_meta = _merge_nfo_into_local(local_meta, nfo_meta)
                    except (ValueError, TypeError, AttributeError) as exc:
                        biz.warning(
                            "合并 NFO 到 LocalMeta 失败",
                            stage="pipeline_extract",
                            err=type(exc).__name__,
                            reason=str(exc)[:200],
                        )

        biz.detail(
            "ℹ️ [NFO 文件解析]结果：NFO 文件解析流程已完成。NFO 文件包含额外的媒体元数据（如演员、番号、评分等），用于补充 Emby 信息",
            found=bool(nfo_meta),
        )

        # 3) 路径推断演员 & 番号
        biz.step("路径推断", i=4, total=5)
        if path:
            try:
                actresses_from_path = guess_actresses_from_path(path)
                for name in actresses_from_path:
                    if name and name not in local_meta.actresses:
                        local_meta.actresses.append(name)
            except (ValueError, TypeError, OSError):
                pass

            if not local_meta.code:
                try:
                    code = extract_code(path)
                    if code:
                        local_meta.code = code
                except (ValueError, TypeError):
                    pass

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
