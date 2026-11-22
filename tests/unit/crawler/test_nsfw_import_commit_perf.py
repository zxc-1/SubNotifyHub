from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import UploadFile

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler import import_service
from services.crawler.import_models import ImportPreview
from services.crawler.import_runtime import ImportRuntime
from services.crawler.import_service import create_import_staging, submit_apply_job, submit_preview_upload

pytestmark = pytest.mark.asyncio


async def _preview_via_job(request, upload: UploadFile) -> ImportPreview:
    runtime: ImportRuntime = request.app.state.crawler_import
    job = await submit_preview_upload(request, upload)
    await runtime.worker.join()
    done = runtime.jobs.get(job.job_id)
    if done.status != "succeeded":
        raise AssertionError(f"preview job did not succeed: status={done.status} error={done.error}")
    assert done.preview is not None
    return done.preview


# ---------------------------------------------------------------------------
# A. import_inserted_map 必须走 article 索引，不能退化成 OR-join 全表扫描（O(N²) 根因）。
# ---------------------------------------------------------------------------


async def _query_plan_after_import_indexes(tmp_path: Path, statement: str) -> list[tuple[object, ...]]:
    """按 committing 的顺序建好 import_work（一行要插入的数据）、插入、建临时索引，返回某条 apply SQL 的查询计划。"""
    from services.crawler.import_sql import APPLY_IMPORT_INSERT_SQL, CREATE_IMPORT_WORK_INDEXES_SQL

    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    staging_path = tmp_path / "stage.db"
    create_import_staging(
        staging_path,
        [
            {
                "row_number": 1,
                "source": "sehuatang",
                "identity_key": "canonical|https://www.sehuatang.org/forum.php?mod=viewthread&tid=1",
                "identity_canonical_detail_url": "https://www.sehuatang.org/forum.php?mod=viewthread&tid=1",
                "stored_detail_url": "https://www.sehuatang.org/forum.php?mod=viewthread&tid=1",
                "source_tid_candidates": [1],
                "payload_json": '{"tid":1,"source":"sehuatang","title":"T1","magnet":"m1","detail_url":"https://www.sehuatang.org/forum.php?mod=viewthread&tid=1"}',
            }
        ],
    )
    try:
        async with pool.pool.acquire() as conn:
            raw = conn._raw
            if getattr(raw, "in_transaction", False):
                await raw.commit()
            await raw.execute("ATTACH DATABASE ? AS import_stage", (str(staging_path),))
            await raw.execute("BEGIN IMMEDIATE")
            try:
                await import_service._prepare_import_work_tables(raw)
                for script in (APPLY_IMPORT_INSERT_SQL, CREATE_IMPORT_WORK_INDEXES_SQL):
                    await import_service._execute_sql_script(raw, script)
                cur = await raw.execute("EXPLAIN QUERY PLAN " + statement)
                return [tuple(r) for r in await cur.fetchall()]
            finally:
                await raw.execute("ROLLBACK")
    finally:
        await pool.close()


async def test_inserted_map_plan_uses_article_index_not_full_scan(tmp_path: Path) -> None:
    """回归 O(N²) 病根：inserted_map 把新插入行映射回 article.id 时，必须让 article
    走唯一索引（detail_url / source+tid），而不是对 article 做全表 SCAN。

    旧实现在 ON 子句里用 OR 连接 detail_url 与 (source,tid)，SQLite 无法跨 OR 用索引，
    退化成 41万×41万 的嵌套全扫。这里用 EXPLAIN QUERY PLAN 断言 article 的每次访问都带索引。"""
    from services.crawler.import_sql import APPLY_IMPORT_INSERTED_MAP_SQL

    map_stmt = next(s.strip() for s in APPLY_IMPORT_INSERTED_MAP_SQL.split(";") if s.strip())
    plan_rows = await _query_plan_after_import_indexes(tmp_path, map_stmt)

    detail = " | ".join(str(c) for row in plan_rows for c in row)
    # O(N²) 的真实签名是 AUTOMATIC 索引：旧 OR-join 无可用索引，SQLite 只能对 w 现建一个
    # match_count 上的临时索引（命中全部插入行），退化成 article×import_work 的嵌套全扫。
    # 拆成 UNION ALL 后，每条分支都用真实索引，计划里不应再出现任何 AUTOMATIC 索引。
    # 注：detail 通道的 "SCAN a" 是合法的——article 全扫一次、每行用 idx_import_work_incoming_detail_url
    # 索引探 import_work（O(N·logN)，实测 41 万行 0.42s），与旧的无索引嵌套全扫本质不同。
    assert "AUTOMATIC" not in detail, f"inserted_map still builds an AUTOMATIC index (O(N^2) OR-join): {detail}"
    # 两条 identity 通道都必须走 article/import_work 的真实索引。
    assert "uq_article_source_tid" in detail, f"source+tid branch does not use uq_article_source_tid: {detail}"
    assert "idx_import_work_incoming_detail_url" in detail, f"detail_url branch does not use idx_import_work_incoming_detail_url: {detail}"


