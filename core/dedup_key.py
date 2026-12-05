"""Dedup key builders (core).

This module centralizes "enqueue dedup" signature calculation so webhook,
worker, and direct notification flows share exactly the same semantics.

Why under :mod:`core`?
- The logic depends on :mod:`core.media_identity` (path normalization + media sig).
- Both :mod:`application` and :mod:`notifier` are allowed to depend on :mod:`core`.
- Keeping it out of :mod:`notifier` avoids application->notifier reverse deps.
"""

from __future__ import annotations

import zlib
from hashlib import sha256
from typing import Any, Tuple

from core.media_identity import build_media_sig, normalize_event

try:
    # Canonical model lives in domain.
    from domain.models import NotificationContent
except Exception:  # pragma: no cover

    class _NotificationContentSentinel:  # noqa: D401
        """Sentinel type used when NotificationContent import is unavailable."""

    NotificationContent = _NotificationContentSentinel  # type: ignore


def emby_server_scope(payload: Any) -> str:
    raw = payload if isinstance(payload, dict) else getattr(getattr(payload, "source_event", None), "raw", {})
    server = raw.get("Server") or raw.get("server")
    server_id = (server.get("Id") or server.get("id")) if isinstance(server, dict) else None
    return f"emby:{sha256(str(server_id).encode()).hexdigest()}:" if server_id else ""


def _is_library_like_event(ev: str) -> bool:
    """Whether *ev* represents an Emby 'library import/add/update' style event.

    Emby can emit multiple events for the same media during import (e.g.
    Library.New / ItemAdded / ItemUpdated). If we include the raw event in the
    dedup key, the same media may be enqueued twice and produce duplicate TG
    notifications. For these library-ish events we dedup by media signature only.
    """
    s = str(ev or "").strip().lower()
    if not s:
        return False
    # normalize_event() only strips spaces; keep this tolerant.
    if s in {"itemadded", "itemupdated", "librarynew", "libraryupdated"}:
        return True
    if s in {"library.new", "library.updated", "library_new", "library_updated"}:
        return True
    return False


def _payload_item_dict(payload: dict[str, Any]) -> dict[str, Any]:
    item = payload.get("Item") or payload.get("item") or {}
    if isinstance(item, dict) and item:
        nested = {
            "Id": item.get("Id") or item.get("id") or item.get("ItemId") or item.get("itemId"),
            "Name": item.get("Name") or item.get("name") or item.get("ItemName") or item.get("itemName"),
            "Path": item.get("Path") or item.get("path") or item.get("ItemPath") or item.get("itemPath"),
            "Type": item.get("Type") or item.get("type") or item.get("ItemType") or item.get("itemType"),
            "SeriesId": item.get("SeriesId") or item.get("seriesId"),
            "SeriesName": item.get("SeriesName") or item.get("seriesName"),
            "ParentIndexNumber": item.get("ParentIndexNumber") or item.get("parentIndexNumber"),
            "IndexNumber": item.get("IndexNumber") or item.get("indexNumber"),
        }
        return {key: value for key, value in nested.items() if value not in (None, "")}
    flat = {
        "Id": payload.get("ItemId") or payload.get("itemId"),
        "Name": payload.get("ItemName") or payload.get("itemName"),
        "Path": payload.get("ItemPath") or payload.get("itemPath") or payload.get("Path") or payload.get("path"),
        "Type": payload.get("ItemType") or payload.get("itemType") or payload.get("Type") or payload.get("type"),
        "SeriesId": payload.get("SeriesId") or payload.get("seriesId"),
        "SeriesName": payload.get("SeriesName") or payload.get("seriesName"),
        "ParentIndexNumber": payload.get("ParentIndexNumber") or payload.get("parentIndexNumber"),
        "IndexNumber": payload.get("IndexNumber") or payload.get("indexNumber"),
    }
    return {key: value for key, value in flat.items() if value not in (None, "")}


def compute_enqueue_dedup(
    payload: Any,
    *,
    episode_strategy: str = "default",
) -> Tuple[str, str, str]:
    """Compute (dedup_key, event, media_sig) for an enqueue payload.

    Args:
        payload: webhook dict or :class:`domain.models.NotificationContent`.
        episode_strategy: passed to :func:`core.media_identity.build_media_sig`.

    Returns:
        (key, event, media_sig)
    """

    key = ""
    media_sig = ""
    event = ""

    if isinstance(payload, dict):
        event = normalize_event(payload.get("Event") or payload.get("event") or payload.get("NotificationType") or payload.get("notificationType") or "")
        library_id = str(payload.get("LibraryId") or payload.get("libraryId") or "").strip()

        item = _payload_item_dict(payload)
        if item:
            item_id = str(item.get("Id") or item.get("id") or "").strip()
            item_name = str(item.get("Name") or item.get("name") or "").strip()
            item_path = str(item.get("Path") or item.get("path") or "").strip()
            media_sig = build_media_sig(
                item_id=item_id,
                item_path=item_path,
                item_name=item_name,
                library_id=library_id,
                item_type=item.get("Type") or item.get("type") or "",
                series_id=item.get("SeriesId") or item.get("seriesId") or "",
                series_name=item.get("SeriesName") or item.get("seriesName") or "",
                season_number=item.get("ParentIndexNumber") or item.get("parentIndexNumber"),
                episode_number=item.get("IndexNumber") or item.get("indexNumber"),
                episode_strategy=episode_strategy,
            )
            if media_sig:
                key = f"lib:{media_sig}" if _is_library_like_event(event) else (f"ev:{event}|{media_sig}" if event else media_sig)
        return emby_server_scope(payload) + key if key else "", event, media_sig

    # NotificationContent payloads
    if isinstance(payload, NotificationContent):
        event = normalize_event(getattr(payload, "event", "") or "")
        media_key = str(getattr(payload, "media_key", "") or "").strip()
        if media_key:
            key = f"lib:{media_key}" if _is_library_like_event(event) else (f"ev:{event}|{media_key}" if event else media_key)
            media_sig = media_key
            return emby_server_scope(payload) + key, event, media_sig

        # System/subscription notifications: hash stable content lines.
        txt = str(getattr(payload, "text", "") or "").strip()
        sig_lines: list[str] = []
        for ln in txt.splitlines() if txt else []:
            s2 = " ".join(str(ln or "").split()).strip()
            if not s2:
                continue
            if s2.startswith("🕒"):
                continue
            sig_lines.append(s2)
            if len(sig_lines) >= 5:
                break
        sig = "|".join(sig_lines).lower()
        if sig:
            h = zlib.crc32(sig.encode("utf-8")) & 0xFFFFFFFF
            key = f"sys:{h:08x}"
        return emby_server_scope(payload) + key if key else "", event, media_sig

    return "", "", ""
