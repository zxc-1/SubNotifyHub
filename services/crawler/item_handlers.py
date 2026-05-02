from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


async def home_json(
    *,
    request: Any,
    range: str = "all",
    source: str = "",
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

    source = (source or "").strip()
    cache_key = f"home:{range}:{source}"
    now = now_ts()
    cached = home_cache.get(cache_key)
    if cached and now - cached[0] < home_cache_ttl_s:
        return cached[1]

    try:
        pool = await get_pool(request)
    except Exception:
        resp = resp_ok({"sections": []}, meta={"range": range, "source": source, "cached": False})
        home_cache[cache_key] = (now, resp)
        return resp

    where_clauses: list[str] = []
    params: list[Any] = []
    if range == "24h":
        where_clauses.append("create_time >= datetime('now', '-24 hours')")
    elif range == "7d":
        where_clauses.append("create_time >= datetime('now', '-7 days')")
    if source:
        params.append(source)
        where_clauses.append(f"website = ${len(params)}")
    where = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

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
            """,
            *params,
        )
        sections = [{"name": str(r["name"]), "count": int(r["count"])} for r in (rows or [])]
        resp = resp_ok({"sections": sections}, meta={"range": range, "source": source, "cached": False})
    except Exception as e:
        biz.warn("crawler home_json query failed：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc=e)
        resp = resp_ok({"sections": []}, meta={"range": range, "source": source, "cached": False})

    dt_ms = int((utc_now() - t0).total_seconds() * 1000)
    biz.info(
        "ℹ️ 爬虫概览接口：分区统计查询完成。",
        range=range,
        source=source,
        rows=len(resp.get("data", {}).get("sections", []) or []),
        duration_ms=dt_ms,
    )
    home_cache[cache_key] = (now, resp)
    return resp


async def meta(
    *,
    request: Any | None = None,
    query_service: Any,
) -> dict[str, Any]:
    return await query_service.meta(request=request)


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
    query_service: Any,
) -> dict[str, Any]:
    return await query_service.items(
        request=request,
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


async def item_detail(
    *,
    request: Any | None = None,
    item_id: int | str,
    query_service: Any,
) -> dict[str, Any]:
    return await query_service.item_detail(request=request, item_id=item_id)


async def cover(
    *,
    request: Any | None = None,
    item_id: int | str,
    query_service: Any,
) -> Any:
    return await query_service.cover(request=request, item_id=item_id)


async def tasks(
    *,
    request: Any | None = None,
    limit: int = 50,
    offset: int = 0,
    status: str = "",
    deliver_to: str = "",
    query_service: Any,
) -> dict[str, Any]:
    return await query_service.tasks(
        request=request,
        limit=limit,
        offset=offset,
        status=status,
        deliver_to=deliver_to,
    )


async def logs(
    *,
    request: Any | None = None,
    limit: int = 200,
    query_service: Any,
) -> dict[str, Any]:
    return await query_service.logs(request=request, limit=limit)