async def test_update_subqueries_look_up_import_work_by_index_not_full_scan(tmp_path: Path) -> None:
    """UPDATE article 每个字段都用相关子查询按 target_article_id 回查 import_work（共 30 多条）。
    target_article_id 由 MIN(article_id) 建表得来，没有声明类型，和 INTEGER 的 article.id 比较时
    idx_import_work_target 用不上，每条子查询都整表扫 import_work。真实 42 万行库要更新 6157 篇时，
    committing 跑了 17 分钟一页都没写完（每篇 32 次全表扫）。相关子查询必须走索引。"""
    from services.crawler.import_sql import APPLY_IMPORT_REST_SQL

    update_stmt = next(s.strip() for s in APPLY_IMPORT_REST_SQL.split(";") if s.strip().startswith("UPDATE public.article"))
    plan_rows = await _query_plan_after_import_indexes(tmp_path, update_stmt)

    children: dict[object, list[str]] = {}
    for _node_id, parent_id, _notused, text in plan_rows:
        children.setdefault(parent_id, []).append(str(text))
    correlated = [node_id for node_id, _parent, _notused, text in plan_rows if str(text).startswith("CORRELATED SCALAR SUBQUERY")]
    lookups = [text for node_id in correlated for text in children.get(node_id, [])]
    assert correlated, f"expected correlated subqueries in the UPDATE plan: {plan_rows}"
    full_scans = [text for text in lookups if re.match(r"SCAN (TABLE )?import_work\b", text)]
    assert full_scans == [], f"{len(full_scans)} correlated subqueries scan the whole import_work table: {plan_rows}"
    assert all("idx_import_work_target" in text for text in lookups), lookups


async def test_commit_maps_inserted_rows_by_both_detail_url_and_source_tid(tmp_path: Path) -> None:
    """UNION 改写后，两条 identity 通道都要能把新插入行映射到 meta/flags（否则丢 meta/flags）。

    造两行：一行只有 detail_url 可匹配、一行只有 (source,tid) 可匹配（detail_url 为空），
    apply 后两行都应插入 article + article_flags（inserted_map 覆盖两条通道）。"""
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,With URL,1001,magnet:?xt=urn:btih:1111111111111111111111111111111111111111,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=1001,movie\n"
            b"x1080x,No URL,2002,magnet:?xt=urn:btih:2222222222222222222222222222222222222222,,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert done.result is not None
    assert done.result.insert_rows == 2
    # 两行都必须建 flags（走 inserted_map → import_targets → flags）。
    flags = await pool.fetch("SELECT article_id FROM public.article_flags ORDER BY article_id")
    assert len(flags) == 2
    await runtime.shutdown()


# ---------------------------------------------------------------------------
# B. reading / staging（同步 Python + sqlite）必须挪出事件循环，避免 HTTP 轮询超时。
# ---------------------------------------------------------------------------


