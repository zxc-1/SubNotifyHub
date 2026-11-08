from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger_adapter

from .flow_types import HotlistPollContext, HotlistSubscriberConfig
from .rules_eval import read_auto_rules, read_flags, read_page_size, read_paused, read_top_n
from .store import get_snapshot, list_subscribers, patch_subscription_filters, seen_any
from .utils import canonical_list_url, normalize_mode

logger = get_biz_logger_adapter(__name__)


def _as_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y", "on"):
        return True
    if text in ("0", "false", "no", "n", "off"):
        return False
    return default


def _load_prev_hash(list_key: str) -> str:
    try:
        prev_snap = get_snapshot(list_key)
    except Exception:
        return ""
    return str((prev_snap or {}).get("last_hash") or "")


def build_subscriber_config(list_key: str, sub: Dict[str, Any]) -> Optional[HotlistSubscriberConfig]:
    chat_id = int(sub.get("chat_id") or 0)
    if chat_id == 0:
        return None
    filters = sub.get("filters") if isinstance(sub, dict) else None
    if not isinstance(filters, dict):
        filters = {}
    notify_new, notify_auto, auto_on = read_flags(filters)
    top_n = read_top_n(filters)
    page_size = read_page_size(filters)
    auto_rules = read_auto_rules(filters)
    baseline_ready = _as_bool(filters.get("baseline_ready", True), True)
    if (not baseline_ready) and seen_any(chat_id=chat_id, list_key=list_key):
        baseline_ready = True
        try:
            patch_subscription_filters(chat_id=chat_id, list_key=list_key, patch={"baseline_ready": True})
        except Exception as exc:
            logger.warn_once(
                "hotlist baseline_ready 自愈写回失败：已忽略并继续使用运行时状态。",
                exc=exc,
            )
    return HotlistSubscriberConfig(
        chat_id=chat_id,
        mode=normalize_mode(str(sub.get("mode") or "incremental")),
        notify_new=bool(notify_new),
        notify_auto=bool(notify_auto),
        auto_on=bool(auto_on),
        top_n=top_n,
        page_size=page_size,
        auto_rules=auto_rules,
        filters=filters,
        baseline_ready=baseline_ready,
        paused=read_paused(filters),
    )


def build_poll_context(*, list_key: str, list_url: str, task_registry: Any = None) -> Optional[HotlistPollContext]:
    raw_subscribers = list_subscribers(list_key)
    if not raw_subscribers:
        return None
    resolved_url = str(list_url or "").strip()
    if not resolved_url:
        resolved_url = next((str(sub.get("list_url") or "").strip() for sub in raw_subscribers if str(sub.get("list_url") or "").strip()), "")
    if not resolved_url:
        resolved_url = canonical_list_url(list_key)
    if not resolved_url:
        return None
    subscribers: List[HotlistSubscriberConfig] = []
    wanted_count = 0
    for sub in raw_subscribers:
        cfg = build_subscriber_config(list_key, sub)
        if not cfg:
            continue
        wanted_count = max(wanted_count, max(cfg.page_size, int(cfg.top_n or 0)))
        subscribers.append(cfg)
    if not subscribers:
        return None
    return HotlistPollContext(
        list_key=str(list_key or "").strip(),
        list_url=resolved_url,
        task_registry=task_registry,
        prev_hash=_load_prev_hash(list_key),
        subscribers=subscribers,
        wanted_count=max(1, min(100, int(wanted_count or 20))),
    )


__all__ = ["build_poll_context", "build_subscriber_config"]
