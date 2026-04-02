from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

from core.logging import get_biz_logger
from crawler.models.types import Item
from crawler.pipeline.item_upsert import upsert_item
from crawler.pipeline.job_prepare_flow import DetailJobContext

biz = get_biz_logger(__name__)


async def download_cover_if_needed(ctx: dict[str, Any], item: Item) -> None:
    if (item.cover_path or "").strip():
        return
    cover_url = (item.cover_url or "").strip()
    if not cover_url:
        return
    if not ctx.get("cover_download_enabled"):
        return

    cover_dir = Path(ctx.get("cover_dir") or "data/crawler/covers")
    cover_dir.mkdir(parents=True, exist_ok=True)

    date_part = (item.publish_date or "").strip() or datetime.now().strftime("%Y-%m-%d")
    section = (item.section or item.category or "unknown").strip() or "unknown"
    fname = hashlib.sha1((cover_url + (item.external_id or "") + date_part).encode("utf-8")).hexdigest()
    out_dir = cover_dir / item.source / section / date_part
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{fname}.jpg"
    if out_path.exists():
        item.cover_path = str(out_path)
        return

    try:
        from web_access.asset_service import get_or_create_asset_service
        from web_access.models import AssetRequest

        raw = item.raw if isinstance(item.raw, dict) else {}
        fetch_meta = raw.get("fetch_meta") if isinstance(raw.get("fetch_meta"), dict) else {}
        candidate_raw = raw.get("candidate") if isinstance(raw.get("candidate"), dict) else {}
        candidate_meta = candidate_raw.get("meta") if isinstance(candidate_raw.get("meta"), dict) else {}
        candidate_fetch_meta = candidate_meta.get("fetch_meta") if isinstance(candidate_meta.get("fetch_meta"), dict) else {}
        session_key = str(fetch_meta.get("session_key") or candidate_fetch_meta.get("session_key") or "").strip() or None
        asset_service = get_or_create_asset_service(ctx)
        snapshot = await asset_service.fetch(
            AssetRequest(
                source=item.source,
                url=cover_url,
                purpose="cover",
                referer=(item.detail_url or "").strip() or None,
                session_key=session_key,
                prefer_session=bool(session_key or item.detail_url or raw.get("cover_requires_browser")),
                metadata={
                    "cookies": raw.get("cover_cookies") if isinstance(raw.get("cover_cookies"), dict) else {},
                },
            )
        )
        data = snapshot.body or b""
        if data:
            await asyncio.to_thread(out_path.write_bytes, data)
            item.cover_path = str(out_path)
    except Exception as exc:
        biz.warn(
            "⚠️ 封面下载失败：已跳过封面本地化，不影响条目入库。",
            来源=item.source,
            封面地址=cover_url,
            建议="检查封面地址是否可访问；如不需要封面落地，可设置 CRAWLER_COVER_DOWNLOAD=0。",
            exc=exc,
        )


async def persist_detail_item(context: DetailJobContext, item: Item) -> str:
    await download_cover_if_needed(context.ctx, item)
    return await upsert_item(context.pool, item)
