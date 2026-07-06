from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from core.logging import get_biz_logger
from crawler.db.sqlite import SQLitePool
from crawler.models.types import Item
from crawler.pipeline.article_identity import build_article_identity
from services.crawler.numbering import extract_number

biz = get_biz_logger(__name__)

_CTRL_RE = re.compile(r"[\x00-\x1F\x7F]")


def _clean_section_name(name: str) -> str:
    s = str(name or "").strip()
    if not s:
        return ""
    s = _CTRL_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > 64:
        s = s[:64]
    return s


def _coerce_date(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v
    if isinstance(v, datetime):
        return v.date()
    s = str(v).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except Exception:
        return None


def _normalize_preview_images(item: Item) -> str | None:
    preview_urls = getattr(item, "preview_urls", None) or []
    if not isinstance(preview_urls, list):
        preview_urls = []
    cleaned = [str(x).strip() for x in preview_urls if str(x).strip()]
    return json.dumps(cleaned, ensure_ascii=False) if cleaned else "[]"


def _normalize_section_fields(item: Item) -> tuple[str | None, str | None]:
    section = _clean_section_name(getattr(item, "section", "") or "") or None
    category = _clean_section_name(getattr(item, "category", "") or "") or None
    if not section and category:
        section = category
    return section, category


def _normalize_size_mb(item: Item) -> int | None:
    size_mb = getattr(item, "size_mb", None)
    try:
        return int(round(float(size_mb))) if size_mb is not None else None
    except Exception:
        return None


def _normalize_number(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return extract_number(text) or text


def _build_article_meta_payload(item: Item, *, publish_time: Any) -> dict[str, Any]:
    meta = {
        "source": getattr(item, "source", None),
        "external_id": getattr(item, "external_id", None),
        "hash": getattr(item, "hash", None),
        "publish_time": str(publish_time) if publish_time is not None else None,
        "tags": getattr(item, "tags", None),
        "actors": getattr(item, "actors", None),
        "actors_text": getattr(item, "actors_text", None),
        "resolution": getattr(item, "resolution", None),
        "duration_sec": getattr(item, "duration_sec", None),
        "code": getattr(item, "code", None),
        "studio": getattr(item, "studio", None),
        "cover_url": getattr(item, "cover_url", None),
        "cover_path": getattr(item, "cover_path", None),
        "summary": getattr(item, "summary", None),
        "content": getattr(item, "content", None),
        "author": getattr(item, "author", None),
        "offline_status": getattr(item, "offline_status", None),
        "offline_method": getattr(item, "offline_method", None),
        "offline_job_id": getattr(item, "offline_job_id", None),
        "status": getattr(item, "status", None),
        "ingest_run_id": getattr(item, "ingest_run_id", None),
        "raw": item.raw,
    }
    return {key: value for key, value in meta.items() if value is not None}


def _normalize_item_input(item: Item) -> dict[str, Any]:
    item.raw = item.raw or {}
    detail_url = (getattr(item, "detail_url", "") or "").strip() or None
    title = (getattr(item, "title", "") or "").strip() or ""
    publish_date = getattr(item, "publish_date", None)
    publish_time = getattr(item, "publish_time", None)
    if publish_date is None and publish_time:
        try:
            publish_date = getattr(publish_time, "date", lambda: None)()
        except Exception:
            publish_date = None
    magnet = (getattr(item, "magnet", "") or "").strip() or None
    if not magnet:
        raise ValueError("missing magnet: refuse to write into public.article")
    section, category = _normalize_section_fields(item)
    source = (getattr(item, "website", "") or "").strip() or (getattr(item, "source", "") or "").strip() or None
    identity = build_article_identity(
        source=source or "",
        external_id=getattr(item, "external_id", ""),
        detail_url=detail_url,
        magnet=magnet,
        raw=item.raw,
    )
    sub_type = (getattr(item, "sub_type", "") or "").strip() or None
    meta = _build_article_meta_payload(item, publish_time=publish_time)
    meta["article_identity"] = {
        "source_tid": identity.source_tid,
        "canonical_detail_url": identity.canonical_detail_url,
        "legacy_detail_url": detail_url,
    }
    return {
        "detail_url": identity.canonical_detail_url or detail_url,
        "legacy_detail_url": detail_url,
        "title": title,
        "publish_date": _coerce_date(publish_date),
        "publish_time": publish_time,
        "magnet": magnet,
        "magnet_hash": identity.magnet_hash,
        "source_tid": identity.source_tid,
        "preview_images": _normalize_preview_images(item),
        "cover_url": (getattr(item, "cover_url", "") or "").strip() or None,
        "section": section,
        "category": category,
        "source": source,
        "size": _normalize_size_mb(item),
        "sub_type": sub_type,
        "number": (
            _normalize_number(getattr(item, "number", None)) or _normalize_number(getattr(item, "code", None)) or _normalize_number(extract_number(title))
        ),
        "meta": meta,
    }


def _build_article_identity(payload: dict[str, Any]) -> str:
    fallback_key = f"{payload['source'] or ''}|{payload['title']}|{payload['publish_date'] or ''}"
    return payload["detail_url"] or fallback_key


async def _resolve_section_alias(conn: Any, *, section: str, source: str | None) -> str:
    try:
        row = await conn.fetchrow(
            """
            SELECT canonical_name
            FROM public.crawler_section_alias
            WHERE alias_name = $1
              AND (source = $2 OR source = '')
            ORDER BY (source = '') ASC
            LIMIT 1
            """,
            section,
            source or "",
        )
    except Exception as exc:
        biz.warn_once(
            "⚠️ 采集任务：读取栏目别名失败，已降级继续使用原始栏目名。建议：检查 source_section_alias 表是否存在/可访问。",
            exc=exc,
        )
        return section
    if row and row.get("canonical_name"):
        return _clean_section_name(row["canonical_name"]) or section
    return section


async def _touch_section_directory(conn: Any, *, section: str, source: str | None) -> None:
    try:
        await conn.execute(
            """
            INSERT INTO public.crawler_section (source, name, last_seen_at)
            VALUES ($1,$2,now())
            ON CONFLICT (source, name) DO UPDATE SET last_seen_at = now()
            """,
            source or "",
            section,
        )
    except Exception as exc:
        biz.warn_once(
            "⚠️ 采集任务：回写栏目观察记录失败，已忽略（不影响本次抓取）。建议：检查 crawler_section 表结构与写权限。",
            exc=exc,
        )


async def _govern_section(conn: Any, payload: dict[str, Any]) -> None:
    if not payload["section"]:
        return
    payload["section"] = await _resolve_section_alias(conn, section=payload["section"], source=payload["source"])
    await _touch_section_directory(conn, section=payload["section"], source=payload["source"])


async def _upsert_article_by_detail_url(conn: Any, payload: dict[str, Any]) -> int | None:
    if not payload["detail_url"]:
        return None
    row = await conn.fetchrow(
        """
        INSERT INTO public.article
          (tid, source, title, publish_date, magnet, magnet_hash, preview_images, cover_url,
           detail_url, size, section, category, created_at, updated_at, first_seen_at,
           last_seen_at, sub_type, number)
        VALUES
          ($1, $2, $3, $4, $5, $6, $7, $8,
           $9, $10, $11, $12, now(), now(), now(), now(), $13, $14)
        ON CONFLICT (detail_url)
        WHERE detail_url IS NOT NULL AND detail_url <> ''
        DO UPDATE SET
          tid = COALESCE(public.article.tid, EXCLUDED.tid),
          title = EXCLUDED.title,
          publish_date = COALESCE(EXCLUDED.publish_date, public.article.publish_date),
          magnet = EXCLUDED.magnet,
          magnet_hash = COALESCE(EXCLUDED.magnet_hash, public.article.magnet_hash),
          preview_images = COALESCE(NULLIF(EXCLUDED.preview_images,''), public.article.preview_images),
          cover_url = COALESCE(NULLIF(EXCLUDED.cover_url,''), public.article.cover_url),
          size = COALESCE(EXCLUDED.size, public.article.size),
          section = COALESCE(NULLIF(EXCLUDED.section,''), public.article.section),
          category = COALESCE(NULLIF(EXCLUDED.category,''), public.article.category),
          source = COALESCE(NULLIF(EXCLUDED.source,''), public.article.source),
          sub_type = COALESCE(NULLIF(EXCLUDED.sub_type,''), public.article.sub_type),
          number = COALESCE(EXCLUDED.number, public.article.number),
          last_seen_at = now(),
          updated_at = now()
        RETURNING id
        """,
        payload.get("source_tid"),
        payload["source"] or "",
        payload["title"],
        payload["publish_date"],
        payload["magnet"],
        payload["magnet_hash"],
        payload["preview_images"] or "",
        payload["cover_url"] or "",
        payload["detail_url"],
        payload["size"],
        payload["section"],
        payload["category"],
        payload["sub_type"] or "",
        payload["number"],
    )
    return int(row["id"]) if row else None


async def _find_article_by_identity(conn: Any, payload: dict[str, Any]) -> int | None:
    source = payload["source"] or ""
    source_tid = payload.get("source_tid")
    if source and source_tid is not None:
        row = await conn.fetchrow(
            """
            SELECT id
            FROM public.article
            WHERE source=$1
              AND (tid=$2 OR tid=($2 * 10000))
            ORDER BY CASE WHEN tid=$2 THEN 0 ELSE 1 END
            LIMIT 1
            """,
            source,
            int(source_tid),
        )
        if row:
            return int(row["id"])

    legacy_detail_url = payload.get("legacy_detail_url")
    if legacy_detail_url and legacy_detail_url != payload.get("detail_url"):
        row = await conn.fetchrow("SELECT id FROM public.article WHERE detail_url=$1 LIMIT 1", legacy_detail_url)
        if row:
            return int(row["id"])
    return None


async def _update_article_by_id(conn: Any, article_id: int, payload: dict[str, Any]) -> int:
    await conn.execute(
        """
        UPDATE public.article
        SET
          tid = COALESCE(tid, $15),
          title = COALESCE(NULLIF($2,''), title),
          publish_date = COALESCE($3, publish_date),
          magnet = $4,
          magnet_hash = COALESCE($5, magnet_hash),
          preview_images = COALESCE(NULLIF($6,''), preview_images),
          cover_url = COALESCE(NULLIF($7,''), cover_url),
          detail_url = COALESCE(NULLIF(detail_url,''), NULLIF($8,'')),
          size = COALESCE($9, size),
          section = COALESCE(NULLIF($10,''), section),
          category = COALESCE(NULLIF($11,''), category),
          source = COALESCE(NULLIF($12,''), source),
          sub_type = COALESCE(NULLIF($13,''), sub_type),
          number = COALESCE($14, number),
          last_seen_at = now(),
          updated_at = now()
        WHERE id=$1
        """,
        article_id,
        payload["title"],
        payload["publish_date"],
        payload["magnet"],
        payload["magnet_hash"],
        payload["preview_images"] or "",
        payload["cover_url"] or "",
        payload["detail_url"] or "",
        payload["size"],
        payload["section"],
        payload["category"],
        payload["source"] or "",
        payload["sub_type"] or "",
        payload["number"],
        payload.get("source_tid"),
    )
    return article_id


async def _update_article_without_detail_url(conn: Any, payload: dict[str, Any]) -> int | None:
    if payload["detail_url"]:
        return None
    row = await conn.fetchrow(
        """
        UPDATE public.article
        SET
          magnet = $4,
          magnet_hash = COALESCE($5, magnet_hash),
          preview_images = COALESCE(NULLIF($6,''), preview_images),
          cover_url = COALESCE(NULLIF($7,''), cover_url),
          size = COALESCE($8, size),
          section = COALESCE(NULLIF($9,''), section),
          category = COALESCE(NULLIF($10,''), category),
          source = COALESCE(NULLIF($11,''), source),
          sub_type = COALESCE(NULLIF($12,''), sub_type),
          number = COALESCE($13, number),
          last_seen_at = now(),
          updated_at = now()
        WHERE title = $2
          AND COALESCE(publish_date::text,'') = COALESCE($3::text,'')
          AND COALESCE(source,'') = COALESCE($11,'')
        RETURNING id
        """,
        _build_article_identity(payload),
        payload["title"],
        payload["publish_date"],
        payload["magnet"],
        payload["magnet_hash"],
        payload["preview_images"] or "",
        payload["cover_url"] or "",
        payload["size"],
        payload["section"],
        payload["category"],
        payload["source"] or "",
        payload["sub_type"] or "",
        payload["number"],
    )
    return int(row["id"]) if row else None


async def _insert_article_row(conn: Any, payload: dict[str, Any]) -> int:
    row = await conn.fetchrow(
        """
        INSERT INTO public.article
          (tid, source, title, publish_date, magnet, magnet_hash, preview_images, cover_url,
           detail_url, size, section, category, created_at, updated_at, first_seen_at,
           last_seen_at, sub_type, number)
        VALUES
          ($1, $2, $3, $4, $5, $6, $7, $8,
           $9, $10, $11, $12, now(), now(), now(), now(), $13, $14)
        RETURNING id
        """,
        payload.get("source_tid"),
        payload["source"] or "",
        payload["title"],
        payload["publish_date"],
        payload["magnet"],
        payload["magnet_hash"],
        payload["preview_images"],
        payload["cover_url"],
        payload["detail_url"],
        payload["size"],
        payload["section"],
        payload["category"],
        payload["sub_type"],
        payload["number"],
    )
    return int(row["id"])


async def _upsert_article_row(conn: Any, payload: dict[str, Any]) -> int:
    existing_id = await _find_article_by_identity(conn, payload)
    if existing_id is not None:
        return await _update_article_by_id(conn, existing_id, payload)
    tid = await _upsert_article_by_detail_url(conn, payload)
    if tid is None:
        tid = await _update_article_without_detail_url(conn, payload)
    return tid if tid is not None else await _insert_article_row(conn, payload)


async def _upsert_article_meta(conn: Any, article_id: int, payload: dict[str, Any]) -> None:
    try:
        await conn.execute(
            """
            INSERT INTO public.article_meta (article_id, raw, updated_at)
            VALUES ($1, $2::jsonb, now())
            ON CONFLICT (article_id) DO UPDATE SET
              raw = json_patch(COALESCE(public.article_meta.raw, '{}'), COALESCE(EXCLUDED.raw, '{}')),
              updated_at = now()
            """,
            article_id,
            payload["meta"],
        )
    except Exception as exc:
        biz.warn(
            "article_meta upsert failed (ignored)：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            extra={"article_id": article_id, "source": payload["source"], "detail_url": payload["detail_url"], "err": str(exc)},
        )


async def _ensure_article_flags(conn: Any, article_id: int) -> None:
    await conn.execute(
        """
        INSERT INTO public.article_flags (article_id, created_at, updated_at)
        VALUES ($1, now(), now())
        ON CONFLICT (article_id) DO NOTHING
        """,
        article_id,
    )


async def upsert_item(pool: SQLitePool, item: Item) -> str:
    payload = _normalize_item_input(item)
    async with pool.pool.acquire() as conn:
        async with conn.transaction():
            await _govern_section(conn, payload)
            article_id = await _upsert_article_row(conn, payload)
            await _upsert_article_meta(conn, article_id, payload)
            await _ensure_article_flags(conn, article_id)
            return str(article_id)
