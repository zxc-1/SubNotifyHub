"""预览图代理的白名单与 referer：/preview 只代理属于该帖的图，不能当开放代理用。

允许两类 URL：
- 帖子自己的图（cover_url + preview_images 解析结果），referer 用帖子 detail_url；
- 该帖番号（含别名）在 crawler.external_metadata_cache 里缓存的第三方预览图，referer 用资料页 provider_url。
不论 provider 和状态：详情页可能展示任一 provider 的缓存，按番号限定已足够。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from crawler.preview_images import PreviewImage, is_fetchable_image_url
from services.crawler.external_metadata import _cached_preview_urls, _number_aliases
from services.crawler.item_query_handlers import pick_cover_url


@dataclass(frozen=True, slots=True)
class PreviewSource:
    url: str
    referer: str | None


@dataclass(frozen=True, slots=True)
class PreviewFetchResult:
    allowed: bool
    image: PreviewImage | None = None


async def _external_referer(pool: Any, *, number: str, url: str) -> str | None:
    """url 在该番号的第三方预览图里时返回 provider_url（可能为空串）；不在时返回 None。"""
    for alias in _number_aliases(number):
        rows = await pool.fetchall(
            "SELECT provider, provider_url, preview_urls_json FROM crawler.external_metadata_cache WHERE number = $1",
            alias,
        )
        for row in rows:
            if url in _cached_preview_urls(row):
                return str(row.get("provider_url") or "")
    return None


async def resolve_preview_source(pool: Any, *, article_id: int, url: str) -> PreviewSource | None:
    target = str(url or "").strip()
    if not target or not is_fetchable_image_url(target):
        return None
    row = await pool.fetchone_optional(
        "SELECT detail_url, preview_images, cover_url, number FROM public.article WHERE id = $1::bigint",
        article_id,
    )
    if not row:
        return None
    cover, gallery = pick_cover_url(row.get("cover_url"), row.get("preview_images"))
    if target == cover or target in gallery:
        return PreviewSource(url=target, referer=str(row.get("detail_url") or "").strip() or None)
    provider_url = await _external_referer(pool, number=str(row.get("number") or ""), url=target)
    if provider_url is None:
        return None
    return PreviewSource(url=target, referer=provider_url.strip() or None)


__all__ = ["PreviewFetchResult", "PreviewSource", "resolve_preview_source"]
