from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import shutil
import sqlite3
import tempfile
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from core.logging import get_biz_logger
from services.crawler.import_job_models import ImportApplyResult, ImportJob
from services.crawler.import_mapper import build_import_identity, extra_meta_fields, normalize_legacy_row
from services.crawler.import_models import ImportIssue, ImportPreview, ImportValidationError, LegacyNsfwRow
from services.crawler.import_readers import read_legacy_nsfw_csv, read_legacy_nsfw_sqlite
from services.crawler.import_sql import (
    APPLY_IMPORT_INSERT_SQL,
    APPLY_IMPORT_INSERTED_MAP_SQL,
    APPLY_IMPORT_REST_SQL,
    CREATE_IMPORT_WORK_INDEXES_SQL,
    PREPARE_IMPORT_WORK_TABLES_SQL,
)

biz = get_biz_logger(__name__)


async def preview_legacy_rows(pool, rows: Iterable[LegacyNsfwRow]) -> ImportPreview:
    """预检统计。

    分两段，语义与旧逐行实现完全一致：
    1) 纯 Python 一次遍历（不查库）：normalize/identity、源文件内部稳定 identity 去重与
       不等价冲突、magnet 组、非法行、sources 分布。存活行落成 staging.db 一行。
    2) 批量 SQL（O(1) 次 DB 连接）：attach staging，复用 apply 同一套 import_sql
       (`PREPARE_IMPORT_WORK_TABLES_SQL`) 只读算出 insert/update/skip/stale 与库内 identity 冲突，
       不执行任何写入。取代旧的逐行 `_match_article_ids`（O(N) 连接，30 万行外推数百分钟）。
    """
    preview, staging_payloads = _preview_pure_pass(rows)
    if staging_payloads:
        await _classify_staging_into_preview(pool, preview, staging_payloads)
    return preview


def _preview_pure_pass(rows: Iterable[LegacyNsfwRow]) -> tuple[ImportPreview, list[dict[str, object]]]:
    """预检第一段：纯 Python 一次遍历，不查库。

    产出 preview 的 total/valid/invalid/sources/duplicate 计数与源文件内部冲突，
    以及存活行的 staging payload 列表。apply 的 reading 阶段只需这一段（blocked/
    source_rows/dup/sources/warnings），insert/update/skip/stale 由 commit 阶段的
    批量 SQL 重算，无需触发 preview 的 DB 分类，避免 apply 重复建 staging。"""
    preview = ImportPreview(import_id=str(uuid4()))
    source_identities: dict[tuple[object, ...], tuple[int, str]] = {}
    source_magnets: dict[tuple[str, str], int] = {}
    staging_payloads: list[dict[str, object]] = []
    for row in rows:
        preview.total_rows += 1
        try:
            normalized = normalize_legacy_row(row)
            identity = build_import_identity(row)
        except ImportValidationError as exc:
            preview.invalid_rows += 1
            preview.blocked = True
            details = dict(exc.details or {})
            details.setdefault("row_number", row.row_number)
            preview.errors.append(
                ImportIssue(
                    code=exc.code,
                    message=exc.message,
                    row_number=row.row_number,
                    details=details,
                )
            )
            continue
        preview.sources[normalized.source] = preview.sources.get(normalized.source, 0) + 1
        if identity.magnet_hash:
            magnet_key = (normalized.source, identity.magnet_hash)
            source_magnets[magnet_key] = source_magnets.get(magnet_key, 0) + 1
        identity_keys = _source_identity_keys(source=normalized.source, identity=identity)
        payload_key = _normalized_payload_key(normalized, identity)
        existing_identity_rows = [source_identities[key] for key in identity_keys if key in source_identities]
        if existing_identity_rows:
            if all(payload_key == first_payload_key for _, first_payload_key in existing_identity_rows):
                preview.duplicate_identity_rows += 1
                continue
            first_row_number = next(first_row for first_row, first_payload_key in existing_identity_rows if payload_key != first_payload_key)
            preview.conflict_rows += 1
            preview.blocked = True
            preview.errors.append(
                ImportIssue(
                    code="IMPORT_SOURCE_IDENTITY_CONFLICT",
                    message="source file contains conflicting rows for the same import identity",
                    row_number=row.row_number,
                    details={"row_number": row.row_number, "first_row_number": first_row_number},
                )
            )
            continue
        for identity_key in identity_keys:
            source_identities[identity_key] = (row.row_number, payload_key)
        staging_payloads.append(_staging_row_payload(row.row_number, normalized, identity))

    preview.source_rows = preview.total_rows
    preview.valid_rows = preview.total_rows - preview.invalid_rows
    preview.duplicate_source_magnet_groups = sum(1 for count in source_magnets.values() if count > 1)
    return preview, staging_payloads


async def _classify_staging_into_preview(pool, preview: ImportPreview, staging_payloads: list[dict[str, object]]) -> None:
    """把存活行落成临时 staging.db，只读跑批量分类 SQL，回填 preview 的
    insert/update/skip/stale 与库内 identity 冲突。全程 O(1) 次 DB 连接、不写库。"""
    staging_dir = Path(tempfile.mkdtemp(prefix="import-preview-"))
    staging_path = staging_dir / "preview-stage.db"
    try:
        # 建 staging.db 是同步 sqlite 批量写（存活行可达数十万），放线程池避免阻塞事件循环。
        await asyncio.to_thread(create_import_staging, staging_path, staging_payloads)
        stats = await _classify_staged_rows(pool, staging_path)
    finally:
        staging_path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            staging_dir.rmdir()
    conflicts = stats.get("conflicts") or []
    for conflict in conflicts:
        preview.conflict_rows += 1
        preview.blocked = True
        row_number = int(conflict.get("row_number") or 0)
        # GROUP_CONCAT 返回 "1,2" 字符串；还原成排序 int 列表，与旧逐行实现的 details 合同一致。
        matched = sorted(int(x) for x in str(conflict.get("matched_article_ids") or "").split(",") if x.strip())
        preview.errors.append(
            ImportIssue(
                code="IMPORT_IDENTITY_CONFLICT",
                message="import identity matched different articles",
                row_number=row_number,
                details={"row_number": row_number, "matched_article_ids": matched},
            )
        )
    preview.insert_rows += stats["insert_rows"]
    preview.update_rows += stats["update_rows"]
    preview.skip_rows += stats["skip_rows"]
    preview.stale_rows += stats["stale_rows"]
    preview.flags_missing_rows += stats["flags_missing_rows"]


