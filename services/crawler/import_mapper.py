from __future__ import annotations

import json
from typing import Any

from crawler.pipeline.article_identity import canonical_detail_url, extract_magnet_hash, parse_source_tid
from services.crawler.import_models import ImportIdentity, ImportValidationError, LegacyNsfwRow, NormalizedLegacyRow

_SOURCE_ALIASES = {
    "sht": "sehuatang",
    "sehuatang": "sehuatang",
    "x1080": "x1080x",
    "1080x": "x1080x",
    "x1080x": "x1080x",
    "t66y": "t66y",
}


def canonicalize_import_source(value: Any) -> str:
    raw = str(value or "").strip().lower()
    source = _SOURCE_ALIASES.get(raw)
    if not source:
        raise ImportValidationError("INVALID_IMPORT_SOURCE", "invalid import source", details={"source": raw})
    return source


def normalize_preview_images(value: Any) -> list[str]:
    text = _clean_text(value)
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    return [part.strip() for part in text.replace("\r", "\n").split("\n") if part.strip()]


def normalize_legacy_row(row: LegacyNsfwRow) -> NormalizedLegacyRow:
    validate_required_fields(row)
    return NormalizedLegacyRow(
        row_number=row.row_number,
        source=canonicalize_import_source(row.website),
        tid=row.tid,
        number=_clean_text(row.number),
        title=_clean_text(row.title),
        publish_date=_clean_text(row.publish_date),
        magnet=_clean_text(row.magnet),
        preview_images=normalize_preview_images(row.preview_images),
        detail_url=_clean_text(row.detail_url),
        size=row.size,
        section=_clean_text(row.section),
        category=_clean_text(row.category),
        create_time=_clean_text(row.create_time),
        update_time=_clean_text(row.update_time),
        sub_type=_clean_text(row.sub_type),
        emby=row.emby,
        extra=dict(row.extra or {}),
    )


def build_import_identity(row: LegacyNsfwRow) -> ImportIdentity:
    normalized = normalize_legacy_row(row)
    stored_detail_url = normalized.detail_url
    canonical_tid = _canonical_tid_for_url(normalized)
    identity_canonical_detail_url = (
        canonical_detail_url(normalized.source, stored_detail_url, external_id=canonical_tid or normalized.tid) if stored_detail_url else None
    )
    source_tid_candidates = _source_tid_candidates(normalized.source, row_tid=normalized.tid, url_tid=canonical_tid)
    magnet_hash = extract_magnet_hash(normalized.magnet)
    if not identity_canonical_detail_url and not stored_detail_url and not source_tid_candidates:
        raise ImportValidationError(
            "MISSING_IMPORT_IDENTITY",
            "missing import identity",
            row_number=row.row_number,
            details={"row_number": row.row_number},
        )
    return ImportIdentity(
        identity_canonical_detail_url=identity_canonical_detail_url,
        stored_detail_url=stored_detail_url,
        source_tid_candidates=source_tid_candidates,
        magnet_hash=magnet_hash,
    )


def validate_required_fields(row: LegacyNsfwRow) -> None:
    for field in ("title", "magnet", "website"):
        if not _clean_text(getattr(row, field)):
            raise ImportValidationError(
                "INVALID_IMPORT_FILE",
                "empty required import field",
                row_number=row.row_number,
                details={"field": field, "row_number": row.row_number},
            )


def extra_meta_fields(row: LegacyNsfwRow) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in dict(row.extra or {}).items():
        name = str(key or "").strip()
        if not name or value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        out[name] = value
    return out


def _canonical_tid_for_url(row: NormalizedLegacyRow) -> int | None:
    if not row.detail_url:
        return row.tid
    url_tid = parse_source_tid(row.source, external_id="", detail_url=row.detail_url, raw={})
    if row.source == "x1080x" and url_tid is not None:
        return url_tid
    return url_tid or row.tid


def _source_tid_candidates(source: str, *, row_tid: int | None, url_tid: int | None) -> list[int]:
    candidates: list[int] = []
    for value in (url_tid, row_tid):
        _append_tid(candidates, value)
    if source == "x1080x":
        for value in tuple(candidates):
            if value and value < 1_000_000_000:
                _append_tid(candidates, value * 10000)
            if value and value % 10000 == 0:
                _append_tid(candidates, value // 10000)
        candidates.sort()
    return candidates


def _append_tid(values: list[int], value: int | None) -> None:
    if value is not None and value > 0 and value not in values:
        values.append(value)


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
