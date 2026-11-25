from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Callable

from services.crawler.created_at_sql import created_within_hours
from services.crawler.numbering import extract_number

# Step 5 decision: item_query_handlers 继续复用为 owner module，收口列表查询与
# shape helper；usecases 只保留 facade，不再重新拼接 function bag。

QUEUED_TASK_STATUSES = frozenset({"pending", "running", "submitted"})


class ItemsQueryError(ValueError):
    def __init__(self, message: str, *, field: str, value: Any):
        super().__init__(message)
        self.field = field
        self.value = value


def parse_items_query(
    *,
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
    limit = int(limit or 50)
    if limit < 1:
        limit = 1
    if limit > 200:
        raise ItemsQueryError("limit must be <= 200", field="limit", value=limit)

    range0 = (range or "all").strip().lower()
    if range0 not in {"all", "24h", "7d"}:
        raise ItemsQueryError("range must be one of all/24h/7d", field="range", value=range0)

    sort0 = (sort or "newest").strip().lower()
    if sort0 not in {"newest", "oldest"}:
        raise ItemsQueryError("sort must be one of newest/oldest", field="sort", value=sort0)

    status0 = (status or "").strip().lower()
    if status0 and status0 not in {"undelivered", "queued", "delivered", "failed"}:
        raise ItemsQueryError("status must be one of undelivered/queued/delivered/failed", field="status", value=status0)

    emby0 = (emby or "").strip().lower()
    if emby0 and emby0 not in {"in", "out"}:
        raise ItemsQueryError("emby must be one of in/out", field="emby", value=emby0)

    cursor_time: datetime | None = None
    cursor_id: int | None = None
    cursor0 = (cursor or "").strip()
    if cursor0:
        try:
            parts = cursor0.split("|", 1)
            cursor_time = datetime.fromisoformat(parts[0])
            cursor_id = int(parts[1])
        except Exception as exc:
            raise ItemsQueryError("invalid cursor", field="cursor", value=cursor0) from exc

    return {
        "limit": limit,
        "offset": max(0, int(offset or 0)),
        "cursor": cursor0,
        "cursor_time": cursor_time,
        "cursor_id": cursor_id,
        "q": (q or "").strip(),
        "source": (source or "").strip(),
        "section": (section or "").strip(),
        "status": status0,
        "emby": emby0,
        "range": range0,
        "sort": sort0,
    }


def _parse_preview_images(raw0: Any) -> tuple[str, list[str]]:
    raw = str(raw0 or "").strip()
    if not raw:
        return "", []
    urls: list[str] = []
    if raw.lstrip().startswith("["):
        try:
            arr = json.loads(raw)
            if isinstance(arr, list):
                urls = [str(item).strip() for item in arr if str(item).strip()]
        except Exception:
            urls = []
    if urls:
        normalized: list[str] = []
        for item in urls:
            parts = item.split(",") if "," in item else [item]
            normalized.extend(part.strip() for part in parts if part.strip())
        urls = normalized
    else:
        urls = [part.strip() for part in (raw.split(",") if "," in raw else raw.split()) if part.strip()]
    cover = urls[0] if urls else ""
    return cover, urls


def pick_cover_url(explicit_cover_url: Any, preview_images_raw: Any) -> tuple[str, list[str]]:
    explicit = str(explicit_cover_url or "").strip()
    preview_cover, preview_urls = _parse_preview_images(preview_images_raw)
    if explicit:
        gallery = [url for url in preview_urls if url != explicit]
        return explicit, gallery
    # 无显式封面：第 0 张被当封面，画廊须剔除它，避免封面与画廊主图重复同一张。
    return preview_cover, preview_urls[1:]


def derive_delivery_state(*, delivered: Any, failed: Any, last_task_status: Any) -> dict[str, Any]:
    delivered0 = bool(delivered)
    last_status = str(last_task_status or "").strip().lower()
    queued = (not delivered0) and last_status in QUEUED_TASK_STATUSES
    failed0 = bool(failed) and not delivered0 and not queued
    status = "delivered" if delivered0 else ("queued" if queued else ("failed" if failed0 else "undelivered"))
    return {
        "delivered": delivered0,
        "queued": queued,
        "failed": failed0,
        "status": status,
    }


def map_item_row(row: dict[str, Any]) -> dict[str, Any]:
    mapped = dict(row)
    cover, _ = pick_cover_url(mapped.get("cover_url"), mapped.get("preview_images"))
    mapped["cover_url"] = cover
    mapped.update(
        derive_delivery_state(
            delivered=mapped.get("delivered"),
            failed=mapped.get("failed"),
            last_task_status=mapped.get("last_task_status"),
        )
    )
    return mapped


_NO_TASK_COLUMNS = """
    FALSE AS delivered,
    FALSE AS failed,
    0 AS tasks_count,
    '' AS last_task_status,
    NULL AS last_task_at
"""

_TASK_COLUMNS = """
    COALESCE(dt.delivered, 0) AS delivered,
    COALESCE(dt.failed, 0) AS failed,
    COALESCE(dt.tasks_count, 0) AS tasks_count,
    COALESCE(dt.last_status, '') AS last_task_status,
    dt.last_task_at AS last_task_at
"""


def _tasks_join_sql(where_sql: str = "") -> str:
    """每篇文章的投递汇总；where_sql 限定只汇总哪些文章（状态筛选要看全部，一页只看这页的）。"""
    return f"""
    LEFT JOIN (
        SELECT
            s.article_id AS article_id,
            CASE WHEN LOWER(COALESCE(s.last_status, '')) = 'success' THEN 1 ELSE 0 END AS delivered,
            CASE WHEN LOWER(COALESCE(s.last_status, '')) = 'failed' THEN 1 ELSE 0 END AS failed,
            s.tasks_count AS tasks_count,
            s.last_status AS last_status,
            s.last_task_at AS last_task_at
        FROM (
            SELECT
                t.article_id AS article_id,
                COUNT(*) AS tasks_count,
                (
                    SELECT t2.status
                    FROM crawler.crawler_delivery_tasks t2
                    WHERE t2.article_id = t.article_id
                    ORDER BY COALESCE(t2.updated_at, t2.created_at) DESC, t2.created_at DESC
                    LIMIT 1
                ) AS last_status,
                MAX(COALESCE(t.updated_at, t.created_at)) AS last_task_at
            FROM crawler.crawler_delivery_tasks t
            {where_sql}
            GROUP BY t.article_id
        ) s
    ) dt ON dt.article_id = a.id
    """


_TRIGRAM_MIN_CHARS = 3


def _fts_phrase(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def _search_clause(q_text: str, params: list[Any]) -> str:
    """搜索框：标题 / 番号 / TID 子串，或番号归一后相等。追加参数并返回 WHERE 条件。"""
    number = extract_number(q_text)
    fts_text = q_text.replace("\x00", "")
    if len(fts_text) < _TRIGRAM_MIN_CHARS:
        # trigram 对不足 3 个字的词没有索引项，只能逐行比
        pattern = f"%{q_text}%"
        params.extend([pattern, pattern])
        title_idx, tid_idx = len(params) - 1, len(params)
        return f"(a.title ILIKE ${title_idx} OR COALESCE(a.number,'') ILIKE ${title_idx} OR CAST(a.tid AS TEXT) LIKE ${tid_idx})"

    params.append(_fts_phrase(fts_text))
    substring_sql = f"SELECT rowid FROM public.article_trgm WHERE article_trgm MATCH ${len(params)}"
    if not number:
        return f"a.id IN ({substring_sql})"
    # 「abc123」要找到 ABC-123，但不能带上 ABC-1234：用索引缩小范围后再比整个番号
    params.append(_fts_phrase(number))
    number_hits_sql = f"SELECT rowid FROM public.article_trgm WHERE article_trgm MATCH ${len(params)}"
    params.append(number)
    number_sql = f"SELECT n.id FROM public.article n WHERE n.id IN ({number_hits_sql}) AND n.number = ${len(params)}"
    return f"a.id IN ({substring_sql} UNION {number_sql})"


def _build_item_filters(query: dict[str, Any], *, has_tasks: bool, include_cursor: bool = True, for_count: bool = False) -> tuple[list[str], list[Any]]:
    where_clauses: list[str] = []
    params: list[Any] = []
    if query["q"]:
        where_clauses.append(_search_clause(str(query["q"]), params))
    if query["source"]:
        params.append(query["source"])
        where_clauses.append(f"a.source = ${len(params)}")
    if query["section"]:
        params.append(query["section"])
        where_clauses.append(f"COALESCE(NULLIF(a.section,''), NULLIF(a.category,'')) = ${len(params)}")
    if query["range"] == "24h":
        where_clauses.append(created_within_hours("a.created_at", 24))
    elif query["range"] == "7d":
        where_clauses.append(created_within_hours("a.created_at", 24 * 7))
    if query.get("emby") == "in":
        # COUNT 用内连接 + 等值条件，从 flags 的 emby 索引出发；列表页按排序索引读到够一页就停，保持原样
        where_clauses.append("f.emby = 1" if for_count else "COALESCE(f.emby, 0) = 1")
    elif query.get("emby") == "out":
        where_clauses.append("COALESCE(f.emby, 0) = 0")

    if has_tasks and query["status"]:
        queued_last_status_sql = "LOWER(COALESCE(dt.last_status, '')) IN ('pending', 'running', 'submitted')"
        status_filters = {
            "delivered": "COALESCE(dt.delivered, 0) = 1",
            "queued": f"COALESCE(dt.delivered, 0) = 0 AND {queued_last_status_sql}",
            "failed": f"COALESCE(dt.delivered, 0) = 0 AND COALESCE(dt.failed, 0) = 1 AND NOT ({queued_last_status_sql})",
            "undelivered": "COALESCE(dt.delivered, 0) = 0 AND COALESCE(dt.failed, 0) = 0 AND COALESCE(dt.tasks_count, 0) = 0",
        }
        where_clauses.append(status_filters[query["status"]])

    if include_cursor and query["cursor_time"] is not None and query["cursor_id"] is not None:
        # 库里是「YYYY-MM-DD HH:MM:SS」，按字符串比较；绑成带 T 的 ISO 格式时同一秒的行全算「更早」，翻页会重复
        params.extend([query["cursor_time"].isoformat(sep=" "), query["cursor_id"]])
        operator = "<" if query["sort"] == "newest" else ">"
        where_clauses.append(f"(a.created_at, a.id) {operator} (${len(params) - 1}, ${len(params)})")

    return where_clauses, params


def _build_items_sql(*, has_tasks: bool, query: dict[str, Any]) -> tuple[str, list[Any]]:
    """一页文章：先只按索引挑出这页的 id（跳过 OFFSET 时不回表），再取这几行的列和投递汇总。"""
    where_clauses, params = _build_item_filters(query, has_tasks=has_tasks)
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    order_dir = "DESC" if query["sort"] == "newest" else "ASC"
    # created_at 是 NOT NULL；不要包 COALESCE，否则用不上 idx_article_created_id，41.5 万行要整表排序。
    order_sql = f"ORDER BY a.created_at {order_dir}, a.id {order_dir}"
    page_flags_join = "LEFT JOIN public.article_flags f ON f.article_id = a.id" if query.get("emby") else ""
    page_tasks_join = _tasks_join_sql() if has_tasks and query["status"] else ""
    if query["cursor_time"] is not None and query["cursor_id"] is not None:
        params.append(query["limit"])
        limit_sql = f"LIMIT ${len(params)}"
    else:
        params.extend([query["limit"], query["offset"]])
        limit_sql = f"LIMIT ${len(params) - 1} OFFSET ${len(params)}"
    tasks_cols = _TASK_COLUMNS if has_tasks else _NO_TASK_COLUMNS
    tasks_join = _tasks_join_sql("WHERE t.article_id IN (SELECT id FROM page)") if has_tasks else ""
    sql = f"""
    WITH page AS (
        SELECT a.id AS id
        FROM public.article a
        {page_flags_join}
        {page_tasks_join}
        {where_sql}
        {order_sql}
        {limit_sql}
    )
    SELECT
        a.id::text               AS id,
        a.id                     AS article_id,
        a.id::text               AS item_id,
        a.tid                    AS tid,
        a.title                  AS title,
        a.publish_date           AS publish_date,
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
        a.sub_type               AS sub_type,
        a.number                 AS number,
        COALESCE(f.emby, 0)      AS emby,
        {tasks_cols}
    FROM page
    JOIN public.article a ON a.id = page.id
    LEFT JOIN public.article_flags f ON f.article_id = a.id
    {tasks_join}
    {order_sql}
    """
    return sql, params


async def _fetch_page_rows(pool: Any, *, query: dict[str, Any], has_tasks: bool) -> list[dict[str, Any]]:
    sql, params = _build_items_sql(has_tasks=has_tasks, query=query)
    return await pool.fetchall(sql, *params)


async def _fetch_total_count(pool: Any, *, query: dict[str, Any], has_tasks: bool) -> int:
    """匹配当前筛选（不含 cursor/分页）的总条数，供前端算总页数。

    WHERE 与列表页同一套，保证 count 与实际可翻页的结果一致。JOIN 只带筛选用到的：flags 只有
    emby 筛选用、投递任务只有状态筛选用；两者都是每篇至多一行的 LEFT JOIN，去掉不影响条数
    （41 万行时 40 ms → 1.5 ms）。

    「在 Emby」用内连接 + f.emby = 1：左连接再按 COALESCE 过滤只能整表扫 article 逐行查 flags（42 万行 95 ms），
    内连接从 flags 的 emby 索引出发只碰在 Emby 的那些行（5 ms）。
    """
    emby = query.get("emby")
    if emby == "out":
        # emby 只有 0 / 1，没有标记行算不在：总数 − 在 Emby 数，不用整表逐行查 flags（41.5 万行 99 ms → 6 ms）。两条查询之间写入可能差几条，不会为负。
        everything = await _fetch_total_count(pool, query={**query, "emby": ""}, has_tasks=has_tasks)
        in_emby = await _fetch_total_count(pool, query={**query, "emby": "in"}, has_tasks=has_tasks)
        return max(0, everything - in_emby)
    where_clauses, params = _build_item_filters(query, has_tasks=has_tasks, include_cursor=False, for_count=True)
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    flags_join = "JOIN public.article_flags f ON f.article_id = a.id" if emby == "in" else ""
    tasks_join = _tasks_join_sql() if has_tasks and query["status"] else ""
    sql = f"""
    SELECT COUNT(*) AS total
    FROM public.article a
    {flags_join}
    {tasks_join}
    {where_sql}
    """
    rows = await pool.fetchall(sql, *params)
    first = (rows or [{}])[0] if rows else {}
    return int((first or {}).get("total") or 0)


_BOARD_EXPR = "COALESCE(NULLIF(section,''), NULLIF(category,''))"


async def fetch_poster_sections(pool: Any) -> list[str]:
    """海报墙板块筛选项（section 为空时用 category），升序去重。

    每次打开海报墙都要跑。表达式索引上逐个跳到下一个不同的值，几十个板块只读几十次索引；
    DISTINCT 要把索引从头读到尾（41.5 万行冷启动 2–4 s、热 210 ms → 1.4 ms）。
    """
    rows = await pool.fetchall(
        f"""
        WITH RECURSIVE boards(s) AS (
            SELECT MIN({_BOARD_EXPR}) FROM public.article WHERE {_BOARD_EXPR} IS NOT NULL
            UNION ALL
            SELECT (SELECT MIN({_BOARD_EXPR}) FROM public.article WHERE {_BOARD_EXPR} > boards.s)
            FROM boards
            WHERE boards.s IS NOT NULL
        )
        SELECT s FROM boards WHERE s IS NOT NULL
        """
    )
    return [str(row["s"]) for row in rows]


async def fetch_poster_raw_meta(pool: Any, item_ids: list[str]) -> dict[str, Any]:
    """海报墙要补标题 / 链接 / 简介的那几行的 article_meta.raw，按文章 id（字符串）返回；没有 meta 的行不出现。一页一条查询。"""
    ids = [int(item_id) for item_id in item_ids if str(item_id).strip().isdigit()]
    if not ids:
        return {}
    placeholders = ", ".join(f"${n}" for n in range(1, len(ids) + 1))
    rows = await pool.fetchall(f"SELECT article_id, raw FROM public.article_meta WHERE article_id IN ({placeholders})", *ids)
    return {str(row["article_id"]): row["raw"] for row in rows}


def _build_next_cursor(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    last = rows[-1]
    try:
        created_at = last.get("created_at")
        item_id = last.get("id")
        if created_at and item_id:
            created_at_s = created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at)
            return f"{created_at_s}|{int(str(item_id))}"
    except Exception:
        return ""
    return ""


async def query_items_page(pool: Any, *, query: dict[str, Any], has_tasks: bool) -> dict[str, Any]:
    rows = await _fetch_page_rows(pool, query=query, has_tasks=has_tasks)
    total = await _fetch_total_count(pool, query=query, has_tasks=has_tasks)
    return {
        "rows": [dict(row) for row in (rows or [])],
        "total": total,
        "next_cursor": _build_next_cursor(rows),
    }


def build_items_response(
    page: dict[str, Any],
    *,
    query: dict[str, Any],
    resp_ok: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    return resp_ok(
        page["rows"],
        meta={
            "total": page.get("total", 0),
            "next_cursor": page["next_cursor"],
            "range": query["range"],
            "sort": query["sort"],
        },
    )
