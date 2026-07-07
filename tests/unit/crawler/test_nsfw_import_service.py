from __future__ import annotations

import json
import shutil
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from starlette.datastructures import Headers

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.import_models import ImportPreview, ImportValidationError, LegacyNsfwRow, LegacyReadResult
from services.crawler.import_runtime import ImportRuntime
from services.crawler.import_service import create_preview_session, preview_legacy_rows

pytestmark = pytest.mark.asyncio


async def _pool(tmp_path: Path):
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    return pool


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
        "detail_url": "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044&extra=page%3D1",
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


async def _insert_article(
    pool,
    *,
    tid: int,
    source: str,
    detail_url: str,
    title: str = "Title A",
    sub_type: str | None = "movie",
    updated_at: str = "2026-01-03 03:04:05",
    raw: dict[str, object] | None = None,
) -> int:
    row = await pool.fetchone(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, created_at, updated_at
        )
        VALUES ($1,$2,$3,'2026-01-01',
          'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
          '0123456789abcdef0123456789abcdef01234567',
          '["https://img/a.jpg"]',$4,1024,'Section','Category',$5,'ABC-001',
          '2026-01-02 03:04:05',$6)
        RETURNING id
        """,
        tid,
        source,
        title,
        detail_url,
        sub_type,
        updated_at,
    )
    article_id = int(row["id"])
    await pool.execute(
        "INSERT INTO public.article_meta (article_id, raw, updated_at) VALUES ($1,$2,'2026-01-03 03:04:05')",
        article_id,
        json.dumps(raw or {}, ensure_ascii=False),
    )
    await pool.execute("INSERT INTO public.article_flags (article_id, emby) VALUES ($1, 1)", article_id)
    return article_id


async def test_preview_empty_database_counts_all_rows_as_insert(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    preview = await preview_legacy_rows(pool, [_row()])

    assert preview.total_rows == 1
    assert preview.insert_rows == 1
    assert preview.skip_rows == 0
    assert preview.update_rows == 0
    assert preview.conflict_rows == 0
    assert preview.blocked is False


async def test_preview_existing_legacy_raw_empty_is_skip_without_meta_backfill(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    await _insert_article(
        pool,
        tid=3366044,
        source="sehuatang",
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044&extra=page%3D1",
        raw={},
    )

    preview = await preview_legacy_rows(pool, [_row()])

    assert preview.skip_rows == 1
    assert preview.update_rows == 0
    meta = await pool.fetchone("SELECT raw, updated_at FROM public.article_meta WHERE article_id=1")
    assert json.loads(str(meta["raw"])) == {}
    assert str(meta["updated_at"]) == "2026-01-03 03:04:05"


async def test_preview_existing_article_missing_field_counts_as_update(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    await _insert_article(
        pool,
        tid=3366044,
        source="sehuatang",
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044&extra=page%3D1",
        sub_type=None,
    )

    preview = await preview_legacy_rows(pool, [_row(sub_type="movie")])

    assert preview.update_rows == 1
    assert preview.skip_rows == 0
    assert preview.stale_rows == 0


async def test_preview_older_import_that_only_rolls_back_existing_nonempty_field_counts_stale(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    await _insert_article(
        pool,
        tid=3366044,
        source="sehuatang",
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044&extra=page%3D1",
        title="Current New Title",
        updated_at="2026-02-01 00:00:00",
    )

    preview = await preview_legacy_rows(pool, [_row(title="Old Title", update_time="2026-01-01 00:00:00")])

    assert preview.stale_rows == 1
    assert preview.update_rows == 0
    assert preview.skip_rows == 0


async def test_preview_x1080x_tid_alias_hits_existing_article(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    await _insert_article(
        pool,
        tid=10406690000,
        source="x1080x",
        detail_url="https://x1080x.example/forum.php?mod=viewthread&tid=1040669&extra=page%3D1",
    )

    preview = await preview_legacy_rows(
        pool,
        [
            _row(
                tid=1040669,
                website="x1080",
                detail_url="https://x1080x.example/forum.php?mod=viewthread&tid=1040669",
            )
        ],
    )

    assert preview.skip_rows == 1
    assert preview.insert_rows == 0
    assert preview.conflict_rows == 0


async def test_preview_blocks_when_detail_url_and_tid_match_different_articles(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    await _insert_article(pool, tid=3366044, source="sehuatang", detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044")
    await _insert_article(pool, tid=9999999, source="sehuatang", detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=9999999")

    preview = await preview_legacy_rows(
        pool,
        [
            _row(
                tid=9999999,
                detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
            )
        ],
    )

    assert preview.blocked is True
    assert preview.conflict_rows == 1
    assert preview.errors[0].code == "IMPORT_IDENTITY_CONFLICT"
    assert preview.errors[0].details == {"row_number": 1, "matched_article_ids": [1, 2]}


async def test_preview_counts_equivalent_duplicate_identity_rows_without_double_insert(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    first = _row(row_number=1)
    duplicate = _row(row_number=2)

    preview = await preview_legacy_rows(pool, [first, duplicate])

    assert preview.insert_rows == 1
    assert preview.duplicate_identity_rows == 1
    assert preview.conflict_rows == 0
    assert preview.blocked is False


async def test_preview_blocks_non_equivalent_duplicate_identity_rows(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    first = _row(row_number=1, title="Title A")
    conflicting = _row(row_number=2, title="Different Title")

    preview = await preview_legacy_rows(pool, [first, conflicting])

    assert preview.insert_rows == 1
    assert preview.duplicate_identity_rows == 0
    assert preview.conflict_rows == 1
    assert preview.blocked is True
    assert preview.errors[0].code == "IMPORT_SOURCE_IDENTITY_CONFLICT"
    assert preview.errors[0].details == {"row_number": 2, "first_row_number": 1}


async def test_preview_blocks_non_equivalent_rows_sharing_source_tid_even_with_different_detail_urls(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    preview = await preview_legacy_rows(
        pool,
        [
            _row(row_number=1, tid=3366044, detail_url="https://www.sehuatang.org/thread-3366044-1-1.html", title="Title A"),
            _row(row_number=2, tid=3366044, detail_url="https://www.sehuatang.org/thread-9999999-1-1.html", title="Title B"),
        ],
    )

    assert preview.blocked is True
    assert preview.conflict_rows == 1
    assert preview.errors[0].code == "IMPORT_SOURCE_IDENTITY_CONFLICT"
    assert preview.errors[0].details == {"row_number": 2, "first_row_number": 1}


async def test_preview_newer_import_changes_existing_nonempty_field_counts_update(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    await _insert_article(
        pool,
        tid=3366044,
        source="sehuatang",
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
        title="Old Title",
        updated_at="2026-01-01 00:00:00",
    )

    preview = await preview_legacy_rows(pool, [_row(title="New Title", update_time="2026-01-03 00:00:00")])

    assert preview.update_rows == 1
    assert preview.skip_rows == 0
    assert preview.stale_rows == 0


async def test_preview_existing_empty_magnet_hash_is_update_without_attribute_error(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    article_id = await _insert_article(
        pool,
        tid=3366044,
        source="sehuatang",
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
    )
    await pool.execute("UPDATE public.article SET magnet_hash=NULL WHERE id=$1", article_id)

    preview = await preview_legacy_rows(pool, [_row()])

    assert preview.update_rows == 1


async def test_preview_counts_duplicate_source_magnet_groups_without_blocking(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    first = _row(row_number=1, tid=3366044, detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044")
    second = _row(row_number=2, tid=3366045, detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366045")
    third = _row(
        row_number=3,
        tid=3366046,
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366046",
        magnet="magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98",
    )

    preview = await preview_legacy_rows(pool, [first, second, third])

    assert preview.insert_rows == 3
    assert preview.duplicate_source_magnet_groups == 1
    assert preview.blocked is False


async def test_preview_collects_invalid_source_as_row_error_without_raising(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    preview = await preview_legacy_rows(pool, [_row(row_number=7, website="unknown")])

    assert preview.blocked is True
    assert preview.invalid_rows == 1
    assert preview.insert_rows == 0
    assert preview.errors[0].code == "INVALID_IMPORT_SOURCE"
    assert preview.errors[0].details == {"source": "unknown", "row_number": 7}


async def test_preview_collects_empty_required_field_as_row_error_without_inserting(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    preview = await preview_legacy_rows(pool, [_row(row_number=8, title="")])

    assert preview.blocked is True
    assert preview.invalid_rows == 1
    assert preview.insert_rows == 0
    assert preview.valid_rows == 0
    assert preview.errors[0].code == "INVALID_IMPORT_FILE"
    assert preview.errors[0].details == {"field": "title", "row_number": 8}


async def test_create_preview_session_streams_csv_to_runtime_tmp_and_registers_session(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Title A,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )

    preview = await create_preview_session(request, upload)

    assert preview.file_name == "legacy.csv"
    assert preview.file_type == "csv"
    assert preview.file_size > 0
    assert preview.file_sha256
    assert preview.source_rows == 1
    assert preview.valid_rows == 1
    assert preview.insert_rows == 1
    assert preview.sources == {"sehuatang": 1}
    session = runtime.sessions.get(preview.import_id)
    assert session.status == "previewed"
    assert session.source_path is not None
    assert session.source_path.exists()
    assert session.file_sha256 == preview.file_sha256


async def test_create_preview_session_passes_reader_iterable_to_preview_without_materializing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    row = _row(title="Streamed Preview")

    from services.crawler import import_service

    def _fake_reader(*args: object, **kwargs: object) -> LegacyReadResult:
        return LegacyReadResult(rows=(item for item in [row]))

    async def _fake_preview(_pool_arg: object, rows: object) -> ImportPreview:
        assert not isinstance(rows, list)
        consumed = list(rows)
        preview = ImportPreview(import_id="fake")
        preview.source_rows = len(consumed)
        preview.valid_rows = len(consumed)
        preview.total_rows = len(consumed)
        preview.insert_rows = len(consumed)
        preview.sources = {"sehuatang": len(consumed)}
        return preview

    monkeypatch.setattr(import_service, "read_legacy_nsfw_csv", _fake_reader)
    monkeypatch.setattr(import_service, "preview_legacy_rows", _fake_preview)

    preview = await create_preview_session(
        request,
        UploadFile(filename="legacy.csv", file=BytesIO(b"website,title,tid,magnet,detail_url,sub_type\n")),
    )

    assert preview.source_rows == 1


async def test_create_preview_session_rejects_oversized_upload_and_removes_partial_file(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=10)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(filename="legacy.csv", file=BytesIO(b"website,title,tid,magnet,detail_url\n" + (b"x" * 64)))

    with pytest.raises(ImportValidationError) as excinfo:
        await create_preview_session(request, upload)

    assert excinfo.value.code == "IMPORT_FILE_TOO_LARGE"
    assert not any((tmp_path / "imports").glob("*"))


async def test_create_preview_session_rejects_content_length_over_limit_before_streaming(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=10)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(b"small"),
        headers=Headers({"content-length": "2048"}),
    )

    with pytest.raises(ImportValidationError) as excinfo:
        await create_preview_session(request, upload)

    assert excinfo.value.code == "IMPORT_FILE_TOO_LARGE"
    assert excinfo.value.details == {"max_bytes": 10}
    assert not any((tmp_path / "imports").glob("*"))


async def test_create_preview_session_rejects_content_length_mismatch_after_streaming(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Length Mismatch,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
        headers=Headers({"content-length": "10"}),
    )

    with pytest.raises(ImportValidationError) as excinfo:
        await create_preview_session(request, upload)

    assert excinfo.value.code == "INVALID_IMPORT_FILE"
    assert excinfo.value.details["content_length"] == 10
    assert excinfo.value.details["actual_size"] > 10
    assert not any((tmp_path / "imports").glob("*"))


async def test_create_preview_session_rejects_unsupported_extension_with_frozen_error_code(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(filename="legacy.txt", file=BytesIO(b"not a supported import file"))

    with pytest.raises(ImportValidationError) as excinfo:
        await create_preview_session(request, upload)

    assert excinfo.value.code == "UNSUPPORTED_IMPORT_FILE_TYPE"
    assert excinfo.value.details == {"extension": ".txt"}
    assert not (tmp_path / "imports").exists()


async def test_create_preview_session_rejects_low_disk_space_before_writing_upload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url\n"
            b"sehuatang,Low Disk,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044\n"
        ),
    )

    monkeypatch.setattr(shutil, "disk_usage", lambda _path: shutil._ntuple_diskusage(total=1024, used=1023, free=1))

    with pytest.raises(ImportValidationError) as excinfo:
        await create_preview_session(request, upload)

    assert excinfo.value.code == "IMPORT_DISK_SPACE_LOW"
    assert not any((tmp_path / "imports").glob("*"))


async def _unused_apply_runner(*args: object, **kwargs: object):  # pragma: no cover - not used by preview tests
    raise AssertionError("apply runner should not be used")
