from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from core.logging import get_biz_logger
from crawler.config import load_crawler_config
from crawler.plugins.source_metadata import build_sources_meta_from_config
from crawler.preview_cache import fetch_cached_preview
from services.crawler.admin_runtime_snapshot import build_ui_config
from services.crawler.candidate_ranker import DeliveryRanking, rank_candidates_for_delivery
from services.crawler.external_metadata import get_external_meta_for_chain
from services.crawler.external_metadata_config import external_metadata_config_from_storage
from services.crawler.external_metadata_registry import ProviderChainContext, chain_for_context, registered_provider_names
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.item_query_handlers import (
    ItemsQueryError,
)
from services.crawler.item_query_handlers import (
    build_items_response as _build_items_response,
)
from services.crawler.item_query_handlers import (
    derive_delivery_state as _derive_delivery_state,
)
from services.crawler.item_query_handlers import (
    map_item_row as _map_item_row,
)
from services.crawler.item_query_handlers import (
    parse_items_query as _parse_items_query,
)
from services.crawler.item_query_handlers import (
    pick_cover_url as _pick_cover_url,
)
from services.crawler.item_query_handlers import (
    query_items_page as _query_items_page,
)
from services.crawler.preview_source import PreviewFetchResult, resolve_preview_source

biz = get_biz_logger(__name__)


