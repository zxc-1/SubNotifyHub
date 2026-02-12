from __future__ import annotations

"""Douban hotlist feature: snapshot -> model conversion.

This module is intentionally pure (no I/O), and focuses on compatibility when
the stored snapshot schema evolves.
"""

from typing import Any, Dict, List

from douban_hotlist.models import HotlistItem


def items_from_snapshot(raw_items: list) -> list[HotlistItem]:
    """Convert raw snapshot items (dicts / models) into ``HotlistItem`` list.

    The store may contain older snapshots with slightly different field types.
    We try to be permissive and drop invalid entries.
    """

    items: list[HotlistItem] = []
    for it in (raw_items or []):
        if isinstance(it, HotlistItem):
            items.append(it)
            continue
        if not isinstance(it, dict):
            continue
        sid = str(it.get("subject_id") or "").strip()
        if not sid:
            continue

        rating = it.get("rating")
        rating_v = rating if isinstance(rating, (int, float)) else None

        rank = it.get("rank")
        rank_v = int(rank) if isinstance(rank, (int, float)) else None

        items.append(
            HotlistItem(
                subject_id=sid,
                title=str(it.get("title") or ""),
                url=str(it.get("url") or ""),
                rating=rating_v,
                cover=str(it.get("cover") or "") or None,
                rank=rank_v,
            )
        )
    return items


# Backward-compat: keep the old helper name used in earlier versions.
_items_from_snapshot = items_from_snapshot


__all__ = ["items_from_snapshot", "_items_from_snapshot"]
