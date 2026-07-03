from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.data_paths import resolve_file_with_data_fallback
from core.logging import get_biz_logger
from crawler.db.sqlite import SQLitePool
from crawler.models.types import Item
from crawler.pipeline.item_upsert import upsert_item

if TYPE_CHECKING:
    from crawler.pipeline.job_prepare_flow import DetailJobContext

biz = get_biz_logger(__name__)


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except Exception:
        return str(value)


def clean_meta_for_detail(meta: Any) -> dict[str, Any]:
    if not isinstance(meta, dict):
        return {}
    drop = {"page", "time_field", "raw"}
    out: dict[str, Any] = {}
    for key, value in meta.items():
        if key in drop:
            continue
        out[key] = value
    return out


def extract_fetch_meta(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}

    raw_fetch_meta = payload.get("fetch_meta")
    if isinstance(raw_fetch_meta, dict):
        return {str(key): _json_safe(value) for key, value in raw_fetch_meta.items() if str(key)}

    out: dict[str, Any] = {}
    for key in (
        "fetcher",
        "chain",
        "fallback",
        "fallback_reason",
        "reason",
        "challenge_seen",
        "blocker",
        "signals",
        "success",
        "final_url",
        "status",
        "attempt",
        "latency_ms",
        "session_id",
        "circuit_host",
        "circuit_waited_s",
        "circuit_open_before",
        "circuit_open_after",
        "circuit_failures",
        "circuit_cool_down_left_s",
    ):
        if key in payload:
            out[key] = _json_safe(payload.get(key))
    return out


def _coerce_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except Exception:
        return None


def build_discovered_key(
    *,
    detail_url: str | None,
    source: str | None,
    external_id: str | None,
    title: str,
    publish_date: Any,
) -> str:
    base = detail_url or f"{source or ''}|{external_id or ''}|{title}|{publish_date or ''}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def _dedup_key(queue: str, source: str, kind: str, params: dict[str, Any], *, run_id: str | None = None) -> str:
    payload = json.dumps(
        {"q": queue, "s": source, "k": kind, "p": params, "r": str(run_id or "")},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


async def enqueue_job(
    pool: SQLitePool,
    *,
    queue: str,
    source: str,
    kind: str,
    params: dict[str, Any],
    plan_id: str | None = None,
    run_id: str | None = None,
    plan_name_snapshot: str | None = None,
) -> None:
    dedup_key = _dedup_key(queue, source, kind, params, run_id=run_id)
    job_id = uuid.uuid4()
    await pool.execute(
        """
        INSERT INTO crawler.crawler_jobs (
          id, queue, source, kind, params, dedup_key, status,
          plan_id, run_id, plan_name_snapshot
        )
        VALUES (
          $1::uuid, $2::text, $3::text, $4::text, $5::jsonb, $6::text, 'pending',
          $7::uuid, $8::uuid, $9::text
        )
        ON CONFLICT (dedup_key) DO NOTHING
        """,
        job_id,
        queue,
        source,
        kind,
        params,
        dedup_key,
        plan_id,
        run_id,
        (plan_name_snapshot or "")[:200] if plan_name_snapshot else None,
    )


async def ensure_discovered_table(pool: SQLitePool) -> None:
    await pool.execute(
        """
        CREATE TABLE IF NOT EXISTS crawler.discovered_items (
          key text PRIMARY KEY,
          detail_url text,
          external_id text,
          title text NOT NULL,
          publish_date date,
          source text,
          section text,
          category text,
          preview_images text,
          raw jsonb NOT NULL DEFAULT '{}'::jsonb,
          status text NOT NULL DEFAULT 'discovered',
          last_error text,
          article_id bigint,
          discovered_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    await pool.execute("CREATE INDEX IF NOT EXISTS crawler.idx_discovered_status ON discovered_items(status)")
    await pool.execute("CREATE INDEX IF NOT EXISTS crawler.idx_discovered_updated ON discovered_items(updated_at)")


async def upsert_discovered(
    pool: SQLitePool,
    *,
    key: str,
    detail_url: str | None,
    external_id: str | None,
    title: str,
    publish_date: Any,
    source: str | None,
    section: str | None,
    category: str | None,
    preview_images: str | None,
    raw: dict[str, Any] | None,
    status: str,
    article_id: int | None = None,
    last_error: str | None = None,
) -> None:
    publish_date = _coerce_date(publish_date)
    await pool.execute(
        """
        INSERT INTO crawler.discovered_items
          (key, detail_url, external_id, title, publish_date, source, section, category,
           preview_images, raw, status, last_error, article_id, discovered_at, updated_at)
        VALUES
          ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10::jsonb,$11,$12,$13, now(), now())
        ON CONFLICT (key) DO UPDATE SET
          detail_url = COALESCE(EXCLUDED.detail_url, crawler.discovered_items.detail_url),
          external_id = COALESCE(EXCLUDED.external_id, crawler.discovered_items.external_id),
          title = EXCLUDED.title,
          publish_date = COALESCE(EXCLUDED.publish_date, crawler.discovered_items.publish_date),
          source = COALESCE(EXCLUDED.source, crawler.discovered_items.source),
          section = COALESCE(NULLIF(EXCLUDED.section,''), crawler.discovered_items.section),
          category = COALESCE(NULLIF(EXCLUDED.category,''), crawler.discovered_items.category),
          preview_images = COALESCE(NULLIF(EXCLUDED.preview_images,''), crawler.discovered_items.preview_images),
          raw = json_patch(COALESCE(crawler.discovered_items.raw, '{}'), COALESCE(EXCLUDED.raw, '{}')),
          status = EXCLUDED.status,
          last_error = EXCLUDED.last_error,
          article_id = COALESCE(EXCLUDED.article_id, crawler.discovered_items.article_id),
          updated_at = now()
        """,
        key,
        detail_url,
        external_id,
        title,
        publish_date,
        source,
        section,
        category,
        preview_images,
        raw or {},
        status,
        (last_error or None),
        article_id,
    )


async def download_cover_if_needed(ctx: dict[str, Any], item: Item) -> None:
    if (item.cover_path or "").strip():
        return
    cover_url = (item.cover_url or "").strip()
    if not cover_url:
        return
    if not ctx.get("cover_download_enabled"):
        return

    default_cover_dir = resolve_file_with_data_fallback("/data/crawler/covers", fallback_name="crawler/covers", managed_prefix="/data")[0]
    cover_dir = Path(ctx.get("cover_dir") or default_cover_dir)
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
