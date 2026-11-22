"""Hotlist 纯规则判定入口。"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from . import rules as _rules
from .evaluation import RuleDecision, evaluate_item, evaluate_rules
from .models import HotlistItem


def read_flags(filters: Dict[str, Any]) -> Tuple[bool, bool, bool]:
    return _rules.read_flags(filters)


def read_paused(filters: Dict[str, Any]) -> bool:
    return _rules.read_paused(filters)


def read_top_n(filters: Dict[str, Any]) -> Optional[int]:
    return _rules.read_top_n(filters)


def read_auto_rules(filters: Dict[str, Any]) -> Dict[str, Any]:
    return _rules.read_auto_rules(filters)


def read_page_size(filters: Dict[str, Any], *, default: int = 20) -> int:
    return _rules.read_page_size(filters, default=default)


def read_baseline_pages(filters: Dict[str, Any], *, default: int = 1) -> int:
    return _rules.read_baseline_pages(filters, default=default)


def read_backfill_cursor(filters: Dict[str, Any], *, default: int = 0) -> int:
    return _rules.read_backfill_cursor(filters, default=default)


def read_sub_policy(filters: Dict[str, Any], *, default: str = "new_only") -> str:
    return _rules.read_sub_policy(filters, default=default)


def needs_subject_meta(rules: Dict[str, Any]) -> bool:
    return _rules.needs_subject_meta(rules)


def should_auto_create_meta(meta: Dict[str, Any], rules: Dict[str, Any]) -> bool:
    return _rules.should_auto_create_meta(meta, rules=rules)


def should_auto_create_item(item: HotlistItem, rules: Dict[str, Any], fallback_top_n: Optional[int] = None) -> bool:
    return _rules.should_auto_create_item(item, rules=rules, fallback_top_n=fallback_top_n)


__all__ = [
    "RuleDecision",
    "evaluate_item",
    "evaluate_rules",
    "needs_subject_meta",
    "read_auto_rules",
    "read_backfill_cursor",
    "read_baseline_pages",
    "read_flags",
    "read_page_size",
    "read_paused",
    "read_sub_policy",
    "read_top_n",
    "should_auto_create_item",
    "should_auto_create_meta",
]
