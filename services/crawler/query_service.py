from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from core.logging import get_biz_logger
from services.crawler.handler_context import CrawlerHandlerContext

biz = get_biz_logger(__name__)


def _default_resp_ok(data: Any = None, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": meta or {}, "error": None}


def _resolve_request(*, request: Any | None, fallback: Any | None) -> Any:
    request_obj = request or fallback
    if request_obj is None:
        raise TypeError("request is required")
    return request_obj


@dataclass(slots=True)
class CrawlerQueryService:
    context: CrawlerHandlerContext
    parse_item_id: Callable[[Any], int]
    delivery_tasks_table_exists: Callable[[Any], Any]
    parse_items_query: Callable[..., dict[str, Any]]
    items_query_error_cls: type[Exception]
    query_items_page: Callable[..., Any]
    map_item_row: Callable[[dict[str, Any]], dict[str, Any]]
    build_items_response: Callable[..., dict[str, Any]]
    utc_now: Any
    logger: Any

    async def meta(self, *, request: Any | None = None) -> dict[str, Any]:
        del request
        from crawler.config import load_crawler_config

        cfg = load_crawler_config()
        fallback_sehuatang = ["国产原创", "亚洲无码原创", "亚洲有码原创", "高清中文字幕", "素人有码系列", "4K原版", "VR视频区", "欧美无码"]
        fallback_t66y = ["亚洲无码原创", "高清中文字幕", "国产精品", "动漫", "亚洲有码原创", "欧美无码"]
        fallback_x1080x = ["中文字幕", "有码HD", "无码HD", "FC2HD"]

        sections_by_source: dict[str, list[str]] = {
            "sehuatang": list(cfg.sehuatang_sections or []) or fallback_sehuatang,
            "t66y": list(cfg.t66y_sections or []) or fallback_t66y,
            "x1080x": list(cfg.x1080x_sections or []) or fallback_x1080x,
        }
        return self.context.resp_ok(
            {
                "sources": [
                    {"id": "sehuatang", "label": "色花堂"},
                    {"id": "t66y", "label": "T66Y"},
                    {"id": "x1080x", "label": "x1080x"},
                ],
                "sections_by_source": sections_by_source,
                "defaults": {"source": "sehuatang"},
            }
        )

    async def items(
        self,
        *,
        request: Any | None = None,
        limit: int = 50,
        offset: int = 0,
        cursor: str = "",
        q: str = "",
        source: str = "",
        section: str = "",
        status: str = "",
        range: str = "all",
        sort: str = "newest",
    ) -> dict[str, Any]:
        try:
            query = self.parse_items_query(
                limit=limit,
                offset=offset,
                cursor=cursor,
                q=q,
                source=source,
                section=section,
                status=status,
                range=range,
                sort=sort,
            )
        except self.items_query_error_cls as e:
            field = getattr(e, "field", "query")
            value = getattr(e, "value", None)
            return self.context.resp_err("INVALID_PARAM", str(e), details={field: value})

        request_obj = _resolve_request(request=request, fallback=self.context.request)
        pool = await self.context.get_pool(request_obj)
        has_tasks = await self.delivery_tasks_table_exists(pool)
        t0 = self.utc_now()
        page = await self.query_items_page(pool, query=query, has_tasks=has_tasks)
        page["rows"] = [self.map_item_row(row) for row in page["rows"]]
        dt_ms = int((self.utc_now() - t0).total_seconds() * 1000)
        self.logger.info(
            "ℹ️ 爬虫文章列表：查询完成。",
            range=query["range"],
            q=bool(query["q"]),
            source=query["source"],
            section=query["section"],
            status=query["status"],
            cursor=bool(query["cursor"]),
            rows=len(page["rows"] or []),
            duration_ms=dt_ms,
        )
        return self.build_items_response(page, query=query)

    async def item_detail(
        self,
        *,
        request: Any | None = None,
        item_id: int | str,
    ) -> dict[str, Any]:
        request_obj = _resolve_request(request=request, fallback=self.context.request)
        pool = await self.context.get_pool(request_obj)
        item_id_int = self.parse_item_id(item_id)

        row = await pool.fetchone_optional(
            """
            SELECT
                a.id::text               AS id,
                a.id                     AS article_id,
                a.id::text               AS item_id,
                a.tid                    AS tid,
                a.title                  AS title,
                a.publish_date           AS publish_date,
                a.publish_date           AS publish_time,
                a.magnet                 AS magnet,
                a.preview_images         AS preview_images,
                a.detail_url             AS detail_url,
                a.size                   AS size,
                a.section                AS section,
                a.category               AS category,
                a.source                 AS source,
                a.created_at             AS created_at,
                a.updated_at             AS updated_at,
                COALESCE(m.raw, '{}'::jsonb) AS raw
            FROM public.article a
            LEFT JOIN public.article_meta m ON m.article_id = a.id
            WHERE a.id=$1::bigint
            """,
            item_id_int,
        )
        if not row:
            return self.context.resp_err("NOT_FOUND", "item_not_found")

        out = dict(row)
        cover_url, preview_urls = self._parse_preview_images(out.get("preview_images"))
        out["cover_url"] = cover_url
        out["preview_urls"] = preview_urls

        delivered = False
        failed = False
        sub_hit = False
        tasks: list[dict[str, Any]] = []
        if await self.delivery_tasks_table_exists(pool):
            try:
                tasks = await pool.fetchall(
                    """
                    SELECT
                        id, subscription_id, article_id, article_id::text AS item_id,
                        deliver_to, magnet, save_path,
                        status, attempt, max_attempt, run_after, last_error, meta,
                        remote_kind, remote_backend, remote_task_id, remote_status, remote_progress,
                        remote_error_code, remote_error_msg, result_paths,
                        next_poll_at, poll_attempts, last_polled_at, submitted_at, finished_at,
                        notified_at, notify_success, notify_failed,
                        created_at, updated_at
                    FROM crawler.crawler_delivery_tasks
                    WHERE article_id=$1
                    ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC
                    LIMIT 50
                    """,
                    item_id_int,
                )
            except Exception as e:
                self.logger.warn(
                    "⚠️ crawler 文章详情投递任务查询失败：已降级为空列表。",
                    item_id=str(item_id_int),
                    exc=e,
                )
                tasks = []

        if tasks:
            delivered = any(str(t.get("status") or "").lower() == "success" for t in tasks)
            failed = (not delivered) and any(str(t.get("status") or "").lower() == "failed" for t in tasks)
            sub_hit = any(bool(t.get("subscription_id")) for t in tasks)

        out["delivery_tasks"] = tasks
        out["delivered"] = bool(delivered)
        out["failed"] = bool(failed)
        out["sub_hit"] = bool(sub_hit)
        out["status"] = "delivered" if delivered else ("failed" if failed else "undelivered")
        return self.context.resp_ok(out)

    async def cover(self, *, request: Any | None = None, item_id: int | str) -> Any:
        from crawler.cover_cache import get_or_build_cover

        request_obj = _resolve_request(request=request, fallback=self.context.request)
        pool = await self.context.get_pool(request_obj)
        static_dir = (Path(__file__).resolve().parents[2] / "static").resolve()
        item_id_int = self.parse_item_id(item_id)
        res = await get_or_build_cover(pool=pool, item_id=item_id_int, w=360, h=540, static_dir=static_dir)
        return res.path

    async def tasks(
        self,
        *,
        request: Any | None = None,
        limit: int = 50,
        offset: int = 0,
        status: str = "",
        deliver_to: str = "",
    ) -> dict[str, Any]:
        request_obj = _resolve_request(request=request, fallback=self.context.request)
        pool = await self.context.get_pool(request_obj)

        if not await self.delivery_tasks_table_exists(pool):
            return self.context.resp_ok(
                [],
                meta={"hint": "delivery_tasks_table_missing", "action": "Run crawler/db/ddl_sqlite.sql to initialize DB."},
            )

        clauses: list[str] = []
        args: list[Any] = []
        if status:
            clauses.append(f"status=${len(args) + 1}")
            args.append(status)
        if deliver_to:
            clauses.append(f"deliver_to=${len(args) + 1}")
            args.append(deliver_to)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        sql = f"""
        SELECT id, subscription_id, scan_id, article_id, article_id::text AS item_id,
               deliver_to, magnet, save_path,
               status, attempt, max_attempt, run_after, last_error, meta,
               remote_kind, remote_backend, remote_task_id, remote_status, remote_progress,
               remote_error_code, remote_error_msg, result_paths,
               next_poll_at, poll_attempts, last_polled_at, submitted_at, finished_at,
               created_at, updated_at
        FROM crawler.crawler_delivery_tasks
        {where}
        ORDER BY created_at DESC
        LIMIT {int(limit)} OFFSET {int(offset)}
        """
        rows = await pool.fetchall(sql, *args)
        return self.context.resp_ok(rows)

    async def logs(self, *, request: Any | None = None, limit: int = 200) -> dict[str, Any]:
        request_obj = _resolve_request(request=request, fallback=self.context.request)
        buf = getattr(request_obj.app.state, "recent_logs", None)
        if not buf or not hasattr(buf, "tail"):
            return self.context.resp_ok([])
        try:
            return self.context.resp_ok(list(buf.tail(limit)))
        except Exception as e:
            self.logger.warn("⚠️ crawler 最近日志读取失败：已降级为空列表。", limit=int(limit), exc=e)
            return self.context.resp_ok([])

    @staticmethod
    def _parse_preview_images(raw0: Any) -> tuple[str, list[str]]:
        raw = str(raw0 or "").strip()
        if not raw:
            return "", []

        urls: list[str] = []
        stripped = raw.strip()
        if stripped.lstrip().startswith("["):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = []
            if isinstance(parsed, list):
                urls = [str(item).strip() for item in parsed if str(item).strip()]
        if urls:
            normalized: list[str] = []
            for item in urls:
                parts = item.split(",") if "," in item else [item]
                normalized.extend(part.strip() for part in parts if part.strip())
            urls = normalized
        else:
            if "," in stripped:
                urls = [part.strip() for part in stripped.split(",") if part.strip()]
            else:
                urls = [part.strip() for part in stripped.split() if part.strip()]
        cover = urls[0] if urls else ""
        return cover, urls


def build_crawler_query_service(
    *,
    request: Any | None = None,
    get_pool: Callable[[Any], Any],
    resp_err: Callable[..., dict[str, Any]],
    delivery_tasks_table_exists: Callable[[Any], Any],
    parse_items_query: Callable[..., dict[str, Any]],
    items_query_error_cls: type[Exception],
    query_items_page: Callable[..., Any],
    map_item_row: Callable[[dict[str, Any]], dict[str, Any]],
    build_items_response: Callable[..., dict[str, Any]],
    utc_now: Any,
    resp_ok: Callable[..., dict[str, Any]] | None = None,
    logger: Any | None = None,
    parse_item_id: Callable[[Any], int] | None = None,
) -> CrawlerQueryService:
    return CrawlerQueryService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=get_pool,
            resp_ok=resp_ok or _default_resp_ok,
            resp_err=resp_err,
        ),
        parse_item_id=parse_item_id or (lambda value: int(value)),
        delivery_tasks_table_exists=delivery_tasks_table_exists,
        parse_items_query=parse_items_query,
        items_query_error_cls=items_query_error_cls,
        query_items_page=query_items_page,
        map_item_row=map_item_row,
        build_items_response=build_items_response,
        utc_now=utc_now,
        logger=logger or biz,
    )
