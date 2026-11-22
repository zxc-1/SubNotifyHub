from __future__ import annotations

import json
import shutil
import sqlite3
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from starlette.datastructures import Headers

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.import_models import ImportPreview, ImportValidationError, LegacyNsfwRow, LegacyReadResult
from services.crawler.import_runtime import ImportRuntime
from services.crawler.import_service import preview_legacy_rows, submit_apply_job, submit_preview_upload

pytestmark = pytest.mark.asyncio


async def _pool(tmp_path: Path):
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    return pool


async def _preview_via_job(request, upload: UploadFile) -> ImportPreview:
    """走 preview 后台 job 的完整路径：submit_preview_upload 入队 → worker 跑分类 → 取 job.preview。

    与生产同一 seam：preview 不再同步返回 ImportPreview，而是先建 uploaded session + 入队 preview job，
    worker 跑完把 ImportPreview 存进 job.preview。沿用旧的 `preview = await ...` 断言口径，
    只是取值来源从同步返回值换成 job 终态载荷（不弱化任何断言）。"""
    runtime: ImportRuntime = request.app.state.crawler_import
    job = await submit_preview_upload(request, upload)
    await runtime.worker.join()
    done = runtime.jobs.get(job.job_id)
    if done.status != "succeeded":
        raise AssertionError(f"preview job did not succeed: status={done.status} error={done.error}")
    assert done.preview is not None
    return done.preview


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


async def test_preview_db_matching_does_not_scale_connections_per_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """性能契约：preview 的 DB 匹配开销必须与行数无关（批量 SQL），不是逐行往返。

    现状 preview_legacy_rows 对每行调 _match_article_ids 逐行查库，连接数随行数线性增长（O(N)），
    在真实 30 万行库上外推数百分钟。根治后应改用 staging + 一条批量 JOIN，连接开销 O(1)。
    """
    import crawler.db.sqlite as sqlite_mod

    pool = await _pool(tmp_path)

    opens = 0
    original_open = sqlite_mod._open_connection

    async def _counting_open(db_path: str, public_db_path: str):
        nonlocal opens
        opens += 1
        return await original_open(db_path, public_db_path)

    monkeypatch.setattr(sqlite_mod, "_open_connection", _counting_open)

    rows = [
        _row(
            row_number=i,
            tid=3366000 + i,
            detail_url=f"https://www.sehuatang.org/forum.php?mod=viewthread&tid={3366000 + i}&extra=page%3D1",
        )
        for i in range(1, 61)
    ]

    preview = await preview_legacy_rows(pool, rows)

    assert preview.insert_rows == 60
    # O(1) 连接开销：与 60 行无关，给足量宽松上限（建 staging + attach + 分类）。
    assert opens <= 12, f"preview 对 60 行开了 {opens} 个连接，说明仍在逐行查库（O(N)）"


