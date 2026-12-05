"""共享的三态规则判定，以及按规则缺口补充豆瓣资料的入口。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from . import rules as _rules
from .models import HotlistItem
from .request_control import DoubanFetchError
from .tmdb_lists import parse_tmdb_subject


@dataclass(frozen=True, slots=True)
class RuleDecision:
    status: Literal["match", "reject", "defer"]
    reasons: tuple[str, ...] = ()
    missing_fields: frozenset[str] = frozenset()


def _item_failures(item: HotlistItem, rules: dict[str, Any], fallback_top_n: int | None) -> list[str]:
    if not item or not item.subject_id:
        return ["subject_id"]
    title = str(item.title or "").strip().lower()
    checks = (
        ("auto_top_n", _rules._match_item_rank(item, rules=rules, fallback_top_n=fallback_top_n)),
        ("kw_white", _rules._match_keyword_whitelist(title, rules=rules)),
        ("kw_black", _rules._match_keyword_blacklist(title, rules=rules)),
        ("min_rating", _rules._match_min_rating(item, rules=rules)),
    )
    return [reason for reason, matches in checks if not matches]


def _year_failures(year: Any, rules: dict[str, Any], missing: set[str]) -> list[str]:
    year = _rules._parse_year_value(year, label="年份")
    limits = (
        ("year_min", _rules._parse_year_value(rules.get("year_min"), label="最小年份")),
        ("year_max", _rules._parse_year_value(rules.get("year_max"), label="最大年份")),
    )
    if year is None:
        if any(limit is not None for _, limit in limits):
            missing.add("year")
        return []
    return [reason for reason, limit in limits if limit is not None and ((reason == "year_min" and year < limit) or (reason == "year_max" and year > limit))]


def _media_failures(media: Any, rules: dict[str, Any], missing: set[str]) -> list[str]:
    want = str(rules.get("media") or "").strip().lower()
    if want not in ("movie", "tv"):
        return []
    got = str(media or "").strip().lower()
    if got not in ("movie", "tv"):
        missing.add("media_type_hint")
        return []
    return ["media"] if got != want else []


def _tag_failures(meta: dict[str, Any], rules: dict[str, Any], missing: set[str]) -> list[str]:
    white = _rules.normalize_keywords(rules.get("tag_white"))
    black = _rules.normalize_keywords(rules.get("tag_black"))
    if not white and not black:
        return []
    raw_tags = meta.get("tags")
    valid = isinstance(raw_tags, (list, tuple)) and all(isinstance(tag, str) for tag in raw_tags)
    if not valid or (not raw_tags and "tags" not in (meta.get("known_fields") or ())):
        missing.add("tags")
        return []
    tags = _rules._normalize_meta_tags(meta)
    failures = []
    if white and not _rules._matches_any_keyword(white, tags):
        failures.append("tag_white")
    if black and _rules._matches_any_keyword(black, tags):
        failures.append("tag_black")
    return failures


def evaluate_rules(
    item: HotlistItem,
    *,
    rules: dict[str, Any],
    meta: dict[str, Any] | None = None,
    fallback_top_n: int | None = None,
) -> RuleDecision:
    """每项规则独立判定；已知不符优先于其他规则缺资料。"""
    metadata = meta or {}
    missing: set[str] = set()
    failures = _item_failures(item, rules, fallback_top_n)
    year = item.year if item and item.year is not None else metadata.get("year")
    media = item.media_type if item and item.media_type in ("movie", "tv") else metadata.get("media_type_hint")
    failures.extend(_year_failures(year, rules, missing))
    failures.extend(_media_failures(media, rules, missing))
    failures.extend(_tag_failures(metadata, rules, missing))
    reasons = tuple(failures) + tuple(f"missing:{field}" for field in sorted(missing))
    if failures:
        return RuleDecision("reject", reasons, frozenset(missing))
    if missing and _rules._meta_rule_is_strict(rules):
        return RuleDecision("defer", reasons, frozenset(missing))
    return RuleDecision("match", reasons, frozenset(missing))


async def evaluate_item(
    item: HotlistItem,
    *,
    rules: dict[str, Any],
    fallback_top_n: int | None = None,
) -> tuple[RuleDecision, dict[str, Any]]:
    """只补缺少的规则字段；宽松规则仍尝试获取可判定的拒绝依据。"""
    from .resolver import resolve_subject_meta

    decision = evaluate_rules(item, rules=rules, fallback_top_n=fallback_top_n)
    if decision.status == "reject" or not decision.missing_fields:
        return decision, {}
    if parse_tmdb_subject(item.subject_id):
        # TMDB charts have no Douban tags: tag rules judge a known empty set instead of waiting for Douban.
        meta = {"tags": [], "known_fields": ("tags",)}
        return evaluate_rules(item, rules=rules, meta=meta, fallback_top_n=fallback_top_n), meta
    try:
        meta = await resolve_subject_meta(item.subject_id, required_fields=set(decision.missing_fields))
    except DoubanFetchError as exc:
        return RuleDecision(decision.status, decision.reasons + (f"metadata:{exc.reason}",), decision.missing_fields), {}
    return evaluate_rules(item, rules=rules, meta=meta, fallback_top_n=fallback_top_n), meta
