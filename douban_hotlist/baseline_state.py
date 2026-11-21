"""基线覆盖与页游标的条件提交，复用订阅事务边界。"""

from __future__ import annotations

from . import store
from .config_state import effective_scan_count
from .pending_store import _now
from .rules import read_backfill_cursor, read_baseline_pages, read_page_size, read_sub_policy


class SeenWriteError(RuntimeError):
    pass


def persist_seen(*, chat_id, list_key, subject_ids, source, generation, patch=None, expected_cursor=None):
    ids = {str(value) for value in subject_ids if str(value)}

    def mutate(conn, filters):
        if expected_cursor is not None and read_backfill_cursor(filters) != expected_cursor:
            raise store.SubscriptionConflictError("cursor_changed")
        conn.executemany(
            "INSERT OR IGNORE INTO douban_hotlist_seen(chat_id,list_key,subject_id,first_seen_ts,source) VALUES(?,?,?,?,?)",
            [(chat_id, list_key, sid, _now(), source) for sid in ids],
        )
        for sid in ids:
            if not conn.execute("SELECT 1 FROM douban_hotlist_seen WHERE chat_id=? AND list_key=? AND subject_id=?", (chat_id, list_key, sid)).fetchone():
                raise SeenWriteError("seen_write_failed")
        if patch:
            filters.update(patch)

    store.mutate_subscription_filters(chat_id=chat_id, list_key=list_key, mutator=mutate, expected_generation=generation)


def advance_poll_baseline(*, sub, items):
    filters = sub["filters"]
    count = effective_scan_count(filters)
    old_coverage = int(filters.get("baseline_coverage") or read_page_size(filters))
    initial = not filters.get("baseline_ready", True)
    expanding = read_sub_policy(filters) == "new_only" and count > old_coverage
    if not initial and not expanding:
        return set()
    selected = items[:count] if initial else items[old_coverage:count]
    ids = {item.subject_id for item in selected}
    persist_seen(
        chat_id=sub["chat_id"],
        list_key=sub["list_key"],
        subject_ids=ids,
        source="baseline_poll",
        generation=sub["generation"],
        patch={"baseline_ready": True, "baseline_coverage": count, "baseline_sync_ts": _now()},
    )
    return ids


async def initialize_baseline(*, sub, fetch_page, first_items=None, first_count=None, source="baseline"):
    """Reuse a validated first page, then witness every configured baseline page."""
    filters = sub["filters"]
    page_size = read_page_size(filters)
    target = max(effective_scan_count(filters), page_size * read_baseline_pages(filters))
    collected = list(first_items or [])[:target]
    initial_items = list(first_items or [])
    title = ""
    start = int(first_count or 0) if first_items is not None else 0
    complete = first_items is not None and (len(first_items) < start or start >= target)
    while not complete and start < target:
        count = min(page_size, target - start)
        try:
            page_title, _url, items = await fetch_page(list_key=sub["list_key"], list_url=sub["list_url"], start=start, count=count)
        except Exception:
            break
        if start == 0:
            initial_items = list(items)
        title = title or page_title
        collected.extend(items)
        start += count
        complete = len(items) < count or start >= target
    ids = {item.subject_id for item in collected}
    persist_seen(
        chat_id=sub["chat_id"],
        list_key=sub["list_key"],
        subject_ids=ids,
        source=source,
        generation=sub["generation"],
        patch={
            "baseline_ready": complete,
            "baseline_coverage": target if complete else int(filters.get("baseline_coverage") or 0),
            "baseline_sync_ts": _now(),
            "baseline_attempts": int(filters.get("baseline_attempts") or 0) + 1,
        },
    )
    return {"ids": ids, "first_items": initial_items, "title": title, "fetched": len(collected), "complete": complete}
