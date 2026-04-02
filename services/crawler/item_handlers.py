from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


async def home_json(
    *,
    request: Any,
    range: str = "all",
    get_pool: Any,
    resp_ok: Any,
    resp_err: Any,
    now_ts: Any,
    home_cache: dict[str, tuple[float, dict[str, Any]]],
    home_cache_ttl_s: float,
    utc_now: Any,
    **_unused: Any,
) -> dict[str, Any]:
    range = (range or "all").strip().lower()
    if range not in {"all", "24h", "7d"}:
        return resp_err("INVALID_PARAM", "range must be one of all/24h/7d", details={"range": range})

    cache_key = f"home:{range}"
    now = now_ts()
    cached = home_cache.get(cache_key)
    if cached and now - cached[0] < home_cache_ttl_s:
        return cached[1]

    try:
        pool = await get_pool(request)
    except Exception:
        resp = resp_ok({"sections": []}, meta={"range": range, "cached": False})
        home_cache[cache_key] = (now, resp)
        return resp

    where = ""
    if range == "24h":
        where = "WHERE create_time >= datetime('now', '-24 hours')"
    elif range == "7d":
        where = "WHERE create_time >= datetime('now', '-7 days')"

    t0 = utc_now()
    try:
        rows = await pool.fetchall(
            f"""
            SELECT COALESCE(NULLIF(section,''), NULLIF(category,''), '其他') AS name,
                   COUNT(*)::int AS count
            FROM public.article
            {where}
            GROUP BY 1
            ORDER BY count DESC
            LIMIT 200
            """
        )
        sections = [{"name": str(r["name"]), "count": int(r["count"])} for r in (rows or [])]
        resp = resp_ok({"sections": sections}, meta={"range": range, "cached": False})
    except Exception as e:
        biz.warn("crawler home_json query failed：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc=e)
        resp = resp_ok({"sections": []}, meta={"range": range, "cached": False})

    dt_ms = int((utc_now() - t0).total_seconds() * 1000)
    biz.info(
        "ℹ️ 爬虫概览接口：分区统计查询完成。",
        range=range,
        rows=len(resp.get("data", {}).get("sections", []) or []),
        duration_ms=dt_ms,
    )
    home_cache[cache_key] = (now, resp)
    return resp


async def meta(*, request: Any, **_unused: Any) -> dict[str, Any]:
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
    return {
        "ok": True,
        "data": {
            "sources": [
                {"id": "sehuatang", "label": "色花堂"},
                {"id": "t66y", "label": "T66Y"},
                {"id": "x1080x", "label": "x1080x"},
            ],
            "sections_by_source": sections_by_source,
            "defaults": {"source": "sehuatang"},
        },
    }


async def items(
    *,
    request: Any,
    limit: int = 50,
    offset: int = 0,
    cursor: str = "",
    q: str = "",
    source: str = "",
    section: str = "",
    status: str = "",
    range: str = "all",
    sort: str = "newest",
    get_pool: Any,
    resp_err: Any,
    delivery_tasks_table_exists: Any,
    parse_items_query: Any,
    items_query_error_cls: type[Exception],
    query_items_page: Any,
    map_item_row: Any,
    build_items_response: Any,
    utc_now: Any,
    **_unused: Any,
) -> dict[str, Any]:
    try:
        query = parse_items_query(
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
    except items_query_error_cls as e:
        return resp_err("INVALID_PARAM", str(e), details={e.field: e.value})

    pool = await get_pool(request)
    has_tasks = await delivery_tasks_table_exists(pool)
    t0 = utc_now()
    page = await query_items_page(pool, query=query, has_tasks=has_tasks)
    page["rows"] = [map_item_row(row) for row in page["rows"]]
    dt_ms = int((utc_now() - t0).total_seconds() * 1000)
    biz.info(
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
    return build_items_response(page, query=query)


async def item_detail(
    *,
    request: Any,
    item_id: int | str,
    get_pool: Any,
    resp_ok: Any,
    resp_err: Any,
    parse_item_id: Any,
    delivery_tasks_table_exists: Any,
    **_unused: Any,
) -> dict[str, Any]:
    pool = await get_pool(request)
    item_id_int = parse_item_id(item_id)

    row = await pool.fetchone_optional(
        """
        SELECT
            a.tid::text              AS id,
            a.tid::text              AS item_id,
            a.title                  AS title,
            a.publish_date           AS publish_date,
            a.publish_date           AS publish_time,
            a.magnet                 AS magnet,
            a.preview_images         AS preview_images,
            a.detail_url             AS detail_url,
            a.size                   AS size,
            a.section                AS section,
            a.category               AS category,
            a.website                AS source,
            a.create_time            AS created_at,
            a.update_time            AS updated_at,
            COALESCE(m.raw, '{}'::jsonb) AS raw
        FROM public.article a
        LEFT JOIN public.article_meta m ON m.tid = a.tid
        WHERE a.tid=$1::bigint
        """,
        item_id_int,
    )
    if not row:
        return resp_err("NOT_FOUND", "item_not_found")

    out = dict(row)

    def _parse_preview_images(raw0: Any) -> tuple[str, list[str]]:
        raw = str(raw0 or "").strip()
        if not raw:
            return "", []
        urls: list[str] = []
        s = raw.strip()
        if s.lstrip().startswith("["):
            try:
                import json as _json

                arr = _json.loads(s)
                if isinstance(arr, list):
                    urls = [str(x).strip() for x in arr if str(x).strip()]
            except Exception:
                urls = []
        if not urls:
            if "," in s:
                urls = [p.strip() for p in s.split(",") if p.strip()]
            else:
                urls = [p.strip() for p in s.split() if p.strip()]
        cover = urls[0] if urls else ""
        return cover, urls

    cover_url, preview_urls = _parse_preview_images(out.get("preview_images"))
    out["cover_url"] = cover_url
    out["preview_urls"] = preview_urls

    delivered = False
    failed = False
    sub_hit = False
    tasks: list[dict[str, Any]] = []
    if await delivery_tasks_table_exists(pool):
        try:
            tasks = await pool.fetchall(
                """
                SELECT
                    id, subscription_id, item_id, deliver_to, magnet, save_path,
                    status, attempt, max_attempt, run_after, last_error, meta,
                    remote_kind, remote_backend, remote_task_id, remote_status, remote_progress,
                    remote_error_code, remote_error_msg, result_paths,
                    next_poll_at, poll_attempts, last_polled_at, submitted_at, finished_at,
                    notified_at, notify_success, notify_failed,
                    created_at, updated_at
                FROM crawler.crawler_delivery_tasks
                WHERE item_id=$1::text
                ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC
                LIMIT 50
                """,
                str(item_id_int),
            )
        except Exception:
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

    return resp_ok(out)


async def cover(*, request: Any, item_id: int | str, get_pool: Any, parse_item_id: Any, **_unused: Any) -> Any:
    from pathlib import Path

    from crawler.cover_cache import get_or_build_cover

    pool = await get_pool(request)
    static_dir = (Path(__file__).resolve().parents[2] / "static").resolve()
    item_id_int = parse_item_id(item_id)
    res = await get_or_build_cover(pool=pool, item_id=item_id_int, w=360, h=540, static_dir=static_dir)
    return res.path


async def tasks(
    *,
    request: Any,
    limit: int = 50,
    offset: int = 0,
    status: str = "",
    deliver_to: str = "",
    get_pool: Any,
    resp_ok: Any,
    delivery_tasks_table_exists: Any,
    **_unused: Any,
) -> dict[str, Any]:
    pool = await get_pool(request)

    if not await delivery_tasks_table_exists(pool):
        return resp_ok([], meta={"hint": "delivery_tasks_table_missing", "action": "Run crawler/db/ddl_sqlite.sql to initialize DB."})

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
    SELECT id, subscription_id, scan_id, item_id, deliver_to, magnet, save_path,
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
    return resp_ok(rows)


async def retry_task(*, request: Any, task_id: str, get_pool: Any, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    from crawler.subscriptions.store import retry_delivery_task

    pool = await get_pool(request)
    await retry_delivery_task(pool, task_id=task_id)
    return resp_ok()


async def retry_failed(*, request: Any, limit: int = 200, get_pool: Any, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    from crawler.subscriptions.store import retry_failed_tasks

    pool = await get_pool(request)
    n = await retry_failed_tasks(pool, limit=limit)
    return resp_ok({"retried": int(n or 0)})


async def logs(*, request: Any, limit: int = 200, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    buf = getattr(request.app.state, "recent_logs", None)
    if not buf:
        return resp_ok([])
    try:
        data = list(buf.tail(limit))
    except Exception:
        data = []
    return resp_ok(data)