def _default_resp_ok(data: Any = None, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": meta or {}, "error": None}


def _resolve_request(*, request: Any | None, fallback: Any | None) -> Any:
    request_obj = request or fallback
    if request_obj is None:
        raise TypeError("request is required")
    return request_obj


def _ranking_to_detail_dict(ranking: DeliveryRanking | None) -> dict[str, Any]:
    if ranking is None:
        return {"group_key": "", "best_article_id": "", "candidates": []}
    return {
        "group_key": ranking.group_key,
        "best_article_id": str(ranking.best.article_id if ranking.best else ""),
        "candidates": [candidate.to_meta() for candidate in ranking.candidates],
    }


def _provider_chain_context_from_row(row: dict[str, Any]) -> ProviderChainContext:
    raw_tags = row.get("tags")
    tags = tuple(str(item) for item in raw_tags) if isinstance(raw_tags, list | tuple) else ()
    return ProviderChainContext(
        number=str(row.get("number") or ""),
        title=str(row.get("title") or ""),
        source=str(row.get("source") or ""),
        section=str(row.get("section") or row.get("category") or ""),
        tags=tags,
    )


def _provider_chain_for_row(row: dict[str, Any]) -> tuple[str, ...]:
    try:
        config = external_metadata_config_from_storage(build_ui_config(), known_providers=registered_provider_names())
    except (OSError, TypeError, ValueError):
        config = external_metadata_config_from_storage({}, known_providers=registered_provider_names())
    return chain_for_context(_provider_chain_context_from_row(row), config)


@dataclass(slots=True)
class CrawlerQueryService:
    context: CrawlerHandlerContext
    parse_item_id: Callable[[Any], int]
    delivery_tasks_table_exists: Callable[[Any], Any]
    utc_now: Any
    logger: Any

    async def meta(self, *, request: Any | None = None) -> dict[str, Any]:
        del request
        cfg = load_crawler_config()
        return self.context.resp_ok(build_sources_meta_from_config(cfg))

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
        emby: str = "",
        range: str = "all",
        sort: str = "newest",
    ) -> dict[str, Any]:
        try:
            query = _parse_items_query(
                limit=limit,
                offset=offset,
                cursor=cursor,
                q=q,
                source=source,
                section=section,
                status=status,
                emby=emby,
                range=range,
                sort=sort,
            )
        except ItemsQueryError as e:
            field = getattr(e, "field", "query")
            value = getattr(e, "value", None)
            return self.context.resp_err("INVALID_PARAM", str(e), details={field: value})

        request_obj = _resolve_request(request=request, fallback=self.context.request)
        pool = await self.context.get_pool(request_obj)
        has_tasks = await self.delivery_tasks_table_exists(pool)
        t0 = self.utc_now()
        page = await _query_items_page(pool, query=query, has_tasks=has_tasks)
        page["rows"] = [_map_item_row(row) for row in page["rows"]]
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
        return _build_items_response(page, query=query, resp_ok=self.context.resp_ok)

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
                a.cover_url              AS cover_url,
                a.detail_url             AS detail_url,
                a.size                   AS size,
                a.section                AS section,
                a.category               AS category,
                a.source                 AS source,
                a.created_at             AS created_at,
                a.updated_at             AS updated_at,
                a.number                 AS number,
                COALESCE(f.emby, 0)      AS emby,
                COALESCE(m.raw, '{}'::jsonb) AS raw
            FROM public.article a
            LEFT JOIN public.article_meta m ON m.article_id = a.id
            LEFT JOIN public.article_flags f ON f.article_id = a.id
            WHERE a.id=$1::bigint
            """,
            item_id_int,
        )
        if not row:
            return self.context.resp_err("NOT_FOUND", "item_not_found")

        out = dict(row)
        cover_url, preview_urls = _pick_cover_url(out.get("cover_url"), out.get("preview_images"))
        out["cover_url"] = cover_url
        out["preview_urls"] = preview_urls
        try:
            out["rank"] = _ranking_to_detail_dict(await rank_candidates_for_delivery(pool, item_id_int, limit=12))
        except Exception as e:
            self.logger.warn(
                "⚠️ crawler 文章详情候选评分失败：已降级为空 rank。",
                item_id=str(item_id_int),
                exc=e,
            )
            out["rank"] = _ranking_to_detail_dict(None)
        number = str(out.get("number") or "").strip()
        try:
            out["external_meta"] = (
                await get_external_meta_for_chain(pool, number, _provider_chain_for_row(out)) if number else {"status": "missing", "provider": "javdb"}
            )
        except Exception as e:
            self.logger.warn(
                "⚠️ crawler 文章详情第三方资料读取失败：已降级为 missing。",
                item_id=str(item_id_int),
                exc=e,
            )
            out["external_meta"] = {"status": "missing", "provider": "javdb"}

        delivered = False
        failed = False
        queued = False
        tasks: list[dict[str, Any]] = []
        if await self.delivery_tasks_table_exists(pool):
            try:
                tasks = await pool.fetchall(
                    """
                    SELECT
                        id, article_id, article_id::text AS item_id,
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
            latest_status = str(tasks[0].get("status") or "").strip().lower()
            delivered = latest_status == "success"
            failed = latest_status == "failed"
            state = _derive_delivery_state(
                delivered=delivered,
                failed=failed,
                last_task_status=tasks[0].get("status"),
            )
            delivered = state["delivered"]
            queued = state["queued"]
            failed = state["failed"]

        out["delivery_tasks"] = tasks
        out["delivered"] = bool(delivered)
        out["queued"] = bool(queued)
        out["failed"] = bool(failed)
        out["status"] = _derive_delivery_state(
            delivered=delivered,
            failed=failed,
            last_task_status=tasks[0].get("status") if tasks else "",
        )["status"]
        return self.context.resp_ok(out)

    async def cover(self, *, request: Any | None = None, item_id: int | str) -> Any:
        from crawler.cover_cache import get_or_build_cover

        request_obj = _resolve_request(request=request, fallback=self.context.request)
        pool = await self.context.get_pool(request_obj)
        static_dir = (Path(__file__).resolve().parents[2] / "static").resolve()
        item_id_int = self.parse_item_id(item_id)
        res = await get_or_build_cover(pool=pool, item_id=item_id_int, w=360, h=540, static_dir=static_dir)
        return res.path

    async def preview(self, *, request: Any | None = None, item_id: int | str, url: str) -> PreviewFetchResult:
        request_obj = _resolve_request(request=request, fallback=self.context.request)
        pool = await self.context.get_pool(request_obj)
        item_id_int = self.parse_item_id(item_id)
        source = await resolve_preview_source(pool, article_id=item_id_int, url=url)
        if source is None:
            return PreviewFetchResult(allowed=False)
        image = await fetch_cached_preview(source.url, referer=source.referer)
        if image is None:
            self.logger.detail(
                "crawler 预览图代理：上游及镜像都没取到图片（或仍在失败冷却期），返回 502。",
                item_id=str(item_id_int),
                host=urlsplit(source.url).hostname or "",
            )
        return PreviewFetchResult(allowed=True, image=image)


def build_crawler_query_service(
    *,
    request: Any | None = None,
    get_pool: Callable[[Any], Any],
    resp_err: Callable[..., dict[str, Any]],
    delivery_tasks_table_exists: Callable[[Any], Any],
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
        utc_now=utc_now,
        logger=logger or biz,
    )
