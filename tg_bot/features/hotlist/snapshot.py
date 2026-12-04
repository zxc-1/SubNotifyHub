"""Douban hotlist feature: snapshot -> model conversion.

This module is intentionally pure (no I/O), and focuses on compatibility when
the stored snapshot schema evolves.
"""

from __future__ import annotations

from douban_hotlist.models import HotlistItem
from douban_hotlist.parser_hotlist_ops import _trusted_media_type, _trusted_year


def _snapshot_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _snapshot_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value.strip()))
        except ValueError:
            return None
    return None


def items_from_snapshot(raw_items: list) -> list[HotlistItem]:
    """Convert raw snapshot items (dicts / models) into ``HotlistItem`` list.

    The store may contain older snapshots with slightly different field types.
    We try to be permissive and drop invalid entries.
    """

    items: list[HotlistItem] = []
    for it in raw_items or []:
        if isinstance(it, HotlistItem):
            items.append(it)
            continue
        if not isinstance(it, dict):
            continue
        sid = str(it.get("subject_id") or "").strip()
        if not sid:
            continue

        rating_v = _snapshot_float(it.get("rating"))
        rank_v = _snapshot_int(it.get("rank"))

        items.append(
            HotlistItem(
                subject_id=sid,
                title=str(it.get("title") or ""),
                url=str(it.get("url") or ""),
                rating=rating_v,
                cover=str(it.get("cover") or "") or None,
                rank=rank_v,
                year=_trusted_year(it.get("year")),
                media_type=_trusted_media_type(it.get("media_type")),
            )
        )
    return items


# Backward-compat: keep the old helper name used in earlier versions.
_items_from_snapshot = items_from_snapshot


__all__ = ["items_from_snapshot", "_items_from_snapshot"]