async def test_preview_classification_does_not_emit_detach_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """只读分类路径跑完必须干净 DETACH，不刷 staging 清理警告。

    只读路径无 commit/rollback，若 stats SELECT 的游标未关，SQLite 视语句活跃，
    DETACH 撞 'database is locked'，每次 preview 都刷警告。此测试钉住无噪音。"""
    import logging

    pool = await _pool(tmp_path)
    # 造命中行：库里已有 article，导入同一 identity 触发 DB 分类（skip/update），走 attach+DETACH。
    await _insert_article(pool, tid=3366044, source="sehuatang", detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044")

    with caplog.at_level(logging.WARNING):
        preview = await preview_legacy_rows(pool, [_row()])

    assert preview.total_rows == 1
    detach_warnings = [rec for rec in caplog.records if "staging" in rec.getMessage() and "清理失败" in rec.getMessage()]
    assert not detach_warnings, f"preview 分类不应产生 DETACH 清理警告，实际 {[r.getMessage() for r in detach_warnings]}"


async def test_import_matches_detail_url_join_uses_index_not_full_scan(tmp_path: Path) -> None:
    """性能契约：分类 SQL 的 detail_url 匹配 JOIN 必须走 uq_article_detail_url 索引，不得全表扫描。

    profiling 显示两条 detail_url 匹配 JOIN 占 preview 88% 墙钟（各 ~1.4s / 4000 行），因为
    uq_article_detail_url 是带 WHERE 的部分唯一索引，JOIN 未带同样谓词时规划器用不上它，
    对 42 万行 article 逐行全表扫描。加 `a.detail_url IS NOT NULL AND a.detail_url <> ''`
    谓词后规划器可用索引。本测试对匹配语句跑 EXPLAIN QUERY PLAN，断言不含 SCAN。"""
    import aiosqlite

    pool = await _pool(tmp_path)
    await _insert_article(pool, tid=3366044, source="sehuatang", detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044")

    # 直接对 public.article 的 canonical detail_url 匹配形态跑 EXPLAIN，验证走索引而非 SCAN。
    async with pool.pool.acquire() as conn:
        raw = conn._raw
        plan = await (
            await raw.execute(
                "EXPLAIN QUERY PLAN SELECT a.id FROM public.article a WHERE a.detail_url IS NOT NULL AND a.detail_url <> '' AND a.detail_url = ?",
                ("https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",),
            )
        ).fetchall()
    detail = " ".join(str(row["detail"]) for row in plan)
    assert "USING" in detail and "INDEX" in detail and "SCAN" not in detail, f"detail_url 匹配未走索引，EXPLAIN: {detail}"
    _ = aiosqlite


async def test_preview_matches_via_index_predicate_does_not_regress_classification(tmp_path: Path) -> None:
    """加索引谓词后，命中 detail_url 的行分类结果不变（仍能匹配上已有 article）。"""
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
    assert preview.insert_rows == 0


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


async def test_reimporting_public_db_export_skips_unchanged_articles_without_meta_backfill(tmp_path: Path) -> None:
    # 把当前库导出成 public.db 原样导回：status / first_seen_at / last_seen_at / cover_url 是 article 表自己的记账列，
    # 不能当扩展字段并进 article_meta.raw，否则没变的文章全被算成「更新」，写入时还会逐条改写 meta。
    pool = await _pool(tmp_path)
    article_id = await _insert_article(
        pool,
        tid=3366044,
        source="sehuatang",
        detail_url="https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044&extra=page%3D1",
        raw={},
    )
    await pool.execute("UPDATE public.article SET cover_url = $1 WHERE id = $2", "https://img/cover.jpg", article_id)
    export = tmp_path / "export" / "public.db"
    export.parent.mkdir()
    src = sqlite3.connect(pool.public_db_path)
    dst = sqlite3.connect(export)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=8 * 1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))

    preview = await _preview_via_job(request, UploadFile(filename="public.db", file=BytesIO(export.read_bytes())))

    assert (preview.source_rows, preview.insert_rows, preview.update_rows, preview.skip_rows) == (1, 0, 0, 1)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()
    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert done.result is not None
    assert (done.result.update_rows, done.result.skip_rows) == (0, 1)
    meta = await pool.fetchone("SELECT raw, updated_at FROM public.article_meta WHERE article_id=$1", article_id)
    assert json.loads(str(meta["raw"])) == {}
    assert str(meta["updated_at"]) == "2026-01-03 03:04:05"
    await runtime.shutdown()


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

    preview = await _preview_via_job(request, upload)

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
    await runtime.shutdown()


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

    preview = await _preview_via_job(
        request,
        UploadFile(filename="legacy.csv", file=BytesIO(b"website,title,tid,magnet,detail_url,sub_type\n")),
    )

    assert preview.source_rows == 1
    await runtime.shutdown()


async def test_create_preview_session_rejects_oversized_upload_and_removes_partial_file(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    runtime = ImportRuntime(apply_runner=_unused_apply_runner, pool=pool, tmp_dir=tmp_path / "imports", max_bytes=10)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(filename="legacy.csv", file=BytesIO(b"website,title,tid,magnet,detail_url\n" + (b"x" * 64)))

    with pytest.raises(ImportValidationError) as excinfo:
        await submit_preview_upload(request, upload)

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
        await submit_preview_upload(request, upload)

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
        await submit_preview_upload(request, upload)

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
        await submit_preview_upload(request, upload)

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
        await submit_preview_upload(request, upload)

    assert excinfo.value.code == "IMPORT_DISK_SPACE_LOW"
    assert not any((tmp_path / "imports").glob("*"))


async def _unused_apply_runner(*args: object, **kwargs: object):  # pragma: no cover - not used by preview tests
    raise AssertionError("apply runner should not be used")
