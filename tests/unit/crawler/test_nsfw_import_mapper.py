from __future__ import annotations

import pytest

from services.crawler.import_mapper import (
    build_import_identity,
    canonicalize_import_source,
    extra_meta_fields,
    normalize_legacy_row,
    validate_required_fields,
)
from services.crawler.import_models import ImportValidationError, LegacyNsfwRow


def _row(**overrides: object) -> LegacyNsfwRow:
    values: dict[str, object] = {
        "row_number": 1,
        "original_filename": "legacy.csv",
        "tid": 3366044,
        "number": "ABC-001",
        "title": "Title A",
        "publish_date": "2026-01-01",
        "magnet": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
        "preview_images": "https://img/a.jpg",
        "detail_url": "https://www.sehuatang.org/thread-3366044-1-1.html",
        "size": 1024,
        "section": "Section",
        "category": "Category",
        "website": "sehuatang",
        "create_time": "2026-01-02 03:04:05",
        "update_time": "2026-01-03 03:04:05",
        "sub_type": "movie",
        "emby": 1,
    }
    values.update(overrides)
    return LegacyNsfwRow(**values)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (" SHT ", "sehuatang"),
        ("sht", "sehuatang"),
        ("SeHuaTang", "sehuatang"),
        (" X1080X ", "x1080x"),
        ("x1080", "x1080x"),
        ("1080x", "x1080x"),
        (" T66Y ", "t66y"),
    ],
)
def test_source_aliases_are_canonicalized_before_identity(raw: str, expected: str) -> None:
    assert canonicalize_import_source(raw) == expected


def test_unknown_source_is_blocking_row_error() -> None:
    with pytest.raises(ImportValidationError) as excinfo:
        canonicalize_import_source("unknown")

    assert excinfo.value.code == "INVALID_IMPORT_SOURCE"
    assert excinfo.value.details == {"source": "unknown"}


def test_normalize_legacy_row_preserves_missing_optional_fields_as_none() -> None:
    normalized = normalize_legacy_row(_row(sub_type=None, preview_images="", number=""))

    assert normalized.source == "sehuatang"
    assert normalized.sub_type is None
    assert normalized.preview_images == []
    assert normalized.number is None


def test_identity_separates_canonical_and_stored_detail_url() -> None:
    row = _row(
        website="SHT",
        tid=3366044,
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044&extra=page%3D1&page=2",
    )

    identity = build_import_identity(row)

    assert identity.identity_canonical_detail_url == "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044"
    assert identity.stored_detail_url == "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044&extra=page%3D1&page=2"
    assert identity.source_tid_candidates == [3366044]
    assert identity.magnet_hash == "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize("tid", [1040669, 10406690000])
def test_x1080x_tid_candidates_match_thread_tid_and_legacy_alias(tid: int) -> None:
    row = _row(
        website="x1080",
        tid=tid,
        detail_url="https://x1080x.example/forum.php?mod=viewthread&tid=1040669&extra=page%3D1",
    )

    identity = build_import_identity(row)

    assert identity.identity_canonical_detail_url == "https://x1080x.example/forum.php?mod=viewthread&tid=1040669"
    assert identity.source_tid_candidates == [1040669, 10406690000]


def test_x1080x_canonical_url_uses_real_thread_tid_from_url_not_scaled_legacy_tid() -> None:
    row = _row(
        website="x1080x",
        tid=10406690000,
        detail_url="https://x1080x.example/forum.php?mod=viewthread&tid=1040669",
    )

    identity = build_import_identity(row)

    assert identity.identity_canonical_detail_url == "https://x1080x.example/forum.php?mod=viewthread&tid=1040669"
    assert "10406690000" not in identity.identity_canonical_detail_url
    assert identity.source_tid_candidates == [1040669, 10406690000]


def test_missing_tid_and_detail_url_returns_missing_identity_error() -> None:
    with pytest.raises(ImportValidationError) as excinfo:
        build_import_identity(_row(tid=None, detail_url=""))

    assert excinfo.value.code == "MISSING_IMPORT_IDENTITY"
    assert excinfo.value.details == {"row_number": 1}


def test_validate_required_fields_rejects_empty_title_before_identity_mapping() -> None:
    with pytest.raises(ImportValidationError) as excinfo:
        validate_required_fields(_row(title="  "))

    assert excinfo.value.code == "INVALID_IMPORT_FILE"
    assert excinfo.value.details == {"field": "title", "row_number": 1}


def test_extra_meta_fields_returns_non_empty_extra_values_only() -> None:
    row = _row(extra={"studio": " Studio A ", "empty": "", "none": None, "rating": 5})

    assert extra_meta_fields(row) == {"studio": "Studio A", "rating": 5}
