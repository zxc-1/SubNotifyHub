"""public.article.created_at 的时间比较片段（SQLite）。

created_at 有两种写法：爬虫入库是无后缀的 UTC（CURRENT_TIMESTAMP）；导入行保留源库文本并带偏移
（"+02"、"+01:00"、isoformat 的 T 分隔）。直接拿字符串和 ``datetime('now', ...)`` 比，会把导入行的
墙钟当 UTC，带 T 的值还会因为 'T' > ' ' 整天算偏。
"""

from __future__ import annotations

# 偏移最多 ±14 小时，字符串预筛放宽 1 天一定是精确条件的超集，只用来少算 julianday。
_PREFILTER_SLACK_HOURS = 24


def created_at_utc(column: str = "created_at") -> str:
    """把只到小时的 "+HH" 补成 "+HH:MM"，julianday / strftime 才会按偏移换算成 UTC；无后缀的值原样按 UTC。"""
    return f"(CASE WHEN length({column}) > 10 AND substr({column}, -3, 1) IN ('+', '-') THEN {column} || ':00' ELSE {column} END)"


def created_within_hours(column: str, hours: int) -> str:
    """created_at 的真实时刻落在最近 ``hours`` 小时内。"""
    hours = int(hours)
    prefilter = f"{column} >= datetime('now', '-{hours + _PREFILTER_SLACK_HOURS} hours')"
    exact = f"julianday({created_at_utc(column)}) >= julianday('now', '-{hours} hours')"
    return f"({prefilter} AND {exact})"