async def _fetch_article_for_preview(pool, article_id: int) -> dict[str, object]:
    row = await pool.fetchone_optional("SELECT * FROM public.article WHERE id=$1", article_id)
    out = dict(row or {})
    meta = await pool.fetchone_optional("SELECT raw FROM public.article_meta WHERE article_id=$1", article_id)
    out["_raw"] = (meta or {}).get("raw") if meta else "{}"
    return out


def _classify_existing_article(existing: dict[str, object], incoming, identity) -> str:
    incoming_version = _parse_version(incoming.update_time) or _parse_version(incoming.create_time)
    existing_version = _parse_version(existing.get("updated_at"))
    fill_fields = ("publish_date", "magnet_hash", "preview_images", "detail_url", "size", "section", "category", "sub_type", "number")
    update_fields = ("title", "magnet", "publish_date", "magnet_hash", "preview_images", "size", "section", "category", "sub_type", "number")
    has_fill_update = any(_is_empty(existing.get(field)) and not _is_empty(_incoming_value(incoming, identity, field)) for field in fill_fields)
    if has_fill_update:
        return "update"
    if _raw_merge_changes(existing.get("_raw"), incoming.extra):
        return "update"
    is_older = incoming_version is not None and existing_version is not None and incoming_version < existing_version
    has_nonempty_change = any(_would_change_nonempty(existing.get(field), _incoming_value(incoming, identity, field)) for field in update_fields)
    if is_older and has_nonempty_change:
        return "stale"
    if has_nonempty_change:
        return "update"
    return "skip"


def _incoming_value(incoming, identity, field: str) -> object:
    if field == "magnet_hash":
        return identity.magnet_hash
    if field == "detail_url":
        return incoming.detail_url
    return getattr(incoming, field)


def _would_change_nonempty(existing_value: object, incoming_value: object) -> bool:
    if _is_empty(existing_value) or _is_empty(incoming_value):
        return False
    return _normalize_scalar(existing_value) != _normalize_scalar(incoming_value)


def _is_empty(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, list):
        return len(value) == 0
    if isinstance(value, str):
        return value.strip() == "" or value.strip() == "[]"
    return False


def _normalize_scalar(value: object) -> str:
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("[") or text.startswith("{"):
            try:
                return json.dumps(json.loads(text), ensure_ascii=False, sort_keys=True, default=str)
            except json.JSONDecodeError:
                return text
        return text
    return str(value).strip()


