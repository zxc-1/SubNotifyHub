"""任务面板（task-dash）聚合查询。

UI ``static/admin_crawler/`` 任务页期望一个汇总数据接口，包含：
- ``buckets``：分桶数（day=14, week=8, month=6）
- ``daily``：每桶 ``{sht, t66y, x1080x}`` 抓取量
- ``sections``：全 source 的板块分布 ``[{name, value}]``
- ``rhythm``：day=24 小时活跃；week/month 与 buckets 等长
- ``kpi``：``{crawl, deliver, fail, enabled}`` 顶部四指标

实现约束（plan 阶段 3.4）：
- SQL 走 SQLite 兼容写法（``datetime('now', '-N days')`` 风格），与 ``item_handlers.home_json`` 同款
- 表名严格使用 ``public.article`` / ``crawler.crawler_delivery_tasks`` / ``crawler.crawler_plans``
- 投递成功状态 ``status='success'``（**不是** delivered）
- 任意 SQL 失败兜底返回结构完整的零值数据，不让上层 BFF 报 500
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from core.logging import get_biz_logger
from services.crawler.created_at_sql import created_at_utc
from services.crawler.handler_context import CrawlerHandlerContext, ensure_response_envelope
from services.crawler.run_view_service import build_live_run_payload

biz = get_biz_logger(__name__)


# UI 图表 daily 字段名 → public.article.source 取值
_SOURCE_TO_KEY = {
    "sehuatang": "sht",
    "t66y": "t66y",
    "x1080x": "x1080x",
}
_DAILY_KEYS = ("sht", "t66y", "x1080x")

# 导入行的 created_at 带时区偏移，见 created_at_sql。旧写法 substr(created_at, 1, 19) 直接丢掉偏移，
# 把导入行的墙钟当 UTC，节奏钟和日桶会偏 1–2 小时。
_CREATED_AT_UTC = created_at_utc()


async def _query_live_run(pool: Any) -> dict[str, Any] | None:
    """正在跑的 run（最新的一个）；只查 crawler.db 的 runs / jobs，不碰文章表。查询失败照常抛出。"""
    row = await pool.fetchone_optional(
        """
        SELECT
            r.plan_id::text AS plan_id,
            r.plan_name_snapshot AS plan_name,
            j.source AS source,
            CAST(COALESCE(json_extract(j.params, '$.section'), '') AS TEXT) AS section,
            r.summary AS summary,
            r.started_at AS started_at
        FROM crawler.crawler_runs r
        LEFT JOIN crawler.crawler_jobs j
          ON j.run_id = r.id AND j.status='running'
        WHERE r.status='running'
        ORDER BY r.started_at DESC
        LIMIT 1
        """
    )
    return build_live_run_payload(row) if row else None


def _buckets_for(range_: str) -> int:
    if range_ == "week":
        return 8
    if range_ == "month":
        return 6
    return 14


def _bucket_days(range_: str) -> int:
    """每桶代表多少天（用于 SQL 时间窗口）."""
    if range_ == "week":
        return 7
    if range_ == "month":
        return 30
    return 1


def _empty_daily(buckets: int) -> list[dict[str, Any]]:
    return [
        {
            "date": "",
            "total": 0,
            "by_source": {k: 0 for k in _DAILY_KEYS},
            **{k: 0 for k in _DAILY_KEYS},
        }
        for _ in range(buckets)
    ]


def _empty_dashboard(range_: str) -> dict[str, Any]:
    buckets = _buckets_for(range_)
    rhythm_len = 24 if range_ == "day" else buckets
    return {
        "buckets": buckets,
        "daily": _empty_daily(buckets),
        "sections": [],
        "rhythm": [0] * rhythm_len,
        "live_run": None,
        "kpi": {
            "crawl": {"value": 0, "trend": 0, "spark": [0] * buckets},
            "deliver": {"value": 0, "rate": 0, "spark": [0] * buckets},
            "fail": {"value": 0, "spark": [0] * buckets},
            "enabled": {"value": "0/0", "rate": 0},
        },
    }


@dataclass(slots=True)
class CrawlerDashboardService:
    context: CrawlerHandlerContext

    async def task_live(self) -> dict[str, Any]:
        """「正在抓取」轮询用：正在跑的 run + 排队等着跑的手动运行个数，不重算仪表盘聚合。

        连接池或查询出错照常抛出，由路由的统一错误处理返回失败；前端轮询失败时保留上一次的状态。
        """
        from crawler.runtime import manual_runs_waiting

        pool = await self.context.get_pool(self.context.request)
        return self.context.resp_ok({"live_run": await _query_live_run(pool), "queued": manual_runs_waiting()})

    async def task_dashboard(self, *, range: str = "day") -> dict[str, Any]:  # noqa: C901  # modularity: ignore
        rng = (range or "day").strip().lower()
        if rng not in {"day", "week", "month"}:
            rng = "day"
        buckets = _buckets_for(rng)
        bucket_days = _bucket_days(rng)
        total_days = buckets * bucket_days

        try:
            pool = await self.context.get_pool(self.context.request)
        except Exception as e:
            biz.warn(
                "⚠️ task_dashboard：连接池未就绪，返回零值数据。建议：检查数据库连接配置。",
                exc=e,
            )
            return ensure_response_envelope(
                self.context.resp_ok(_empty_dashboard(rng)),
                resp_ok=self.context.resp_ok,
            )

        daily = _empty_daily(buckets)
        now_date = datetime.now(timezone.utc).date()
        for i, point in enumerate(daily):
            days_ago = (buckets - 1 - i) * bucket_days
            point["date"] = (now_date - timedelta(days=days_ago)).isoformat()
        sections: list[dict[str, Any]] = []
        rhythm: list[int] = [0] * (24 if rng == "day" else buckets)
        live_run: dict[str, Any] | None = None

        # ---- daily 抓取量（按 source 分桶）------------------------------
        try:
            # 用 julianday 算自当前时间的天数差，便于按 bucket_days 桶化（SQLite 兼容）
            rows = await pool.fetchall(
                f"""
                SELECT
                    CAST(
                        (julianday('now') - julianday({_CREATED_AT_UTC})) / {bucket_days}
                        AS INTEGER
                    ) AS bucket_idx,
                    source,
                    COUNT(*)::int AS c
                FROM public.article
                WHERE julianday({_CREATED_AT_UTC}) >= julianday('now') - {total_days}
                  AND julianday({_CREATED_AT_UTC}) < julianday('now') + (1.0 / 86400.0)
                GROUP BY 1, 2
                """
            )
            for r in rows or []:
                idx = int(r.get("bucket_idx") or 0)
                if idx < 0 or idx >= buckets:
                    continue
                key = _SOURCE_TO_KEY.get(str(r.get("source") or "").strip())
                if key is None:
                    continue
                # daily[0] 是最旧桶，daily[-1] 是最新桶；查询里 bucket_idx=0 是最新（距离当前 0~bucket_days 天）
                pos = (buckets - 1) - idx
                if 0 <= pos < buckets:
                    count = int(r.get("c") or 0)
                    daily[pos][key] = int(daily[pos].get(key) or 0) + count
                    by_source = dict(daily[pos].get("by_source") or {})
                    by_source[key] = int(by_source.get(key) or 0) + count
                    daily[pos]["by_source"] = by_source
                    daily[pos]["total"] = int(daily[pos].get("total") or 0) + count
        except Exception as e:
            biz.warn("⚠️ task_dashboard daily 查询失败，返回 0：建议：检查 public.article.created_at/source 数据和数据库连接状态。", exc=e)

        # ---- sections 全 source 分布 -----------------------------------
        try:
            rows = await pool.fetchall(
                f"""
                SELECT COALESCE(NULLIF(section,''), NULLIF(category,''), '其他') AS name,
                       COUNT(*)::int AS count
                FROM public.article
                WHERE julianday({_CREATED_AT_UTC}) >= julianday('now') - {total_days}
                GROUP BY 1
                ORDER BY count DESC
                LIMIT 20
                """
            )
            sections = [{"name": str(r.get("name") or ""), "value": int(r.get("count") or 0)} for r in (rows or [])]
        except Exception as e:
            biz.warn("⚠️ task_dashboard sections 查询失败，返回 []：建议：检查 public.article.section/category 数据和数据库连接状态。", exc=e)

        # ---- rhythm ---------------------------------------------------
        if rng == "day":
            try:
                rows = await pool.fetchall(
                    f"""
                    SELECT CAST(strftime('%H', {_CREATED_AT_UTC}) AS INTEGER) AS h,
                           COUNT(*)::int AS c
                    FROM public.article
                    WHERE julianday({_CREATED_AT_UTC}) >= julianday('now') - 1
                    GROUP BY 1
                    """
                )
                rhythm = [0] * 24
                for r in rows or []:
                    h = int(r.get("h") or 0)
                    if 0 <= h < 24:
                        rhythm[h] = int(r.get("c") or 0)
            except Exception as e:
                biz.warn("⚠️ task_dashboard rhythm 查询失败，返回 0：建议：检查 public.article.created_at 数据和数据库连接状态。", exc=e)
                rhythm = [0] * 24
        else:
            rhythm = [int(d.get("total") or 0) for d in daily]

        # ---- KPI: deliver / fail (crawler.crawler_delivery_tasks) -----
        deliver_value = 0
        fail_value = 0
        try:
            row = await pool.fetchone_optional(
                f"""
                SELECT
                    SUM(CASE WHEN status='success' THEN 1 ELSE 0 END)::int AS succ,
                    SUM(CASE WHEN status='failed'  THEN 1 ELSE 0 END)::int AS fail
                FROM crawler.crawler_delivery_tasks
                WHERE created_at >= datetime('now', '-{total_days} days')
                """
            )
            if row:
                deliver_value = int(row.get("succ") or 0)
                fail_value = int(row.get("fail") or 0)
        except Exception as e:
            biz.warn("⚠️ task_dashboard delivery KPI 查询失败，返回 0：建议：检查 crawler.crawler_delivery_tasks 表和数据库连接状态。", exc=e)

        # ---- KPI: enabled plans ---------------------------------------
        enabled_total = 0
        all_total = 0
        try:
            row = await pool.fetchone_optional(
                """
                SELECT
                    COUNT(*)::int AS total,
                    SUM(CASE WHEN enabled THEN 1 ELSE 0 END)::int AS enabled_count
                FROM crawler.crawler_plans
                """
            )
            if row:
                all_total = int(row.get("total") or 0)
                enabled_total = int(row.get("enabled_count") or 0)
        except Exception as e:
            biz.warn("⚠️ task_dashboard plans KPI 查询失败，返回 0：建议：检查 crawler.crawler_plans 表和数据库连接状态。", exc=e)

        try:
            live_run = await _query_live_run(pool)
        except Exception as e:
            biz.warn("⚠️ task_dashboard live_run 查询失败，返回空态：建议：检查 crawler.crawler_runs / crawler.crawler_jobs 数据和数据库连接状态。", exc=e)

        crawl_spark = [int(d.get("total") or 0) for d in daily]
        crawl_value = sum(crawl_spark)
        last = crawl_spark[-1] if crawl_spark else 0
        prev = crawl_spark[-2] if len(crawl_spark) > 1 else 0
        if prev > 0:
            trend = round((last - prev) / prev * 100)
        else:
            trend = 0

        deliver_rate = 0
        if crawl_value > 0:
            deliver_rate = min(100, round(deliver_value / crawl_value * 100))
        deliver_spark = [round(v * (deliver_value / crawl_value)) if crawl_value > 0 else 0 for v in crawl_spark]
        fail_spark = [round(v * (fail_value / crawl_value)) if crawl_value > 0 else 0 for v in crawl_spark]

        enabled_rate = 0
        if all_total > 0:
            enabled_rate = round(enabled_total / all_total * 100)

        payload = {
            "buckets": buckets,
            "daily": daily,
            "sections": sections,
            "rhythm": rhythm,
            "live_run": live_run,
            "kpi": {
                "crawl": {"value": crawl_value, "trend": trend, "spark": crawl_spark},
                "deliver": {"value": deliver_value, "rate": deliver_rate, "spark": deliver_spark},
                "fail": {"value": fail_value, "spark": fail_spark},
                "enabled": {"value": f"{enabled_total}/{all_total}", "rate": enabled_rate},
            },
        }
        return ensure_response_envelope(self.context.resp_ok(payload), resp_ok=self.context.resp_ok)