async def test_apply_runs_reading_and_staging_off_event_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP 超时根因：run_import_job 的 _preview_pure_pass + create_import_staging 是同步长任务，
    直接在事件循环线程上跑（实测 16s + 24s），把轮询焊死。断言二者都在非事件循环线程执行。"""
    loop_thread = threading.get_ident()
    observed: dict[str, int] = {}

    real_pure_pass = import_service._preview_pure_pass
    real_create_staging = import_service.create_import_staging

    def _record_pure_pass(rows):  # noqa: ANN001
        observed["pure_pass"] = threading.get_ident()
        return real_pure_pass(rows)

    def _record_create_staging(path, rows):  # noqa: ANN001
        observed["staging"] = threading.get_ident()
        return real_create_staging(path, rows)

    monkeypatch.setattr(import_service, "_preview_pure_pass", _record_pure_pass)
    monkeypatch.setattr(import_service, "create_import_staging", _record_create_staging)

    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Offload Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    preview = await _preview_via_job(request, upload)
    # 清掉 preview 阶段的记录，只看 apply。
    observed.clear()
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert "pure_pass" in observed and "staging" in observed
    assert observed["pure_pass"] != loop_thread, "reading(_preview_pure_pass) still blocks the event loop thread"
    assert observed["staging"] != loop_thread, "staging(create_import_staging) still blocks the event loop thread"
    await runtime.shutdown()


async def test_preview_runs_reading_and_staging_off_event_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """同理 preview job：reading(_scan_source_rows，边读边写 staging) + create_import_staging 也不得阻塞事件循环。"""
    loop_thread = threading.get_ident()
    observed: dict[str, int] = {}

    real_scan = import_service._scan_source_rows
    real_create_staging = import_service.create_import_staging

    def _record_scan(rows, preview):  # noqa: ANN001
        # 生成器：在真正开始逐行读取时记线程，而不是在拿到生成器对象时
        observed["pure_pass"] = threading.get_ident()
        yield from real_scan(rows, preview)

    def _record_create_staging(path, rows):  # noqa: ANN001
        observed["staging"] = threading.get_ident()
        return real_create_staging(path, rows)

    monkeypatch.setattr(import_service, "_scan_source_rows", _record_scan)
    monkeypatch.setattr(import_service, "create_import_staging", _record_create_staging)

    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Preview Offload,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    await _preview_via_job(request, upload)

    assert "pure_pass" in observed and "staging" in observed
    assert observed["pure_pass"] != loop_thread, "preview reading still blocks the event loop thread"
    assert observed["staging"] != loop_thread, "preview staging still blocks the event loop thread"
    await runtime.shutdown()


async def _small_import(tmp_path: Path):
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    upload = UploadFile(
        filename="legacy.csv",
        file=BytesIO(
            b"website,title,tid,magnet,detail_url,sub_type\n"
            b"sehuatang,Phase Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
            b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
        ),
    )
    return pool, runtime, request, upload


async def test_apply_runs_backup_off_event_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """备份是整库 sqlite backup + integrity_check（真实 50 万行库实测把事件循环卡 4 秒），
    卡住时连 jobStatus 都答不了，前端阶段线永远看不到「备份」。必须在线程里跑。"""
    loop_thread = threading.get_ident()
    observed: dict[str, int] = {}
    real_backup = import_service._backup_public_db

    def _record_backup(runtime, *, import_id):  # noqa: ANN001
        observed["backup"] = threading.get_ident()
        return real_backup(runtime, import_id=import_id)

    monkeypatch.setattr(import_service, "_backup_public_db", _record_backup)
    pool, runtime, request, upload = await _small_import(tmp_path)
    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert observed.get("backup") not in (None, loop_thread), "backup still blocks the event loop thread"
    await runtime.shutdown()


async def test_backup_is_a_single_self_contained_file(tmp_path: Path) -> None:
    """public.db 是 WAL 库，备份会带上 WAL 头；只读校验时会在 backups/ 里留下删不掉的 -wal / -shm。
    备份要是单个自洽的文件：目录里只有它，拷回去就能用。"""
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    with open(pool.public_db_path, "rb") as fh:
        assert fh.read(20)[18:20] == b"\x02\x02", "precondition: public.db should be in WAL mode"
    runtime = SimpleNamespace(pool=pool, tmp_dir=tmp_path / "imports")

    backup_id, backup_name = import_service._backup_public_db(runtime, import_id="imp_x")

    backup_dir = tmp_path / "imports" / "backups"
    assert backup_id and sorted(p.name for p in backup_dir.iterdir()) == [backup_name]


# ---------------------------------------------------------------------------
# C. 进度不谎报：reading / analyzing / backup / committing 都没有逐行进度，运行中不报行数。
# ---------------------------------------------------------------------------


async def test_running_phases_report_no_row_progress_they_cannot_measure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """这几段都是一整块同步重活，中途不会推进行数。报 0/N 前端会停在 0% 十几秒，
    报 N/N 会在还要跑几十秒时就显示 100%；total_rows=None 让进度条走不确定态。
    以后哪段真做了逐行进度，再按段放开这条断言。"""
    marks: list[tuple[str, str, int, int | None]] = []
    pool, runtime, request, upload = await _small_import(tmp_path)
    real_mark = runtime.jobs.mark_running

    async def _record_mark(job_id, *, phase, progress_rows, total_rows):  # noqa: ANN001
        marks.append((runtime.jobs.get(job_id).kind, phase, progress_rows, total_rows))
        return await real_mark(job_id, phase=phase, progress_rows=progress_rows, total_rows=total_rows)

    monkeypatch.setattr(runtime.jobs, "mark_running", _record_mark)
    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    assert runtime.jobs.get(job.job_id).status == "succeeded"
    assert {(kind, phase) for kind, phase, _, _ in marks} >= {
        ("preview", "reading"),
        ("preview", "analyzing"),
        ("apply", "reading"),
        ("apply", "backup"),
        ("apply", "committing"),
    }
    assert [m for m in marks if m[3] is not None] == []
    await runtime.shutdown()


# ---------------------------------------------------------------------------
# D. 没有要写的就不备份：重新导入同一份导出时 41 万行全是「跳过」，原来照样整库备份（530 MB）再占写锁走一遍写入。
# ---------------------------------------------------------------------------

_LEGACY_ROW = (
    b"website,title,tid,magnet,detail_url,sub_type\n"
    b"sehuatang,Phase Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
    b"https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie\n"
)


async def _import_again(runtime: ImportRuntime, request):
    preview = await _preview_via_job(request, UploadFile(filename="legacy.csv", file=BytesIO(_LEGACY_ROW)))
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()
    return preview, runtime.jobs.get(job.job_id)


def _backups(tmp_path: Path) -> list[str]:
    backup_dir = tmp_path / "imports" / "backups"
    return sorted(p.name for p in backup_dir.iterdir()) if backup_dir.exists() else []


async def test_reimport_with_nothing_to_write_takes_no_backup(tmp_path: Path) -> None:
    pool, runtime, request, upload = await _small_import(tmp_path)
    first_preview = await _preview_via_job(request, upload)
    first = await submit_apply_job(runtime, first_preview.import_id, confirm=True)
    await runtime.worker.join()
    assert runtime.jobs.get(first.job_id).result.insert_rows == 1
    backups_before = _backups(tmp_path)
    assert len(backups_before) == 1

    preview, done = await _import_again(runtime, request)

    assert (preview.insert_rows, preview.update_rows, preview.flags_missing_rows) == (0, 0, 0)
    assert done.status == "succeeded", done.error
    assert (done.result.insert_rows, done.result.update_rows, done.result.skip_rows) == (0, 0, 1)
    assert (done.result.backup_id, done.result.backup_name) == ("", "")
    assert _backups(tmp_path) == backups_before
    assert "backup" not in [entry.phase for entry in runtime.jobs.history(done.job_id)]
    await runtime.shutdown()


async def test_reimport_that_only_restores_missing_flags_still_backs_up(tmp_path: Path) -> None:
    # 文章本身没变，但缺 article_flags 行：写入会补上这一行，这也是写库，要先备份
    pool, runtime, request, upload = await _small_import(tmp_path)
    first_preview = await _preview_via_job(request, upload)
    await submit_apply_job(runtime, first_preview.import_id, confirm=True)
    await runtime.worker.join()
    await pool.execute("DELETE FROM public.article_flags")

    preview, done = await _import_again(runtime, request)

    assert (preview.insert_rows, preview.update_rows, preview.flags_missing_rows) == (0, 0, 1)
    assert done.status == "succeeded", done.error
    assert done.result.backup_name and len(_backups(tmp_path)) == 2
    assert (await pool.fetchone("SELECT COUNT(*) AS n FROM public.article_flags"))["n"] == 1
    await runtime.shutdown()


_LEGACY_ROW_WITH_PREVIEWS = (
    b"website,title,tid,magnet,detail_url,sub_type,preview_images\n"
    b"sehuatang,Phase Title,3366044,magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567,"
    b'https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044,movie,"[""https://img.example.test/a.jpg"",""https://img.example.test/b.jpg""]"\n'
)


async def test_reimport_where_stored_json_only_differs_in_spacing_is_a_skip(tmp_path: Path) -> None:
    """库里 preview_images 是 json.dumps 默认的 ", " 分隔，重新导入算出来的是紧凑写法，内容一样。
    原来逐字比较：真实 42 万行库重新导入同一份导出，有 6157 行因此算成「更新」，照样整库备份，
    还会把这些文章的 updated_at 改成导入时间。比较要按内容，不按写法。"""
    pool, runtime, request, _upload = await _small_import(tmp_path)
    first_preview = await _preview_via_job(request, UploadFile(filename="legacy.csv", file=BytesIO(_LEGACY_ROW_WITH_PREVIEWS)))
    first = await submit_apply_job(runtime, first_preview.import_id, confirm=True)
    await runtime.worker.join()
    assert runtime.jobs.get(first.job_id).result.insert_rows == 1
    spaced = json.dumps(["https://img.example.test/a.jpg", "https://img.example.test/b.jpg"])
    await pool.execute("UPDATE public.article SET preview_images = $1, updated_at = '2026-01-01 00:00:00'", spaced)
    backups_before = _backups(tmp_path)

    preview = await _preview_via_job(request, UploadFile(filename="legacy.csv", file=BytesIO(_LEGACY_ROW_WITH_PREVIEWS)))
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()
    done = runtime.jobs.get(job.job_id)

    assert (preview.update_rows, preview.skip_rows) == (0, 1)
    assert done.status == "succeeded", done.error
    assert (done.result.update_rows, done.result.skip_rows, done.result.backup_name) == (0, 1, "")
    assert _backups(tmp_path) == backups_before
    row = await pool.fetchone("SELECT preview_images, updated_at FROM public.article")
    assert (row["preview_images"], row["updated_at"]) == (spaced, datetime(2026, 1, 1))
    await runtime.shutdown()


def _phases(runtime: ImportRuntime, job_id: str) -> list[str]:
    out: list[str] = []
    for entry in runtime.jobs.history(job_id):
        if entry.phase and (not out or out[-1] != entry.phase):
            out.append(entry.phase)
    return out


async def test_apply_reports_analyzing_while_it_works_out_what_to_write(tmp_path: Path) -> None:
    """写事务里先要算出写什么（真实 42 万行库约 18 秒），这段原来还挂着「正在读取源文件」。
    要写的走 分析 → 备份 → 写入；重新导入没有要写的，分析完就结束、不出现备份和写入。"""
    pool, runtime, request, upload = await _small_import(tmp_path)
    first_preview = await _preview_via_job(request, upload)
    first = await submit_apply_job(runtime, first_preview.import_id, confirm=True)
    await runtime.worker.join()

    _, again = await _import_again(runtime, request)

    assert _phases(runtime, first.job_id) == ["reading", "analyzing", "backup", "committing", "done"]
    assert _phases(runtime, again.job_id) == ["reading", "analyzing", "done"]
    await runtime.shutdown()


async def test_backup_holds_the_library_as_it_was_before_the_import(tmp_path: Path) -> None:
    pool, runtime, request, upload = await _small_import(tmp_path)
    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    backup = sqlite3.connect(f"{(tmp_path / 'imports' / 'backups' / done.result.backup_name).resolve().as_uri()}?mode=ro", uri=True)
    try:
        assert backup.execute("SELECT COUNT(*) FROM article").fetchone()[0] == 0
    finally:
        backup.close()
    assert (await pool.fetchone("SELECT COUNT(*) AS n FROM public.article"))["n"] == 1
    await runtime.shutdown()


async def test_failed_backup_writes_nothing_and_leaves_the_connection_usable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool, runtime, request, upload = await _small_import(tmp_path)
    real_backup = import_service._backup_public_db

    def _fail_backup(*args: object, **kwargs: object) -> tuple[str, str]:
        raise OSError("disk full")

    monkeypatch.setattr(import_service, "_backup_public_db", _fail_backup)
    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()
    assert runtime.jobs.get(job.job_id).error.code == "IMPORT_BACKUP_FAILED"
    assert (await pool.fetchone("SELECT COUNT(*) AS n FROM public.article"))["n"] == 0

    monkeypatch.setattr(import_service, "_backup_public_db", real_backup)
    _, done = await _import_again(runtime, request)
    assert done.status == "succeeded", done.error
    assert done.result.insert_rows == 1
    await runtime.shutdown()


# ---------------------------------------------------------------------------
# E. 备份只留最近几份：每次有写入的导入都整库备份一份（生产库约 500 MB），原来一份都不删，
#    导入几次就能把 /data 写满。成功写入后只留最近 3 份，失败的导入不删旧备份。
# ---------------------------------------------------------------------------


def _seed_old_backups(tmp_path: Path, count: int) -> list[str]:
    """按真实命名放几份旧备份，mtime 从旧到新依次排开（都早于这次导入）。"""
    backup_dir = tmp_path / "imports" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for index in range(count):
        name = f"backup_{index:032x}-imp_old{index}-public.db"
        path = backup_dir / name
        path.write_bytes(b"old backup")
        stamp = 1_700_000_000 + index * 3600
        os.utime(path, (stamp, stamp))
        names.append(name)
    return names


async def test_successful_write_keeps_only_the_newest_three_backups(tmp_path: Path) -> None:
    old = _seed_old_backups(tmp_path, 4)
    backup_dir = tmp_path / "imports" / "backups"
    # 早期版本的备份是 WAL 头，校验时留下了 -wal / -shm；删备份要连它们一起删
    (backup_dir / f"{old[0]}-wal").write_bytes(b"")
    (backup_dir / f"{old[0]}-shm").write_bytes(b"")
    # 留下的旧备份的 -wal 里可能还有没并进主文件的页，不能动
    (backup_dir / f"{old[3]}-wal").write_bytes(b"")
    # 不是导入备份的文件不碰
    (backup_dir / "notes.txt").write_text("keep me")
    pool, runtime, request, upload = await _small_import(tmp_path)

    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert _backups(tmp_path) == sorted([done.result.backup_name, old[2], old[3], f"{old[3]}-wal", "notes.txt"])
    await runtime.shutdown()


async def test_failed_import_does_not_delete_old_backups(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = _seed_old_backups(tmp_path, 4)

    async def _fail_apply(raw) -> None:  # noqa: ANN001
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(import_service, "_apply_import_work_tables", _fail_apply)
    pool, runtime, request, upload = await _small_import(tmp_path)

    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    assert runtime.jobs.get(job.job_id).status == "failed"
    assert (await pool.fetchone("SELECT COUNT(*) AS n FROM public.article"))["n"] == 0
    assert set(old) <= set(_backups(tmp_path))
    await runtime.shutdown()


async def test_backup_cleanup_failure_does_not_fail_the_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = _seed_old_backups(tmp_path, 4)
    real_unlink = Path.unlink

    def _unlink(self: Path, missing_ok: bool = False) -> None:
        # old[1] 比 old[0] 新，会先删；它删不掉时 old[0] 也要照删
        if self.name == old[1]:
            raise PermissionError("read-only")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", _unlink)
    pool, runtime, request, upload = await _small_import(tmp_path)

    preview = await _preview_via_job(request, upload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert done.result.insert_rows == 1
    # 删不掉的那份留着，其余照删
    assert _backups(tmp_path) == sorted([done.result.backup_name, old[1], old[2], old[3]])
    await runtime.shutdown()


# ---------------------------------------------------------------------------
# F. 读取阶段别把整份导出攒在内存里：真实 42 万行库预检峰值 2.9 GB（拿整行 JSON 当
#    「源内同一身份是否等价」的比较键，再把存活行的 staging 内容攒成列表），单容器里
#    能把整个进程挤出内存，GC 一次停顿 300-450 ms 也卡住同进程的接口。
# ---------------------------------------------------------------------------


def _legacy_csv(rows: int, *, title: str = "Title") -> bytes:
    lines = [b"website,title,tid,magnet,detail_url,sub_type"]
    for index in range(1, rows + 1):
        tid = 4_000_000 + index
        lines.append(
            f"sehuatang,{title} {index},{tid},magnet:?xt=urn:btih:{index:040x},https://www.sehuatang.org/forum.php?mod=viewthread&tid={tid},movie".encode()
        )
    return b"\n".join(lines) + b"\n"


async def test_preview_streams_rows_into_staging_while_reading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """预检要边读边写临时 staging，不先把存活行攒成列表再整批写。"""
    read_count = 0
    seen: dict[str, object] = {}
    real_reader = import_service.read_legacy_nsfw_csv
    real_create_staging = import_service.create_import_staging

    def _counting_reader(path, *, original_filename):  # noqa: ANN001
        result = real_reader(path, original_filename=original_filename)
        inner = result.rows

        def _rows():
            nonlocal read_count
            for row in inner:
                read_count += 1
                yield row

        result.rows = _rows()
        return result

    def _spy_create_staging(path, rows):  # noqa: ANN001
        seen["materialized"] = isinstance(rows, list)
        iterator = iter(rows)
        first = next(iterator, None)
        seen["read_before_first_staged"] = read_count
        return real_create_staging(path, _chain(first, iterator))

    def _chain(first, iterator):  # noqa: ANN001
        if first is not None:
            yield first
        yield from iterator

    monkeypatch.setattr(import_service, "read_legacy_nsfw_csv", _counting_reader)
    monkeypatch.setattr(import_service, "create_import_staging", _spy_create_staging)
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))

    preview = await _preview_via_job(request, UploadFile(filename="legacy.csv", file=BytesIO(_legacy_csv(5))))

    assert preview.insert_rows == 5
    assert seen == {"materialized": False, "read_before_first_staged": 1}
    await runtime.shutdown()


async def test_apply_builds_each_staging_row_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """apply 读取阶段只要计数（重复、冲突、来源分布），staging 内容在建临时库时才拼；
    原来读取阶段每行先拼一遍 JSON 再整批丢掉。"""
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    runtime = ImportRuntime(pool=pool, tmp_dir=tmp_path / "imports", max_bytes=1024 * 1024)
    await runtime.start()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_import=runtime)))
    preview = await _preview_via_job(request, UploadFile(filename="legacy.csv", file=BytesIO(_legacy_csv(5))))
    built = 0
    real_payload = import_service._staging_row_payload

    def _counting_payload(*args, **kwargs):  # noqa: ANN002, ANN003
        nonlocal built
        built += 1
        return real_payload(*args, **kwargs)

    monkeypatch.setattr(import_service, "_staging_row_payload", _counting_payload)
    job = await submit_apply_job(runtime, preview.import_id, confirm=True)
    await runtime.worker.join()

    done = runtime.jobs.get(job.job_id)
    assert done.status == "succeeded", done.error
    assert done.result.insert_rows == 5
    assert built == 5
    await runtime.shutdown()


async def test_reading_pass_keeps_a_digest_not_the_whole_row_per_identity(tmp_path: Path) -> None:
    """判断源文件里同一身份的两行是否等价，只需要留每行内容的摘要，不用留整行。
    每行 4 KB 标题、2000 行（约 8 MB 内容）读完，Python 侧峰值不该跟着内容涨。"""
    import tracemalloc

    csv_path = tmp_path / "legacy.csv"
    csv_path.write_bytes(_legacy_csv(2000, title="x" * 4000))
    session = SimpleNamespace(source_path=csv_path, file_type="csv", original_filename="legacy.csv")

    tracemalloc.start()
    try:
        preview, _warnings = import_service._read_and_pure_pass_for_apply(session)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert preview.valid_rows == 2000
    assert preview.duplicate_identity_rows == 0 and preview.blocked is False
    assert peak < 4 * 1024 * 1024, f"reading pass peaked at {peak / 1024 / 1024:.1f} MB for 8 MB of row content"