def _parse_version(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        try:
            return datetime.fromisoformat(text.replace(" ", "T", 1))
        except ValueError:
            return None


def _source_identity_key(*, source: str, identity) -> tuple[object, ...]:
    if identity.identity_canonical_detail_url:
        return ("canonical", identity.identity_canonical_detail_url)
    if identity.stored_detail_url:
        return ("stored", identity.stored_detail_url)
    return ("source_tid", source, tuple(identity.source_tid_candidates))


def _source_identity_keys(*, source: str, identity) -> list[tuple[object, ...]]:
    keys: list[tuple[object, ...]] = []
    if identity.identity_canonical_detail_url:
        keys.append(("canonical", identity.identity_canonical_detail_url))
    if identity.stored_detail_url:
        keys.append(("stored", identity.stored_detail_url))
    for tid in identity.source_tid_candidates:
        keys.append(("source_tid", source, tid))
    if not keys:
        keys.append(_source_identity_key(source=source, identity=identity))
    return keys


def _normalized_payload_key(row, identity) -> str:
    return json.dumps(
        {
            "source": row.source,
            "tid": row.tid,
            "number": row.number,
            "title": row.title,
            "publish_date": row.publish_date,
            "magnet": row.magnet,
            "preview_images": row.preview_images,
            "detail_url": row.detail_url,
            "size": row.size,
            "section": row.section,
            "category": row.category,
            "create_time": row.create_time,
            "update_time": row.update_time,
            "sub_type": row.sub_type,
            "emby": row.emby,
            "extra": row.extra,
            "identity_canonical_detail_url": identity.identity_canonical_detail_url,
            "stored_detail_url": identity.stored_detail_url,
            "source_tid_candidates": identity.source_tid_candidates,
            "magnet_hash": identity.magnet_hash,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


async def submit_preview_upload(request, upload_file) -> ImportJob:
    """快速上传路径：校验 + 落盘 + 建 uploaded session + 入队 preview job，立即返回 queued job。

    不在此同步跑分类（30-40s），分类交给 worker 的 run_preview_job（边跑边推进 reading 进度）。
    取代旧的 create_preview_session（上传即同步分类，导致前端卡在 100%）。"""
    runtime = getattr(getattr(request, "app", None).state, "crawler_import", None) if getattr(request, "app", None) else None
    if runtime is None:
        raise ImportValidationError("IMPORT_RUNTIME_NOT_READY", "crawler import runtime is not ready")
    if getattr(runtime, "pool", None) is None:
        raise ImportValidationError("IMPORT_RUNTIME_NOT_READY", "crawler import runtime pool is not ready")
    tmp_dir = getattr(runtime, "tmp_dir", None)
    if tmp_dir is None:
        public_db_path = str(getattr(runtime.pool, "public_db_path", "") or "")
        tmp_dir = Path(public_db_path).parent / "imports" if public_db_path else Path(".tmp/crawler-import")
        runtime.tmp_dir = tmp_dir
    tmp_dir = Path(tmp_dir)
    original_filename = Path(str(getattr(upload_file, "filename", "") or "upload")).name
    suffix = Path(original_filename).suffix.lower()
    file_type = _file_type_from_suffix(suffix)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    _ensure_import_disk_space(runtime, tmp_dir, upload_bytes=int(getattr(runtime, "max_bytes", 1024 * 1024 * 1024)))

    import_id = f"imp_{uuid4().hex}"
    source_path = tmp_dir / f"{import_id}{suffix}"
    size, sha256 = await _write_upload_file(upload_file, source_path, max_bytes=int(getattr(runtime, "max_bytes", 1024 * 1024 * 1024)))
    try:
        runtime.sessions.create_preview(
            import_id=import_id,
            total_rows=None,
            source_path=source_path,
            original_filename=original_filename,
            file_type=file_type,
            file_size=size,
            file_sha256=sha256,
            expires_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            status="uploaded",
        )
        return await runtime.submit_preview_job(import_id)
    except (ImportValidationError, OSError, sqlite3.Error):
        source_path.unlink(missing_ok=True)
        raise


async def run_preview_job(runtime, job_id: str) -> ImportPreview:
    """worker 侧 preview 分类：读 session 源文件 → 跑批量分类 → 存统计到 job.preview。

    分类逻辑与旧 create_preview_session 一致，只是搬进后台 job，边跑边推进 reading 进度。
    分类完成后回填 session 的 total_rows/blocked/errors，供后续 apply 门禁判定。"""
    job = runtime.jobs.get(job_id)
    session = runtime.sessions.get(job.import_id)
    if session.source_path is None:
        raise ImportValidationError("IMPORT_SESSION_NOT_READY", "import session has no source file")
    # reading / analyzing 都是一整块重活，中途不推进行数；total_rows=None 让前端走不确定态，
    # 不报 0/N（停在 0% 十几秒）也不报 N/N（还要分析几十秒就显示 100%）。
    await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=0, total_rows=None)
    # reading：读源文件 + 纯 Python 一次遍历（normalize/identity/源内冲突/非法行），产出存活行 staging payload。
    # 读文件 + 41万行遍历是纯同步 CPU/IO（实测 15s+），必须放线程池，否则整段焊死事件循环、拖垮轮询。
    read_result, preview, staging_payloads = await asyncio.to_thread(_read_and_pure_pass, session)
    # analyzing：attach staging + 一条批量 JOIN 只读分类，回填 insert/update/skip/stale 与库内 identity 冲突。
    if staging_payloads:
        await runtime.jobs.mark_running(job_id, phase="analyzing", progress_rows=0, total_rows=None)
        await _classify_staging_into_preview(runtime.pool, preview, staging_payloads)
    preview.import_id = job.import_id
    preview.file_name = session.original_filename
    preview.file_type = session.file_type
    preview.file_size = session.file_size
    preview.file_sha256 = session.file_sha256
    preview.expires_at = session.expires_at.isoformat() if session.expires_at else ""
    preview.warnings.extend(read_result.warnings)
    preview.current_article_rows = await _count_current_articles(runtime.pool)
    return preview


async def submit_apply_job(runtime, import_id: str, *, confirm: bool) -> ImportJob:
    if runtime is None:
        raise ImportValidationError("IMPORT_RUNTIME_NOT_READY", "crawler import runtime is not ready")
    return await runtime.submit_apply_job(import_id, confirm=confirm)


async def get_import_job(runtime, job_id: str) -> ImportJob:
    if runtime is None:
        raise ImportValidationError("IMPORT_RUNTIME_NOT_READY", "crawler import runtime is not ready")
    return runtime.jobs.get(job_id)


async def get_active_import_job(runtime) -> ImportJob | None:
    """Return the newest queued/running import job for UI rehydration."""
    if runtime is None:
        return None
    return runtime.jobs.get_active()


async def run_import_job(runtime, job_id: str) -> ImportApplyResult:
    job = runtime.jobs.get(job_id)
    session = runtime.sessions.get(job.import_id)
    await _ensure_public_import_schema(runtime.pool)
    # reading（含其后重建 staging）中途不推进行数，与 backup / committing 一样不报行数
    await runtime.jobs.mark_running(job_id, phase="reading", progress_rows=0, total_rows=None)
    # reading 阶段只需纯 Python 段（blocked/source_rows/dup/sources）；insert/update/skip/stale
    # 由 _commit_staged_rows 在写事务内重算，无需触发 preview 的只读 DB 分类，
    # 避免 apply 重复建 staging。库内 identity 冲突由 commit 阶段的 _fetch_import_identity_conflicts 兜底。
    # reading（读源文件 + 纯 Python 遍历）在真实 40 万行库上实测阻塞事件循环 ~16s，挪到线程里跑，
    # 让 committing 期间的 jobStatus 轮询与其它 HTTP 请求不被饿死（asyncio.to_thread 让出事件循环）。
    preview, read_warnings = await asyncio.to_thread(_read_and_pure_pass_for_apply, session)
    if preview.blocked:
        raise ImportValidationError("IMPORT_PREVIEW_BLOCKED", "import preview has blocking errors")
    source_rows = preview.source_rows
    staging_path = Path(runtime.tmp_dir or Path(runtime.pool.public_db_path).parent / "imports") / f"{job.import_id}-stage.db"
    # staging（重读源文件 + 41 万条 INSERT 建临时库）实测阻塞事件循环 ~24s，同样挪到线程。
    await asyncio.to_thread(_build_apply_staging_file, session, staging_path)
    runtime.sessions.mark_staging(job.import_id, staging_path)

    # backup / committing 是单条长操作，无逐行进度可报。total_rows=None 让前端进度条走
    # 不确定态动画（而非谎报卡在 100%）。曾尝试单事务内分批推进真百分比，但在真实 40 万行库
    # 上会劣化成 O(N²)（每批重扫全量 import_work + 增长的 article 表，全程占写锁数小时），已回退。
    # 要不要写只有写事务里算得准，所以备份放进写事务、确定要写之后再做：重新导入同一份导出
    # （41 万行全是跳过）就不再整库备份。代价是真要写时写锁多占一次备份的时间（50 万行库约 3 秒）。
    backup: dict[str, str] = {}

    async def _backup_before_write() -> None:
        await runtime.jobs.mark_running(job_id, phase="backup", progress_rows=0, total_rows=None)
        try:
            # 整库 backup + integrity_check 是同步重活（50 万行库实测卡事件循环 4 秒），放线程里跑
            backup["id"], backup["name"] = await asyncio.to_thread(_backup_public_db, runtime, import_id=job.import_id)
        except ImportValidationError:
            raise
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            raise ImportValidationError(
                "IMPORT_BACKUP_FAILED",
                "import backup failed",
                details={"import_id": job.import_id},
            ) from exc
        await runtime.jobs.mark_running(job_id, phase="committing", progress_rows=0, total_rows=None)

    # 写事务里先算出要写什么（42 万行库约 18 秒），这段报「分析」，不再挂着「读取」
    await runtime.jobs.mark_running(job_id, phase="analyzing", progress_rows=0, total_rows=None)
    stats = await _commit_staged_rows(runtime.pool, staging_path, before_write=_backup_before_write)
    backup_id, backup_name = backup.get("id", ""), backup.get("name", "")
    return ImportApplyResult(
        applied=True,
        import_id=job.import_id,
        source_rows=source_rows,
        insert_rows=stats["insert_rows"],
        update_rows=stats["update_rows"],
        skip_rows=stats["skip_rows"],
        stale_rows=stats["stale_rows"],
        conflict_rows=0,
        invalid_rows=0,
        duplicate_identity_rows=preview.duplicate_identity_rows,
        backup_id=backup_id,
        backup_name=backup_name,
        sources=preview.sources,
        warnings=[*read_warnings, *preview.warnings],
    )


async def _ensure_public_import_schema(pool) -> None:
    required = {"article", "article_meta", "article_flags", "article_fts"}
    async with pool.pool.acquire() as conn:
        cur = await conn._raw.execute("SELECT name FROM public.sqlite_master WHERE name IN ('article', 'article_meta', 'article_flags', 'article_fts')")
        existing = {str(row["name"]) for row in await cur.fetchall()}
    missing = sorted(required - existing)
    if missing:
        raise ImportValidationError("IMPORT_SCHEMA_MISMATCH", "public import schema mismatch", details={"missing_tables": missing})


def create_import_staging(path: str | Path, rows: Iterable[dict[str, object]]) -> None:
    staging_path = Path(path)
    staging_path.unlink(missing_ok=True)
    staging_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(staging_path)
    try:
        conn.executescript(
            """
            PRAGMA foreign_keys=ON;
                CREATE TABLE rows (
                  row_number INTEGER PRIMARY KEY,
                  source TEXT NOT NULL,
                  legacy_tid INTEGER,
                  identity_key TEXT NOT NULL,
                  identity_canonical_detail_url TEXT,
                  stored_detail_url TEXT,
                  magnet_hash TEXT,
                  incoming_version TEXT,
                  normalized_body_json TEXT NOT NULL DEFAULT '{}',
                  meta_raw_json TEXT NOT NULL DEFAULT '{}',
                  payload_fingerprint TEXT NOT NULL DEFAULT '',
                  is_valid INTEGER NOT NULL DEFAULT 1,
                  issue_code TEXT,
                  payload_json TEXT NOT NULL
                );
            CREATE TABLE row_tid_candidates (
              row_number INTEGER NOT NULL REFERENCES rows(row_number) ON DELETE CASCADE,
              source TEXT NOT NULL,
              tid_candidate INTEGER NOT NULL,
              PRIMARY KEY (row_number, source, tid_candidate)
            );
            CREATE TABLE row_issues (
              row_number INTEGER NOT NULL,
              code TEXT NOT NULL,
              message TEXT NOT NULL,
              details_json TEXT NOT NULL DEFAULT '{}'
            );
                CREATE INDEX idx_rows_source_identity
                  ON rows(source, identity_canonical_detail_url, stored_detail_url);
                CREATE INDEX idx_stage_canonical_url
                  ON rows(identity_canonical_detail_url)
                  WHERE identity_canonical_detail_url IS NOT NULL AND identity_canonical_detail_url <> '';
                CREATE INDEX idx_stage_stored_url
                  ON rows(stored_detail_url)
                  WHERE stored_detail_url IS NOT NULL AND stored_detail_url <> '';
                CREATE INDEX idx_stage_tid
                  ON row_tid_candidates(source, tid_candidate);
                CREATE INDEX idx_stage_valid
                  ON rows(is_valid);
                CREATE INDEX idx_stage_payload
                  ON rows(payload_fingerprint);
                CREATE INDEX idx_row_issues_code
                  ON row_issues(code, row_number);
            """
        )
        for row in rows:
            row_number = int(row.get("row_number") or 0)
            payload_json = str(row.get("payload_json") or "{}")
            payload = _loads_raw(payload_json)
            incoming_version = payload.get("update_time") or payload.get("create_time")
            meta_raw = payload.get("extra_raw") if isinstance(payload.get("extra_raw"), dict) else {}
            conn.execute(
                """
                INSERT INTO rows (
                  row_number, source, legacy_tid, identity_canonical_detail_url,
                  stored_detail_url, magnet_hash, incoming_version,
                  normalized_body_json, meta_raw_json, payload_fingerprint,
                  is_valid, issue_code, identity_key, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_number,
                    str(row.get("source") or ""),
                    payload.get("tid"),
                    row.get("identity_canonical_detail_url"),
                    row.get("stored_detail_url"),
                    payload.get("magnet_hash"),
                    incoming_version,
                    payload_json,
                    json.dumps(meta_raw, ensure_ascii=False, sort_keys=True),
                    hashlib.sha256(payload_json.encode("utf-8")).hexdigest(),
                    1,
                    None,
                    str(row.get("identity_key") or ""),
                    payload_json,
                ),
            )
            for tid in row.get("source_tid_candidates") or []:
                conn.execute(
                    "INSERT INTO row_tid_candidates (row_number, source, tid_candidate) VALUES (?, ?, ?)",
                    (row_number, str(row.get("source") or ""), int(tid)),
                )
        conn.commit()
    except BaseException:
        conn.rollback()
        staging_path.unlink(missing_ok=True)
        raise
    finally:
        conn.close()


def _staging_rows(rows: Iterable[LegacyNsfwRow]) -> Iterable[dict[str, object]]:
    for row in rows:
        normalized = normalize_legacy_row(row)
        identity = build_import_identity(row)
        yield _staging_row_payload(row.row_number, normalized, identity)


def _staging_row_payload(row_number: int, normalized, identity) -> dict[str, object]:
    """把已规范化的行 + identity 落成 staging.db 一行的 payload。

    抽出单行构造，供 apply(_staging_rows) 与 preview(纯 Python 存活行) 共用，
    避免 preview 为了建 staging 再 normalize/identity 一遍。"""
    return {
        "row_number": row_number,
        "source": normalized.source,
        "identity_key": _json_semantic_key(_source_identity_key(source=normalized.source, identity=identity)),
        "identity_canonical_detail_url": identity.identity_canonical_detail_url,
        "stored_detail_url": identity.stored_detail_url,
        "source_tid_candidates": identity.source_tid_candidates,
        "payload_json": json.dumps(
            {
                "tid": normalized.tid,
                "source": normalized.source,
                "number": normalized.number,
                "title": normalized.title,
                "publish_date": normalized.publish_date,
                "magnet": normalized.magnet,
                "detail_url": normalized.detail_url,
                "magnet_hash": identity.magnet_hash,
                "preview_images": normalized.preview_images,
                "size": normalized.size,
                "section": normalized.section,
                "category": normalized.category,
                "sub_type": normalized.sub_type,
                "create_time": normalized.create_time,
                "update_time": normalized.update_time,
                "emby": normalized.emby,
                "extra_raw": _extra_raw(normalized),
                "insert_raw": _insert_raw_payload(identity, normalized),
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
    }


async def _commit_staged_rows(pool, staging_path: str | Path, *, before_write: Callable[[], Awaitable[None]] | None = None) -> dict[str, int]:
    """在一个写事务里算出要写什么再写。新增、更新、缺标记都是 0 时回滚、不调 before_write；
    否则先 await before_write（备份）再写。WAL 下另开连接读到的仍是导入前的库。"""
    staging = Path(staging_path)
    insert_rows = 0
    update_rows = 0
    skip_rows = 0
    stale_rows = 0
    async with pool.pool.acquire() as conn:
        raw = conn._raw
        if getattr(raw, "in_transaction", False):
            await raw.commit()
        await raw.execute("ATTACH DATABASE ? AS import_stage", (str(staging),))
        try:
            await raw.execute("BEGIN IMMEDIATE")
            try:
                await _prepare_import_work_tables(raw)
                conflicts = await _fetch_import_identity_conflicts(raw)
                if conflicts:
                    raise ImportValidationError(
                        "IMPORT_IDENTITY_CONFLICT",
                        "import identity matched different articles",
                        details={"conflicts": conflicts},
                    )
                stat_row = await (await raw.execute("SELECT insert_rows, update_rows, skip_rows, stale_rows FROM temp.import_stats")).fetchone()
                insert_rows = int(stat_row["insert_rows"] or 0)
                update_rows = int(stat_row["update_rows"] or 0)
                skip_rows = int(stat_row["skip_rows"] or 0)
                stale_rows = int(stat_row["stale_rows"] or 0)
                # 新增 / 更新不为 0 时一定要写，不必再查缺标记
                written = bool(insert_rows or update_rows) or await _count_missing_flags(raw) > 0
                if written:
                    if before_write is not None:
                        await before_write()
                    await _apply_import_work_tables(raw)
            except BaseException:
                await raw.rollback()
                raise
            else:
                if written:
                    await raw.commit()
                else:
                    await raw.rollback()
        finally:
            try:
                await raw.execute("DETACH DATABASE import_stage")
            except sqlite3.Error as exc:
                biz.warn_once("⚠️ 导入 staging 连接清理失败：事务结果已确定，建议：检查 SQLite 连接状态与导入临时库文件。", exc=exc)
    return {"insert_rows": insert_rows, "update_rows": update_rows, "skip_rows": skip_rows, "stale_rows": stale_rows}


async def _classify_staged_rows(pool, staging_path: str | Path) -> dict[str, object]:
    """只读跑 staging 分类：复用 apply 的批量 JOIN SQL 算 insert/update/skip/stale 与 DB identity 冲突。

    与 _commit_staged_rows 共用 import_sql.py 单一事实源，但不执行 apply 写 SQL、不 commit，
    确保 preview 只读、不持写锁、不改业务表。preview 的 O(N) 逐行匹配根治点。"""
    staging = Path(staging_path)
    async with pool.pool.acquire() as conn:
        raw = conn._raw
        if getattr(raw, "in_transaction", False):
            await raw.commit()
        # 只读分类也放进显式事务：跑完 rollback 重置语句/事务状态，DETACH 才不会撞
        # "database is locked"（_commit_staged_rows 靠结尾 commit 达到同样效果）。
        await raw.execute("ATTACH DATABASE ? AS import_stage", (str(staging),))
        try:
            await raw.execute("BEGIN")
            try:
                await _prepare_import_work_tables(raw)
                conflicts = await _fetch_import_identity_conflicts(raw)
                stat_row = await (await raw.execute("SELECT insert_rows, update_rows, skip_rows, stale_rows FROM temp.import_stats")).fetchone()
                stats = {
                    "insert_rows": int((stat_row["insert_rows"] if stat_row else 0) or 0),
                    "update_rows": int((stat_row["update_rows"] if stat_row else 0) or 0),
                    "skip_rows": int((stat_row["skip_rows"] if stat_row else 0) or 0),
                    "stale_rows": int((stat_row["stale_rows"] if stat_row else 0) or 0),
                    "flags_missing_rows": await _count_missing_flags(raw),
                    "conflicts": conflicts,
                }
            finally:
                await raw.rollback()
            return stats
        finally:
            try:
                await raw.execute("DETACH DATABASE import_stage")
            except sqlite3.Error as exc:
                biz.warn_once("⚠️ 导入 staging 连接清理失败：预检结果已确定，建议：检查 SQLite 连接状态与导入临时库文件。", exc=exc)


async def _prepare_import_work_tables(raw) -> None:
    await raw.create_function("_empty", 1, _sqlite_is_empty)
    await raw.create_function("_json_patch_changes", 2, _sqlite_json_patch_changes)
    await raw.create_function("_nonempty_differs", 2, _sqlite_nonempty_differs)
    await _execute_sql_script(raw, PREPARE_IMPORT_WORK_TABLES_SQL)


async def _count_missing_flags(raw) -> int:
    """匹配到库里文章、但那篇文章没有 article_flags 行的导入行数（写入时 INSERT OR IGNORE 会补上）。"""
    row = await (
        await raw.execute(
            """
            SELECT COUNT(*) AS n
            FROM import_work w
            WHERE w.match_count = 1
              AND NOT EXISTS (SELECT 1 FROM public.article_flags f WHERE f.article_id = w.target_article_id)
            """
        )
    ).fetchone()
    return int(row["n"] or 0)


async def _fetch_import_identity_conflicts(raw) -> list[dict[str, object]]:
    cur = await raw.execute(
        """
        SELECT row_number, GROUP_CONCAT(article_id) AS matched_article_ids
        FROM import_matches
        GROUP BY row_number
        HAVING COUNT(*) > 1
        """
    )
    rows = await cur.fetchall()
    return [{"row_number": int(row["row_number"]), "matched_article_ids": str(row["matched_article_ids"] or "")} for row in rows or []]


async def _apply_import_work_tables(raw) -> None:
    await _execute_sql_script(raw, APPLY_IMPORT_INSERT_SQL)
    # 给 import_work 建临时索引后再算 inserted_map / REST：inserted_map 双通道 JOIN 与 REST 里
    # UPDATE 的 target_article_id 相关子查询都靠这些索引避免 O(N²) 全表扫描。
    await _execute_sql_script(raw, CREATE_IMPORT_WORK_INDEXES_SQL)
    await _execute_sql_script(raw, APPLY_IMPORT_INSERTED_MAP_SQL)
    await _before_commit_meta_sql(raw)
    await _execute_sql_script(raw, APPLY_IMPORT_REST_SQL)


async def _before_commit_meta_sql(raw) -> None:
    _ = raw


async def _execute_sql_script(raw, script: str) -> None:
    for statement in script.split(";"):
        sql = statement.strip()
        if sql:
            await raw.execute(sql)


async def _match_article_ids(pool, *, source: str, identity) -> list[int]:
    ids: list[int] = []
    if identity.identity_canonical_detail_url:
        await _append_detail_url_match(pool, ids, identity.identity_canonical_detail_url)
    if identity.stored_detail_url and identity.stored_detail_url != identity.identity_canonical_detail_url:
        await _append_detail_url_match(pool, ids, identity.stored_detail_url)
    for tid in identity.source_tid_candidates:
        row = await pool.fetchone_optional(
            "SELECT id FROM public.article WHERE source=$1 AND tid=$2 LIMIT 1",
            source,
            tid,
        )
        if row:
            _append_id(ids, int(row["id"]))
    return sorted(ids)


async def _append_detail_url_match(pool, ids: list[int], detail_url: str) -> None:
    row = await pool.fetchone_optional("SELECT id FROM public.article WHERE detail_url=$1 LIMIT 1", detail_url)
    if row:
        _append_id(ids, int(row["id"]))


def _append_id(ids: list[int], article_id: int) -> None:
    if article_id not in ids:
        ids.append(article_id)


def _read_session_result(session):
    if session.source_path is None:
        raise ImportValidationError("IMPORT_SESSION_NOT_READY", "import session has no source file")
    if session.file_type == "csv":
        return read_legacy_nsfw_csv(session.source_path, original_filename=session.original_filename)
    if session.file_type == "sqlite":
        return read_legacy_nsfw_sqlite(session.source_path, original_filename=session.original_filename)
    raise ImportValidationError("INVALID_IMPORT_FILE", "unsupported import session file type", details={"file_type": session.file_type})


def _read_session_rows(session) -> Iterable[LegacyNsfwRow]:
    return _read_session_result(session).rows


def _read_and_pure_pass(session):
    """preview 侧的同步重活：读源文件 + 纯 Python 一次遍历。整段在线程里跑（见 run_preview_job）。

    返回 (read_result, preview, staging_payloads)：read_result 供 warnings 回填，
    preview/staging_payloads 供后续 analyzing 分类。生成器一次消费到底，线程内完成。"""
    read_result = _read_session_result(session)
    preview, staging_payloads = _preview_pure_pass(read_result.rows)
    return read_result, preview, staging_payloads


def _read_and_pure_pass_for_apply(session):
    """apply 侧的同步重活：读源文件 + 纯 Python 一次遍历，返回 (preview, warnings)。

    apply 只需 preview 的 blocked/source_rows/dup/sources 与 read 警告，不需要 staging_payloads
    （staging 由 _build_apply_staging_file 另行重读源文件构建）。整段在线程里跑（见 run_import_job）。"""
    read_result = _read_session_result(session)
    preview, _ = _preview_pure_pass(read_result.rows)
    return preview, list(read_result.warnings)


def _build_apply_staging_file(session, staging_path) -> None:
    """apply 侧的同步重活：重读源文件 + 41 万条 INSERT 建 staging 临时库。整段在线程里跑。"""
    create_import_staging(staging_path, _staging_rows(_read_session_rows(session)))


def _backup_public_db(runtime, *, import_id: str) -> tuple[str, str]:
    public_db_path = Path(str(getattr(runtime.pool, "public_db_path", "") or ""))
    if not public_db_path:
        raise ImportValidationError("IMPORT_BACKUP_INVALID", "public database path is not configured")
    backup_id = f"backup_{uuid4().hex}"
    backup_name = f"{backup_id}-{import_id}-public.db"
    backup_dir = Path(runtime.tmp_dir or public_db_path.parent / "imports") / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / backup_name
    source = sqlite3.connect(f"{public_db_path.resolve().as_uri()}?mode=ro", uri=True)
    dest = sqlite3.connect(backup_path)
    try:
        source.backup(dest)
        # 线上库是 WAL，备份会带上 WAL 头；改回 rollback 日志，备份就是单个自洽的文件，
        # 之后只读校验也不会在 backups/ 里留下 -wal / -shm
        dest.execute("PRAGMA journal_mode=DELETE")
    finally:
        dest.close()
        source.close()
    _validate_backup_file(backup_path)
    return backup_id, backup_name


def _validate_backup_file(path: Path) -> None:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise ImportValidationError("IMPORT_BACKUP_INVALID", "backup integrity check failed")
            fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk_rows:
                raise ImportValidationError("IMPORT_BACKUP_INVALID", "backup foreign key check failed")
            conn.execute("SELECT COUNT(*) FROM article").fetchone()
        except ImportValidationError:
            raise
        except sqlite3.DatabaseError as exc:
            raise ImportValidationError("IMPORT_BACKUP_INVALID", "backup validation failed") from exc
    finally:
        conn.close()


async def _commit_rows(pool, rows: list[LegacyNsfwRow]) -> dict[str, int]:
    insert_rows = 0
    update_rows = 0
    skip_rows = 0
    stale_rows = 0
    async with pool.pool.acquire() as conn:
        raw = conn._raw
        if getattr(raw, "in_transaction", False):
            await raw.commit()
        await raw.execute("BEGIN IMMEDIATE")
        try:
            for row in rows:
                normalized = normalize_legacy_row(row)
                identity = build_import_identity(row)
                matched_ids = await _match_article_ids_raw(raw, source=normalized.source, identity=identity)
                if matched_ids:
                    existing = await _fetch_article_raw(raw, matched_ids[0])
                    classification = _classify_existing_article(existing, normalized)
                    await _ensure_article_flags_raw(raw, article_id=matched_ids[0], row=normalized)
                    if classification == "update":
                        changed = await _update_article_fill_raw(raw, article_id=matched_ids[0], row=normalized)
                        raw_changed = await _merge_article_meta_raw(raw, article_id=matched_ids[0], row=normalized)
                        any_changed = changed or raw_changed
                        update_rows += 1 if any_changed else 0
                        skip_rows += 0 if any_changed else 1
                    elif classification == "stale":
                        stale_rows += 1
                    else:
                        skip_rows += 1
                    continue
                article_id = await _insert_article_raw(raw, normalized, identity)
                await _insert_article_meta_raw(raw, article_id, normalized, identity)
                await _insert_article_flags_raw(raw, article_id, normalized)
                insert_rows += 1
        except BaseException:
            await raw.rollback()
            raise
        else:
            await raw.commit()
    return {"insert_rows": insert_rows, "update_rows": update_rows, "skip_rows": skip_rows, "stale_rows": stale_rows}


async def _fetch_article_raw(raw, article_id: int) -> dict[str, object]:
    cur = await raw.execute("SELECT * FROM public.article WHERE id=? LIMIT 1", (article_id,))
    row = await cur.fetchone()
    return dict(row or {})


async def _update_article_fill_raw(raw, *, article_id: int, row) -> bool:
    assignments: list[str] = []
    values: list[object] = []
    for field in ("publish_date", "size", "section", "category", "sub_type", "number"):
        incoming = getattr(row, field)
        if _is_empty(incoming):
            continue
        assignments.append(f"{field} = COALESCE(NULLIF({field}, ''), ?)")
        values.append(incoming)
    if row.preview_images:
        assignments.append("preview_images = CASE WHEN preview_images IS NULL OR preview_images = '' OR preview_images = '[]' THEN ? ELSE preview_images END")
        values.append(json.dumps(row.preview_images, ensure_ascii=False))
    if not assignments:
        return False
    assignments.append("updated_at = CURRENT_TIMESTAMP")
    values.append(article_id)
    await raw.execute(f"UPDATE public.article SET {', '.join(assignments)} WHERE id = ?", tuple(values))
    return True


async def _match_article_ids_raw(raw, *, source: str, identity) -> list[int]:
    ids: list[int] = []
    for detail_url in (identity.identity_canonical_detail_url, identity.stored_detail_url):
        if not detail_url:
            continue
        cur = await raw.execute("SELECT id FROM public.article WHERE detail_url=? LIMIT 1", (detail_url,))
        found = await cur.fetchone()
        if found is not None:
            _append_id(ids, int(found["id"]))
    for tid in identity.source_tid_candidates:
        cur = await raw.execute("SELECT id FROM public.article WHERE source=? AND tid=? LIMIT 1", (source, tid))
        found = await cur.fetchone()
        if found is not None:
            _append_id(ids, int(found["id"]))
    if len(ids) > 1:
        raise ImportValidationError("IMPORT_IDENTITY_CONFLICT", "import identity matched different articles")
    return ids


async def _insert_article_raw(raw, row, identity) -> int:
    detail_url = identity.stored_detail_url or identity.identity_canonical_detail_url
    cur = await raw.execute(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, first_seen_at,
          last_seen_at, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP),
                COALESCE(?, CURRENT_TIMESTAMP), COALESCE(?, CURRENT_TIMESTAMP),
                COALESCE(?, CURRENT_TIMESTAMP))
        """,
        (
            row.tid,
            row.source,
            row.title or "",
            row.publish_date,
            row.magnet or "",
            identity.magnet_hash,
            json.dumps(row.preview_images, ensure_ascii=False),
            detail_url,
            row.size,
            row.section,
            row.category,
            row.sub_type,
            row.number,
            row.create_time,
            row.update_time or row.create_time,
            row.create_time,
            row.update_time or row.create_time,
        ),
    )
    return int(cur.lastrowid)


async def _insert_article_meta_raw(raw, article_id: int, row, identity) -> None:
    raw_payload = {
        "article_identity": {
            "canonical_detail_url": identity.identity_canonical_detail_url,
            "legacy_detail_url": identity.stored_detail_url,
            "source_tid_candidates": identity.source_tid_candidates,
        }
    }
    raw_payload.update(_extra_raw(row))
    await raw.execute(
        "INSERT INTO public.article_meta (article_id, raw, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
        (article_id, json.dumps(raw_payload, ensure_ascii=False, sort_keys=True)),
    )


async def _merge_article_meta_raw(raw, *, article_id: int, row) -> bool:
    patch = _extra_raw(row)
    if not patch:
        return False
    cur = await raw.execute("SELECT raw FROM public.article_meta WHERE article_id=? LIMIT 1", (article_id,))
    found = await cur.fetchone()
    current = _loads_raw(found["raw"] if found is not None else "{}")
    merged = dict(current)
    merged.update(patch)
    if _json_semantic_key(merged) == _json_semantic_key(current):
        return False
    if found is None:
        await raw.execute(
            "INSERT INTO public.article_meta (article_id, raw, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
            (article_id, json.dumps(merged, ensure_ascii=False, sort_keys=True)),
        )
    else:
        await raw.execute(
            "UPDATE public.article_meta SET raw=?, updated_at=CURRENT_TIMESTAMP WHERE article_id=?",
            (json.dumps(merged, ensure_ascii=False, sort_keys=True), article_id),
        )
    return True


def _extra_raw(row) -> dict[str, object]:
    return extra_meta_fields(row)


def _insert_raw_payload(identity, row) -> dict[str, object]:
    raw_payload = {
        "article_identity": {
            "canonical_detail_url": identity.identity_canonical_detail_url,
            "legacy_detail_url": identity.stored_detail_url,
            "source_tid_candidates": identity.source_tid_candidates,
        }
    }
    raw_payload.update(_extra_raw(row))
    return raw_payload


def _sqlite_is_empty(value: object) -> int:
    return 1 if _is_empty(value) else 0


def _sqlite_nonempty_differs(existing: object, incoming: object) -> int:
    """SQL 里判「两边都有值且内容不同」，规则和逐行路径的 _would_change_nonempty 一样：去掉首尾空白，
    JSON 数组 / 对象按内容比，只是写法不同（如 preview_images 的 ", " 和 ","）不算变。"""
    if str(existing).strip() == str(incoming).strip():
        return 0
    return 1 if _would_change_nonempty(existing, incoming) else 0


def _raw_merge_changes(raw_value: object, extra: dict[str, object]) -> bool:
    patch = {str(key): value for key, value in dict(extra or {}).items() if not _is_empty(value)}
    if not patch:
        return False
    current = _loads_raw(raw_value)
    merged = dict(current)
    merged.update(patch)
    return _json_semantic_key(merged) != _json_semantic_key(current)


def _sqlite_json_patch_changes(raw_value: object, patch_value: object) -> int:
    patch = _loads_raw(patch_value)
    if not patch:
        return 0
    current = _loads_raw(raw_value)
    merged = dict(current)
    merged.update({str(key): value for key, value in patch.items() if not _is_empty(value)})
    return 1 if _json_semantic_key(merged) != _json_semantic_key(current) else 0


def _loads_raw(raw_value: object) -> dict[str, object]:
    if isinstance(raw_value, dict):
        return dict(raw_value)
    try:
        parsed = json.loads(str(raw_value or "{}"))
    except (TypeError, json.JSONDecodeError):
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def _json_semantic_key(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


async def _insert_article_flags_raw(raw, article_id: int, row) -> None:
    await raw.execute(
        "INSERT INTO public.article_flags (article_id, emby, created_at, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (article_id, 1 if (row.emby or 0) else 0),
    )


async def _ensure_article_flags_raw(raw, *, article_id: int, row) -> None:
    await raw.execute(
        "INSERT OR IGNORE INTO public.article_flags (article_id, emby, created_at, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (article_id, 1 if (row.emby or 0) else 0),
    )


def _file_type_from_suffix(suffix: str) -> str:
    if suffix == ".csv":
        return "csv"
    if suffix in {".db", ".sqlite", ".sqlite3"}:
        return "sqlite"
    raise ImportValidationError("UNSUPPORTED_IMPORT_FILE_TYPE", "unsupported import file type", details={"extension": suffix})


async def _write_upload_file(upload_file, target: Path, *, max_bytes: int) -> tuple[int, str]:
    digest = hashlib.sha256()
    total = 0
    declared_size = _declared_upload_size(upload_file)
    if declared_size is not None and declared_size > max_bytes:
        target.unlink(missing_ok=True)
        raise ImportValidationError("IMPORT_FILE_TOO_LARGE", "import file is too large", details={"max_bytes": max_bytes})
    try:
        while True:
            chunk = await upload_file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                target.unlink(missing_ok=True)
                raise ImportValidationError("IMPORT_FILE_TOO_LARGE", "import file is too large", details={"max_bytes": max_bytes})
            digest.update(chunk)
            with target.open("ab") as fh:
                fh.write(chunk)
    except (ImportValidationError, OSError, RuntimeError):
        target.unlink(missing_ok=True)
        raise
    if declared_size is not None and declared_size != total:
        target.unlink(missing_ok=True)
        raise ImportValidationError(
            "INVALID_IMPORT_FILE",
            "import file size does not match content-length",
            details={"content_length": declared_size, "actual_size": total},
        )
    return total, digest.hexdigest()


def _declared_upload_size(upload_file) -> int | None:
    headers = getattr(upload_file, "headers", None)
    value = headers.get("content-length") if headers is not None and hasattr(headers, "get") else None
    if value is None:
        return None
    try:
        size = int(str(value).strip())
    except ValueError:
        return None
    return size if size >= 0 else None


async def _count_current_articles(pool) -> int:
    row = await pool.fetchone_optional("SELECT COUNT(*) AS count FROM public.article")
    return int((row or {}).get("count") or 0)


def _ensure_import_disk_space(runtime, target_dir: Path, *, upload_bytes: int) -> None:
    public_db_path = Path(str(getattr(getattr(runtime, "pool", None), "public_db_path", "") or ""))
    public_db_bytes = _file_size(public_db_path)
    wal_bytes = _file_size(Path(f"{public_db_path}-wal")) if public_db_path else 0
    required_bytes = max(0, int(upload_bytes)) + public_db_bytes + wal_bytes + max(public_db_bytes, 64 * 1024 * 1024)
    usage = shutil.disk_usage(target_dir)
    if int(usage.free) < required_bytes:
        raise ImportValidationError(
            "IMPORT_DISK_SPACE_LOW",
            "not enough disk space for import",
            details={"required_bytes": required_bytes, "free_bytes": int(usage.free)},
        )


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size if path else 0
    except OSError:
        return 0
