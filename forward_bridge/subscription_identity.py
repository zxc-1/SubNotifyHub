"""Validated subscription identities and conservative legacy cache lookup."""

from __future__ import annotations

from typing import Any


class SubscriptionStateUnavailable(RuntimeError):
    """Remote state or media identity cannot safely authorize a mutation."""


def remote_subscription_uuid(row: dict) -> str | None:
    info, params = row.get("subscription_info"), row.get("params")
    values = (info.get("uuid") if isinstance(info, dict) else None, row.get("uuid"), params.get("uuid") if isinstance(params, dict) else None)
    uuids = {value.strip() for value in values if isinstance(value, str) and value.strip()}
    return uuids.pop() if len(uuids) == 1 else None


def normalize_media_type(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in {"movie", "tv"} else ""


def subscription_identity(media_type: str, tmdb_id: int) -> tuple[str, int]:
    kind = normalize_media_type(media_type)
    if not kind or isinstance(tmdb_id, bool) or int(tmdb_id) <= 0:
        raise SubscriptionStateUnavailable("identity_unavailable: verified movie/tv and TMDB ID required")
    return kind, int(tmdb_id)


def entry_media_type(entry: dict) -> str:
    raw = entry.get("raw") or {}
    params = raw.get("params") or {} if isinstance(raw, dict) else {}
    return normalize_media_type(entry.get("media_type") or params.get("media_type") or params.get("type"))


def matching_entries(cache: dict, tmdb_id: int) -> list[dict]:
    matches = []
    for key, entry in cache.items():
        if not isinstance(entry, dict):
            continue
        raw_id = key[1] if isinstance(key, tuple) and len(key) == 2 else key
        try:
            if int(raw_id) == int(tmdb_id):
                matches.append(entry)
        except (ValueError, TypeError):
            continue
    return matches


def lookup_entry(cache: dict, tmdb_id: int, media_type: str = "", *, strict: bool = False) -> dict | None:
    kind = normalize_media_type(media_type)
    matches = matching_entries(cache, tmdb_id)
    unknown = any(not entry_media_type(entry) for entry in matches)
    valid = [entry for entry in matches if entry_media_type(entry) and (not kind or entry_media_type(entry) == kind)]
    if unknown or len(valid) > 1 or (media_type and not kind):
        if strict:
            raise SubscriptionStateUnavailable("identity_unavailable: unknown or ambiguous subscription identity")
        return None
    return valid[0] if valid else None


def payload_media_type(payload: Any, *, infer: bool = True) -> str:
    from .seasons import guess_media_type

    explicit = normalize_media_type(getattr(payload, "type", ""))
    if explicit:
        return explicit
    return guess_media_type(payload) if infer or getattr(payload, "type", None) else ""
