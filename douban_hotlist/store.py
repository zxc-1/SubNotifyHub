from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Set

from . import store_ignore_ops, store_seen_auto_ops, store_snapshot_ops, store_subscription_ops
from .config_state import SubscriptionConflictError as SubscriptionConflictError
from .config_state import SubscriptionNotFoundError as SubscriptionNotFoundError
from .models import HotlistItem
from .store_shared import _now


def upsert_subscription(
    *,
    chat_id: int,
    list_key: str,
    list_url: Optional[str] = None,
    mode: str = "incremental",
    filters: Optional[Dict[str, Any]] = None,
) -> None:
    store_subscription_ops.upsert_subscription(
        chat_id=chat_id,
        list_key=list_key,
        list_url=list_url,
        mode=mode,
        filters=filters,
    )


def patch_subscription_filters(
    *, chat_id: int, list_key: str, patch: Dict[str, Any], expected_version: int | None = None, expected_generation: str | None = None
) -> int:
    return store_subscription_ops.patch_subscription_filters(
        chat_id=chat_id, list_key=list_key, patch=patch, expected_version=expected_version, expected_generation=expected_generation
    )


mutate_subscription_filters = store_subscription_ops.mutate_subscription_filters
patch_subscription_system_filters = store_subscription_ops.patch_subscription_system_filters
create_subscription = store_subscription_ops.create_subscription


def add_ignore(*, chat_id: int, list_key: str, subject_id: str) -> None:
    store_ignore_ops.add_ignore(chat_id=chat_id, list_key=list_key, subject_id=subject_id)


def remove_ignore(*, chat_id: int, list_key: str, subject_id: str) -> None:
    store_ignore_ops.remove_ignore(chat_id=chat_id, list_key=list_key, subject_id=subject_id)


def clear_ignores(*, chat_id: int, list_key: str) -> None:
    store_ignore_ops.clear_ignores(chat_id=chat_id, list_key=list_key)


def list_ignores(*, chat_id: int, list_key: str, limit: int = 200) -> list[str]:
    return store_ignore_ops.list_ignores(chat_id=chat_id, list_key=list_key, limit=limit)


def get_ignore_set(*, chat_id: int, list_key: str) -> Set[str]:
    return store_ignore_ops.get_ignore_set(chat_id=chat_id, list_key=list_key)


def count_ignores(*, chat_id: int, list_key: str) -> int:
    return store_ignore_ops.count_ignores(chat_id=chat_id, list_key=list_key)


def count_ignores_bulk(*, pairs: list[tuple[int, str]]) -> Dict[str, int]:
    return store_ignore_ops.count_ignores_bulk(pairs=pairs)


def get_ignore_sets_bulk(*, list_key: str, chat_ids: Iterable[int]) -> Dict[int, Set[str]]:
    return store_ignore_ops.get_ignore_sets_bulk(list_key=list_key, chat_ids=chat_ids)


def get_seen_in_bulk(*, list_key: str, chat_ids: Iterable[int], subject_ids: Iterable[str]) -> Dict[int, Set[str]]:
    return store_seen_auto_ops.get_seen_in_bulk(list_key=list_key, chat_ids=chat_ids, subject_ids=subject_ids)


def get_seen_without_catch_up_bulk(*, list_key: str, chat_ids: Iterable[int], subject_ids: Iterable[str]) -> Dict[int, Set[str]]:
    return store_seen_auto_ops.get_seen_without_catch_up_bulk(list_key=list_key, chat_ids=chat_ids, subject_ids=subject_ids)


def get_seen_in(*, chat_id: int, list_key: str, subject_ids: Iterable[str]) -> Set[str]:
    return store_seen_auto_ops.get_seen_in(chat_id=chat_id, list_key=list_key, subject_ids=subject_ids)


def list_seen_by_source(*, chat_id: int, list_key: str, source: str) -> list[str]:
    return store_seen_auto_ops.list_seen_by_source(chat_id=chat_id, list_key=list_key, source=source)


def add_seen_many(*, chat_id: int, list_key: str, subject_ids: Iterable[str], source: str = "") -> int:
    return store_seen_auto_ops.add_seen_many(chat_id=chat_id, list_key=list_key, subject_ids=subject_ids, source=source)


def get_auto_state_bulk(*, list_key: str, subject_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    return store_seen_auto_ops.get_auto_state_bulk(list_key=list_key, subject_ids=subject_ids)


def upsert_auto_state(
    *,
    list_key: str,
    subject_id: str,
    prefer_media_type: str = "",
    ok: bool,
    reason: str = "",
) -> None:
    store_seen_auto_ops.upsert_auto_state(
        list_key=list_key,
        subject_id=subject_id,
        prefer_media_type=prefer_media_type,
        ok=ok,
        reason=reason,
    )


def seen_any(*, chat_id: int, list_key: str) -> bool:
    return store_seen_auto_ops.seen_any(chat_id=chat_id, list_key=list_key)


def delete_subscription(*, chat_id: int, list_key: str, cleanup: bool = True) -> None:
    store_subscription_ops.delete_subscription(chat_id=chat_id, list_key=list_key, cleanup=cleanup)


def get_subscription(*, chat_id: int, list_key: str) -> Optional[Dict[str, Any]]:
    return store_subscription_ops.get_subscription(chat_id=chat_id, list_key=list_key)


def list_subscriptions(*, chat_id: Optional[int] = None) -> list[Dict[str, Any]]:
    return store_subscription_ops.list_subscriptions(chat_id=chat_id)


def list_distinct_list_keys() -> list[str]:
    return store_subscription_ops.list_distinct_list_keys()


def list_subscribers(list_key: str) -> list[Dict[str, Any]]:
    return store_subscription_ops.list_subscribers(list_key)


def get_snapshot(list_key: str) -> Optional[Dict[str, object]]:
    return store_snapshot_ops.get_snapshot(list_key)


def update_snapshot_success(*, list_key: str, list_title: str, items: Iterable[HotlistItem], items_hash: str) -> None:
    store_snapshot_ops.update_snapshot_success(list_key=list_key, list_title=list_title, items=items, items_hash=items_hash)


def update_snapshot_error(*, list_key: str, reason: str, detail: str = "") -> None:
    store_snapshot_ops.update_snapshot_error(list_key=list_key, reason=reason, detail=detail)


__all__ = [
    "_now",
    "add_ignore",
    "add_seen_many",
    "clear_ignores",
    "count_ignores",
    "count_ignores_bulk",
    "delete_subscription",
    "get_auto_state_bulk",
    "get_ignore_set",
    "get_ignore_sets_bulk",
    "get_seen_in",
    "get_seen_in_bulk",
    "get_seen_without_catch_up_bulk",
    "get_snapshot",
    "get_subscription",
    "list_distinct_list_keys",
    "list_ignores",
    "list_seen_by_source",
    "list_subscribers",
    "list_subscriptions",
    "patch_subscription_filters",
    "remove_ignore",
    "seen_any",
    "update_snapshot_error",
    "update_snapshot_success",
    "upsert_auto_state",
    "upsert_subscription",
]
