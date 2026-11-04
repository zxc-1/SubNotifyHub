"""Hotlist rule helpers.

Rules are stored under subscription.filters_json.

We intentionally keep schema flexible (JSON) to avoid SQLite migrations.

Key conventions (filters_json):
  - notify_new_items: bool  (False = paused: polling won't auto-create for this subscription; see read_paused)
  - notify_auto_result: bool (whether to notify auto-create result summary)
  - top_n: int (filter for notifications, optional)
  - auto_rules: dict
      - min_rating: float
      - block_unrated: bool (when min_rating is set, whether to block items without rating)
      - auto_top_n: int
      - kw_black: list[str]
      - kw_white: list[str]
      - media: 'movie'|'tv'  (optional)
      - year_min: int
      - year_max: int
      - tag_black: list[str]
      - tag_white: list[str]
      - strict_meta: bool (default True; if False, missing meta (year/tags/media) will be allowed)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger_adapter
from settings.runtime import get_settings

from .models import HotlistItem

logger = get_biz_logger_adapter(__name__)


def _bool(v: Any, default: bool) -> bool:
    if v is None:
        return bool(default)
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off"):
        return False
    return bool(default)


def _int(v: Any) -> Optional[int]:
    try:
        if v is None:
            return None
        i = int(v)
        return i
    except (ValueError, TypeError) as e:
        logger.detail(f"整数转换失败（返回 None） - value={v}, 原因={type(e).__name__}")
        return None


def _float(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except (ValueError, TypeError) as e:
        logger.detail(f"浮点数转换失败（返回 None） - value={v}, 原因={type(e).__name__}")
        return None


def normalize_keywords(v: Any) -> List[str]:
    if v is None:
        return []
    if isinstance(v, (list, tuple, set)):
        out: List[str] = []
        for x in v:
            s = str(x or "").strip()
            if s:
                out.append(s)
        return out
    s = str(v or "").strip()
    if not s:
        return []
    # allow comma / chinese comma / semicolon
    parts = [p.strip() for p in s.replace("；", ",").replace(";", ",").replace("，", ",").split(",")]
    return [p for p in parts if p]


def read_flags(filters: Dict[str, Any]) -> Tuple[bool, bool, bool]:
    """Return (notify_new_items, notify_auto_result, auto_create_on).

    v1.6.4+ 语义调整：
    - 不再支持 per-subscription 的“自动建任务”开关（避免误操作/漏建）。
    - “订阅/追新”都是默认会创建任务；是否允许创建任务仅受全局配置 HOTLIST_AUTO_CREATE_SUBS 控制。

    为了兼容旧数据，这里仍返回第三个 bool，但它等价于全局开关。
    """
    s = get_settings()
    default_auto = bool(getattr(s, "HOTLIST_AUTO_CREATE_SUBS", True))

    old_notify_new = _read_old_notify_new(filters)
    old_notify_result = _bool(filters.get("notify_result"), old_notify_new)

    notify_new = _bool(filters.get("notify_new_items"), old_notify_new)
    notify_auto = _bool(filters.get("notify_auto_result"), old_notify_result)

    # Per-sub switch removed: always follow global setting.
    auto_on = default_auto
    return notify_new, notify_auto, auto_on


def _read_old_notify_new(filters: Dict[str, Any]) -> bool:
    # Backward compatibility:
    # - step3 used 'notify' for all notifications.
    # - early Web Admin used 'notify_new' / 'notify_result'.
    return _bool(filters.get("notify_new"), _bool(filters.get("notify"), True))


def read_paused(filters: Dict[str, Any]) -> bool:
    """订阅是否暂停：notify_new_items → notify_new → notify 依次回退，值为 False 即暂停。

    暂停时轮询不为这个订阅自动建订阅（seen 照常推进，恢复后从当时的榜单继续跟）；手动补抓不受影响。
    """
    if not isinstance(filters, dict):
        return False
    return not _bool(filters.get("notify_new_items"), _read_old_notify_new(filters))


def auto_state_pref_from_list_key(list_key: str) -> str:
    """按榜单前缀推断自动订阅的媒体类型：movie_ → movie，tv_ / show_ → tv，其余为空。"""
    normalized = str(list_key or "").strip().lower()
    if normalized.startswith("movie_"):
        return "movie"
    if normalized.startswith("tv_") or normalized.startswith("show_"):
        return "tv"
    return ""


def auto_state_pref(list_key: str, rules: Dict[str, Any]) -> str:
    """自动订阅尝试记录（douban_hotlist_auto_state_v2）的 prefer_media_type：规则里的 media 优先，否则按榜单前缀。

    轮询、手动补抓、TG「包含当前」写尝试记录时都用它，轮询查记录才对得上同一个键。
    """
    pref = str((rules or {}).get("media") or "").strip().lower()
    if pref not in ("movie", "tv"):
        pref = auto_state_pref_from_list_key(list_key)
    return pref if pref in ("movie", "tv") else ""


def auto_state_key(subject_id: str, prefer_media_type: str) -> str:
    return f"{str(subject_id or '').strip()}::{str(prefer_media_type or '').strip().lower()}"


def read_top_n(filters: Dict[str, Any]) -> Optional[int]:
    tn = _int(filters.get("top_n"))
    if tn and tn > 0:
        return tn
    return None


def read_auto_rules(filters: Dict[str, Any]) -> Dict[str, Any]:
    r = filters.get("auto_rules")
    if not isinstance(r, dict):
        r = {}

    out: Dict[str, Any] = {}
    mr = _float(r.get("min_rating"))
    if mr is not None:
        out["min_rating"] = float(mr)

    # When min_rating is set, default is lenient: allow unrated.
    # If user explicitly enables block_unrated, unrated items will be blocked.
    bu = r.get("block_unrated")
    if bu is not None:
        out["block_unrated"] = _bool(bu, False)

    atn = _int(r.get("auto_top_n"))
    if atn is not None and int(atn) > 0:
        out["auto_top_n"] = int(atn)

    out["kw_black"] = normalize_keywords(r.get("kw_black"))
    out["kw_white"] = normalize_keywords(r.get("kw_white"))

    media = str(r.get("media") or r.get("media_type") or r.get("type") or "").strip().lower()
    if media in ("movie", "tv"):
        out["media"] = media

    ym = _int(r.get("year_min") or r.get("ymin"))
    yM = _int(r.get("year_max") or r.get("ymax"))
    if ym is not None:
        out["year_min"] = int(ym)
    if yM is not None:
        out["year_max"] = int(yM)

    out["tag_black"] = normalize_keywords(r.get("tag_black"))
    out["tag_white"] = normalize_keywords(r.get("tag_white"))

    # strict_meta: default True for backward compatibility (previous behavior was conservative).
    sm = r.get("strict_meta")
    if sm is not None:
        out["strict_meta"] = _bool(sm, True)
    return out


def read_page_size(filters: Dict[str, Any], *, default: int = 20) -> int:
    """Page size for backfill / "new-only" window.

    Stored in filters_json as page_size.
    """
    try:
        v = filters.get("page_size")
        i = int(v) if v is not None else int(default)
        if i <= 0:
            return int(default)
        # Keep it sane
        return max(1, min(100, i))
    except (ValueError, TypeError, AttributeError) as e:
        msg = (
            "页面大小读取失败（使用默认值） - "
            f"value={filters.get('page_size') if isinstance(filters, dict) else None}, "
            f"default={default}, 原因={type(e).__name__}"
        )
        logger.detail(msg)
        return int(default)


def read_baseline_pages(filters: Dict[str, Any], *, default: int = 1) -> int:
    try:
        v = filters.get("baseline_pages")
        i = int(v) if v is not None else int(default)
        if i <= 0:
            return int(default)
        return max(1, min(10, i))
    except (ValueError, TypeError, AttributeError) as e:
        msg = (
            "基线页数读取失败（使用默认值） - "
            f"value={filters.get('baseline_pages') if isinstance(filters, dict) else None}, "
            f"default={default}, 原因={type(e).__name__}"
        )
        logger.detail(msg)
        return int(default)


def read_backfill_cursor(filters: Dict[str, Any], *, default: int = 0) -> int:
    try:
        v = filters.get("backfill_cursor")
        i = int(v) if v is not None else int(default)
        if i < 0:
            return 0
        return i
    except (ValueError, TypeError, AttributeError) as e:
        msg = (
            "回填游标读取失败（使用默认值） - "
            f"value={filters.get('backfill_cursor') if isinstance(filters, dict) else None}, "
            f"default={default}, 原因={type(e).__name__}"
        )
        logger.detail(msg)
        return int(default)


def read_sub_policy(filters: Dict[str, Any], *, default: str = "new_only") -> str:
    """Subscription policy.

    - new_only: subscribe and only act on items that appear after baseline init
    - paged: subscribe and encourage page-by-page backfill (manual)

    Compatibility: if older records have backfill_cursor > 0 but no sub_policy, treat as paged.
    """
    if not isinstance(filters, dict):
        return str(default or "new_only")
    p = str(filters.get("sub_policy") or "").strip().lower()
    if p in ("new", "new_only", "incremental_new"):
        return "new_only"
    if p in ("paged", "page", "pagination"):
        return "paged"
    try:
        if int(filters.get("backfill_cursor") or 0) > 0:
            return "paged"
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：回填游标检查失败（已忽略） - "
            f"value={filters.get('backfill_cursor') if isinstance(filters, dict) else None}, "
            f"原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    return str(default or "new_only")


def needs_subject_meta(rules: Dict[str, Any]) -> bool:
    """Whether auto-rules require Douban subject metadata."""
    if not rules:
        return False
    if rules.get("media"):
        return True
    if rules.get("year_min") is not None or rules.get("year_max") is not None:
        return True
    if rules.get("tag_black") or rules.get("tag_white"):
        return True
    return False


def _meta_rule_is_strict(rules: Dict[str, Any]) -> bool:
    strict_meta = rules.get("strict_meta")
    return True if strict_meta is None else _bool(strict_meta, True)


def _match_media_rule(meta: Dict[str, Any], *, rules: Dict[str, Any], strict: bool) -> bool:
    want_media = str(rules.get("media") or "").strip().lower()
    if want_media not in ("movie", "tv"):
        return True
    got = str((meta or {}).get("media_type_hint") or "").strip().lower()
    if got not in ("movie", "tv"):
        return not strict
    return got == want_media


def _parse_year_value(value: Any, *, label: str) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (ValueError, TypeError) as e:
        logger.detail(f"{label}解析失败（视为无限制） - value={value}, 原因={type(e).__name__}")
        return None


def _match_year_rule(meta: Dict[str, Any], *, rules: Dict[str, Any], strict: bool) -> bool:
    year = _parse_year_value((meta or {}).get("year"), label="年份")
    year_min = _parse_year_value(rules.get("year_min"), label="最小年份")
    year_max = _parse_year_value(rules.get("year_max"), label="最大年份")
    if (year_min is not None or year_max is not None) and year is None:
        return not strict
    if year is None:
        return True
    if year_min is not None and year < year_min:
        return False
    if year_max is not None and year > year_max:
        return False
    return True


def _normalize_meta_tags(meta: Dict[str, Any]) -> List[str]:
    return [str(x or "").strip().lower() for x in ((meta or {}).get("tags") or []) if str(x or "").strip()]


def _matches_any_keyword(keywords: List[str], values: List[str]) -> bool:
    for kw in keywords:
        if not kw:
            continue
        kw0 = str(kw).strip().lower()
        if any(kw0 in value for value in values):
            return True
    return False


def _match_tag_rule(meta: Dict[str, Any], *, rules: Dict[str, Any], strict: bool) -> bool:
    tags = _normalize_meta_tags(meta)
    has_tag_rule = bool(rules.get("tag_black") or rules.get("tag_white"))
    if has_tag_rule and not tags:
        return not strict
    tag_white = [str(x).strip().lower() for x in (rules.get("tag_white") or []) if str(x).strip()]
    if tag_white and not _matches_any_keyword(tag_white, tags):
        return False
    tag_black = [str(x).strip().lower() for x in (rules.get("tag_black") or []) if str(x).strip()]
    if tag_black and _matches_any_keyword(tag_black, tags):
        return False
    return True


def should_auto_create_meta(meta: Dict[str, Any], *, rules: Dict[str, Any]) -> bool:
    """Apply metadata-based gates for auto-create.

    meta keys expected:
      - year: int|None
      - media_type_hint: str
      - tags: list[str]
    """
    if not rules:
        return True
    strict = _meta_rule_is_strict(rules)
    return (
        _match_media_rule(meta, rules=rules, strict=strict)
        and _match_year_rule(meta, rules=rules, strict=strict)
        and _match_tag_rule(meta, rules=rules, strict=strict)
    )


def _parse_auto_top_n(rules: Dict[str, Any], *, fallback_top_n: Optional[int]) -> Optional[int]:
    auto_top_n = rules.get("auto_top_n")
    try:
        auto_top_n_i = int(auto_top_n) if auto_top_n is not None else None
    except (ValueError, TypeError) as e:
        logger.detail(f"自动 TopN 解析失败（视为无限制） - value={auto_top_n}, 原因={type(e).__name__}")
        auto_top_n_i = None
    if auto_top_n_i:
        return auto_top_n_i
    return int(fallback_top_n) if fallback_top_n else None


def _match_item_rank(it: HotlistItem, *, rules: Dict[str, Any], fallback_top_n: Optional[int]) -> bool:
    auto_top_n = _parse_auto_top_n(rules, fallback_top_n=fallback_top_n)
    if not auto_top_n:
        return True
    try:
        rank = int(it.rank or 0)
    except (ValueError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：排名检查失败（已忽略） - rank={it.rank}, auto_top_n={auto_top_n}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return True
    return rank > 0 and rank <= int(auto_top_n)


def _match_keyword_whitelist(title_lower: str, *, rules: Dict[str, Any]) -> bool:
    kw_white = [str(x).strip().lower() for x in (rules.get("kw_white") or []) if str(x).strip()]
    if not kw_white:
        return True
    return any(kw in title_lower for kw in kw_white)


def _match_keyword_blacklist(title_lower: str, *, rules: Dict[str, Any]) -> bool:
    kw_black = [str(x).strip().lower() for x in (rules.get("kw_black") or []) if str(x).strip()]
    return not any(kw in title_lower for kw in kw_black if kw)


def _match_min_rating(it: HotlistItem, *, rules: Dict[str, Any]) -> bool:
    min_rating = rules.get("min_rating")
    try:
        mr = float(min_rating) if min_rating is not None else None
    except (ValueError, TypeError) as e:
        logger.detail(f"最低评分解析失败（视为无限制） - value={min_rating}, 原因={type(e).__name__}")
        return True
    if mr is None:
        return True
    if it.rating is None:
        return not _bool(rules.get("block_unrated"), False)
    try:
        return float(it.rating) >= float(mr)
    except (ValueError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：评分比较失败（已忽略） - rating={it.rating}, min_rating={mr}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return True


def should_auto_create_item(it: HotlistItem, *, rules: Dict[str, Any], fallback_top_n: Optional[int] = None) -> bool:
    """Decide whether an item should trigger auto-create.

    Rules are deliberately conservative:
      - kw_white (if provided) is a hard gate
      - kw_black blocks
      - min_rating blocks only when rating is present
      - auto_top_n gates by rank
    """
    if not it or not it.subject_id:
        return False

    title_lower = str(it.title or "").strip().lower()
    return (
        _match_item_rank(it, rules=rules, fallback_top_n=fallback_top_n)
        and _match_keyword_whitelist(title_lower, rules=rules)
        and _match_keyword_blacklist(title_lower, rules=rules)
        and _match_min_rating(it, rules=rules)
    )


def _format_rating_rule(rules: Dict[str, Any]) -> List[str]:
    if rules.get("min_rating") is None:
        return []
    try:
        label = f"评分≥{float(rules.get('min_rating')):.1f}"
    except (ValueError, TypeError) as e:
        logger.detail(f"评分格式化失败（使用原始值） - value={rules.get('min_rating')}, 原因={type(e).__name__}")
        label = f"评分≥{rules.get('min_rating')}"
    if _bool(rules.get("block_unrated"), False):
        label += "(无分拦截)"
    return [label]


def _format_rank_and_media_rules(rules: Dict[str, Any]) -> List[str]:
    parts: List[str] = []
    if rules.get("auto_top_n"):
        parts.append(f"AutoTop {int(rules.get('auto_top_n'))}")
    if rules.get("media") in ("movie", "tv"):
        parts.append("仅" + ("电影" if rules.get("media") == "movie" else "剧集"))
    return parts


def _format_year_rule(rules: Dict[str, Any]) -> List[str]:
    y1 = rules.get("year_min")
    y2 = rules.get("year_max")
    if y1 is not None and y2 is not None:
        return [f"年份{int(y1)}-{int(y2)}"]
    if y1 is not None:
        return [f"年份≥{int(y1)}"]
    if y2 is not None:
        return [f"年份≤{int(y2)}"]
    return []


def _format_keyword_rules(rules: Dict[str, Any]) -> List[str]:
    parts: List[str] = []
    kw_w = list(rules.get("kw_white") or [])
    kw_b = list(rules.get("kw_black") or [])
    if kw_w:
        parts.append("白:" + ",".join(kw_w[:5]) + ("…" if len(kw_w) > 5 else ""))
    if kw_b:
        parts.append("黑:" + ",".join(kw_b[:5]) + ("…" if len(kw_b) > 5 else ""))
    return parts


def _format_tag_rules(rules: Dict[str, Any]) -> List[str]:
    parts: List[str] = []
    tw = list(rules.get("tag_white") or [])
    tb = list(rules.get("tag_black") or [])
    if tw:
        parts.append("类型白:" + ",".join(tw[:5]) + ("…" if len(tw) > 5 else ""))
    if tb:
        parts.append("类型黑:" + ",".join(tb[:5]) + ("…" if len(tb) > 5 else ""))
    return parts


def format_auto_rules(rules: Dict[str, Any]) -> str:
    """Human-readable one-liner."""
    if not rules:
        return "无"
    parts = _format_rating_rule(rules)
    parts.extend(_format_rank_and_media_rules(rules))
    parts.extend(_format_year_rule(rules))
    parts.extend(_format_keyword_rules(rules))
    parts.extend(_format_tag_rules(rules))
    sm = rules.get("strict_meta")
    if sm is not None and (not _bool(sm, True)):
        parts.append("缺元数据放行")
    return " · ".join(parts) if parts else "无"
