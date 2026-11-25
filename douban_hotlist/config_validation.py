"""Validate user configuration before tolerant legacy readers normalize it."""

from __future__ import annotations

import math
from typing import Any

RULE_ALIASES = {
    "rating": "min_rating",
    "autotop": "auto_top_n",
    "auto_top": "auto_top_n",
    "type": "media",
    "media_type": "media",
    "ymin": "year_min",
    "ymax": "year_max",
    "black": "kw_black",
    "block": "kw_black",
    "white": "kw_white",
    "allow": "kw_white",
    "genre_black": "tag_black",
    "tags_black": "tag_black",
    "type_black": "tag_black",
    "genre_white": "tag_white",
    "tags_white": "tag_white",
    "type_white": "tag_white",
}
KEYWORD_FIELDS = {"kw_white", "kw_black", "tag_white", "tag_black"}
RULE_FIELDS = KEYWORD_FIELDS | {"min_rating", "auto_top_n", "media", "year_min", "year_max", "strict_meta", "block_unrated"}
SYSTEM_FIELDS = {"_hotlist_state", "baseline_ready", "baseline_attempts", "baseline_sync_ts", "baseline_coverage", "backfill_cursor"}
USER_FIELDS = {
    "auto_rules",
    "top_n",
    "page_size",
    "baseline_pages",
    "sub_policy",
    "notify",
    "notify_new",
    "notify_result",
    "notify_new_items",
    "notify_auto_result",
}


def number(value: Any, field: str, *, integer: bool = False, minimum: float = 0, maximum: float = 100) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{field}: 必须是数字")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field}: 必须是数字") from exc
    if not math.isfinite(parsed) or not minimum <= parsed <= maximum or (integer and not parsed.is_integer()):
        raise ValueError(f"{field}: 必须在 {minimum:g}..{maximum:g} 之间{'且为整数' if integer else ''}")
    return int(parsed) if integer else parsed


def boolean(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (str, int)) and str(value).lower() in {"true", "1", "yes", "on", "false", "0", "no", "off"}:
        return str(value).lower() in {"true", "1", "yes", "on"}
    raise ValueError(f"{field}: 必须是布尔值")


def _keywords(value: Any, field: str) -> list[str]:
    if not isinstance(value, (str, list, tuple)) or (not isinstance(value, str) and any(not isinstance(item, str) for item in value)):
        raise ValueError(f"{field}: 必须是关键词列表")
    parts = value.replace("，", ",").replace("；", ",").replace(";", ",").split(",") if isinstance(value, str) else value
    return list(dict.fromkeys(part.strip() for part in parts if part.strip()))


def _rule_value(key: str, value: Any) -> Any:
    if key in KEYWORD_FIELDS:
        return _keywords(value, key)
    if key in {"strict_meta", "block_unrated"}:
        return boolean(value, key)
    if key == "media":
        aliases = {"m": "movie", "film": "movie", "电影": "movie", "series": "tv", "show": "tv", "剧": "tv", "剧集": "tv", "电视剧": "tv"}
        normalized = str(value).strip().lower()
        normalized = aliases.get(normalized, normalized)
        if normalized not in {"movie", "tv"}:
            raise ValueError("media: 仅支持 movie 或 tv")
        return normalized
    if key == "min_rating":
        return number(value, key, maximum=10)
    return number(value, key, integer=True, minimum=1, maximum=100 if key == "auto_top_n" else 9999)


def validate_auto_rules(payload: Any, *, allow_legacy: bool = False) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("auto_rules: 必须是对象")
    out = {}
    for raw_key, value in payload.items():
        key = RULE_ALIASES.get(raw_key, raw_key)
        if key not in RULE_FIELDS:
            if allow_legacy and key == "region":
                out[key] = value  # 兼容展示字段，不参与规则匹配。
                continue
            raise ValueError(f"auto_rules: 未知字段 {raw_key}")
        if value is not None:
            out[key] = _rule_value(key, value)
        elif key == "auto_top_n":
            out[key] = None  # 显式 unlimited 必须压过旧 top_n。
    if out.get("year_min", 0) > out.get("year_max", 9999):
        raise ValueError("year_min 不能晚于 year_max")
    for prefix in ("kw", "tag"):
        overlap = {v.casefold() for v in out.get(f"{prefix}_white", [])} & {v.casefold() for v in out.get(f"{prefix}_black", [])}
        if overlap:
            raise ValueError(f"{prefix}: 黑白名单包含相同词 {', '.join(sorted(overlap))}")
    return out


def validate_user_filters(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("filters: 必须是对象")
    out = {}
    for key, value in payload.items():
        if key not in USER_FIELDS:
            raise ValueError(f"filters: 不允许修改字段 {key}")
        if value is None:
            out[key] = None
        elif key == "auto_rules":
            out[key] = validate_auto_rules(value, allow_legacy=True)
        elif key in {"top_n", "page_size", "baseline_pages"}:
            out[key] = number(value, key, integer=True, minimum=1, maximum=10 if key == "baseline_pages" else 100)
        elif key == "sub_policy":
            if value not in {"new_only", "all"}:
                raise ValueError("sub_policy: 仅支持 new_only 或 all")
            out[key] = value
        else:
            out[key] = boolean(value, key)
    return out
