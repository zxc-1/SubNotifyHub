"""Durable 115 identity, file inventory and fenced directory scan checkpoints."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from sqlite3 import Row
from uuid import NAMESPACE_URL, uuid4, uuid5

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from domain.media_workflows.models import JobClaim
from integrations.media_workflows.credentials import CREDENTIAL_SOURCE, assert_same_principal
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.library.scan_scope import ScanFilter, name_key
from services.media_workflows.stores.jobs import JobStore

_UNSTABLE = "SCAN_DIRECTORY_UNSTABLE"


@dataclass(frozen=True, slots=True)
class BindingRecord:
    binding_id: str
    principal_digest: str = field(repr=False)
    credential_ref: str = field(repr=False)
    credential_revision: int
    state: str
    provider_id: str = "pan115"

    @classmethod
    def from_row(cls, row: Row) -> BindingRecord:
        return cls(*(row[key] for key in ("binding_id", "principal_digest", "credential_ref", "credential_revision", "state", "provider_id")))

    def public(self) -> dict:
        return {
            "binding_id": self.binding_id,
            "provider_id": self.provider_id,
            "state": self.state,
            "account_hint": f"{self.provider_id} · {self.binding_id[-6:]}",
            "credential_revision": self.credential_revision,
            "capabilities": ["browse", "scan", "playback"] if self.state == "verified" else [],
        }


@dataclass(frozen=True, slots=True)
class ScanDirectory:
    parent_id: str
    relative_path: str
    cursor: str | None
    revision: int
    observed_count: int
    error_code: str | None


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _snapshot_id(job_id: str, attempt_no: int) -> str:
    return uuid5(NAMESPACE_URL, f"subnotifyhub:media:scan:{job_id}:{attempt_no}").hex


def scan_snapshot_id(claim: JobClaim) -> str:
    return _snapshot_id(claim.job_id, claim.attempt_no)


class LibraryStore:
    def __init__(self, db: Db, jobs: JobStore) -> None:
        self.db = db
        self.jobs = jobs

    async def binding(self, binding_id: str, *, tx: SqlTransaction | None = None) -> BindingRecord:
        row = await (tx or self.db).fetchone("SELECT * FROM mw_bindings WHERE binding_id=?", (binding_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "115 绑定不存在")
        return BindingRecord.from_row(row)

    async def default_binding(self, *, tx: SqlTransaction | None = None) -> BindingRecord | None:
        row = await (tx or self.db).fetchone(
            "SELECT * FROM mw_bindings WHERE provider_id='pan115' AND state<>'retired' "
            "AND substr(credential_ref,1,?)=? ORDER BY created_at_ms,binding_id LIMIT 1",
            (len(CREDENTIAL_SOURCE) + 1, CREDENTIAL_SOURCE + ":"),
        )
        return BindingRecord.from_row(row) if row is not None else None

    async def verified_default_binding(self, expected_id: str | None = None, *, tx: SqlTransaction | None = None) -> BindingRecord:
        executor = tx or self.db
        if expected_id is not None:
            managed = await executor.fetchone("SELECT enabled FROM mw_cloud_accounts WHERE binding_id=?", (expected_id,))
            if managed is not None:
                binding = await self.binding(expected_id, tx=tx)
                if binding.state == "identity_changed":
                    raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "网盘账号身份已变更，请重新验证绑定")
                if not managed["enabled"] or binding.state != "verified":
                    raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请启用并验证该网盘账号")
                return binding
        binding = None
        if expected_id is None:
            row = await executor.fetchone(
                "SELECT b.* FROM mw_cloud_defaults d JOIN mw_cloud_accounts a USING(binding_id) JOIN mw_bindings b USING(binding_id) "
                "WHERE a.enabled=1 AND a.deleted_at_ms IS NULL AND b.state='verified' ORDER BY d.provider_id<>'pan115',a.created_at_ms,a.binding_id LIMIT 1"
            )
            binding = BindingRecord.from_row(row) if row is not None else None
        if binding is None:
            binding = await self.default_binding(tx=tx)
        if binding and (binding.state == "identity_changed" or expected_id is not None and expected_id != binding.binding_id):
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "115 账号绑定已变更，请重新选择订阅目录")
        if binding is None or binding.state != "verified":
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请验证本地的 115 账号绑定")
        return binding

    async def list_bindings(self) -> list[dict]:
        rows = await self.db.fetchall("SELECT * FROM mw_bindings ORDER BY created_at_ms,binding_id")
        return [BindingRecord.from_row(row).public() for row in rows]

    async def confirm_binding(self, previous: BindingRecord | None, digest: str, reference: str) -> BindingRecord:
        now = self.jobs.clock()
        async with self.db.transaction() as tx:
            current = await self.binding(previous.binding_id, tx=tx) if previous else await self.default_binding(tx=tx)
            if current != previous:
                raise MediaWorkflowError("REVISION_CONFLICT", "115 绑定已被另一操作更新", retryable=True)
            if previous is None:
                binding_id = uuid4().hex
                await tx.execute(
                    """INSERT INTO mw_bindings
                    (binding_id,provider_id,principal_digest,credential_ref,state,verified_at_ms,created_at_ms)
                    VALUES (?,'pan115',?,?,'verified',?,?)""",
                    (binding_id, digest, reference, now, now),
                )
            else:
                binding_id = previous.binding_id
                assert_same_principal(previous.principal_digest, digest)
                await tx.execute(
                    """UPDATE mw_bindings SET credential_revision=credential_revision+(credential_ref<>?),
                       credential_ref=?,state='verified',verified_at_ms=? WHERE binding_id=?""",
                    (reference, reference, now, binding_id),
                )
            return await self.binding(binding_id, tx=tx)

    async def flag_binding(self, record: BindingRecord, state: str) -> None:
        await self.db.execute(
            """UPDATE mw_bindings SET state=? WHERE binding_id=? AND credential_revision=?
               AND credential_ref=? AND state=?""",
            (state, record.binding_id, record.credential_revision, record.credential_ref, record.state),
        )

    async def staging_parent(self, binding_id: str, file_id: str, operation_key: str) -> str:
        row = await self.db.fetchone(
            """
            SELECT json_extract(receipt_json,'$.parent_id') AS parent_id
            FROM mw_operation_receipts
            WHERE operation_key=? AND binding_id=? AND kind='staging.mkdir' AND state='confirmed'
              AND json_extract(receipt_json,'$.file_id')=?
              AND json_type(receipt_json,'$.parent_id')='text'
              AND json_extract(intent_json,'$.parent_id')=json_extract(receipt_json,'$.parent_id')
            """,
            (operation_key, binding_id, file_id),
        )
        if row is None:
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "缺少已确认的 115 暂存目录归属")
        return row["parent_id"]

    async def begin_scan(self, claim: JobClaim, binding_id: str, root_id: str, recursive: bool, selection: ScanFilter | None = None) -> str:
        if selection is not None and recursive:
            raise MediaWorkflowError("VALIDATION_ERROR", "按目录筛选的扫描不能同时递归整个目录")
        snapshot_id = scan_snapshot_id(claim)
        filters = selection.as_filters() if selection is not None else {}
        scope = _json({"root_id": root_id, "recursive": recursive, "filters": filters, "rules_version": 1})
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            await self.binding(binding_id, tx=tx)
            if job["kind"] != "library.scan" or job["owner_key"] != "library:default":
                raise MediaWorkflowError("VALIDATION_ERROR", "任务没有媒体库扫描权限")
            existing = await tx.fetchone("SELECT binding_id,scope_json FROM mw_snapshots WHERE snapshot_id=?", (snapshot_id,))
            if existing is not None:
                if tuple(existing) != (binding_id, scope):
                    raise MediaWorkflowError("SCAN_SCOPE_MISMATCH", "扫描恢复范围与原任务不一致")
                return snapshot_id
            await tx.execute(
                """INSERT INTO mw_snapshots (snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms)
                   VALUES (?,?,?,?,?,'scanning',?)""",
                (snapshot_id, claim.job_id, binding_id, root_id, scope, self.jobs.clock()),
            )
            await tx.execute("INSERT INTO mw_scan_cursors(snapshot_id,parent_id,state) VALUES (?,?,'pending')", (snapshot_id, root_id))
            await self.jobs.checkpoint_in(tx, claim, "scan", {"snapshot_id": snapshot_id, "unit": "files"})
        return snapshot_id

    async def next_directory(self, claim: JobClaim, snapshot_id: str) -> ScanDirectory | None:
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            row = await tx.fetchone(
                """
                SELECT c.parent_id,c.cursor,c.revision,c.observed_count,c.error_code,
                       coalesce(e.relative_path, '') AS relative_path
                FROM mw_snapshots s JOIN mw_scan_cursors c ON s.snapshot_id=c.snapshot_id
                LEFT JOIN mw_snapshot_entries e ON e.snapshot_id=c.snapshot_id AND e.file_id=c.parent_id
                WHERE s.snapshot_id=? AND s.job_id=? AND s.state='scanning' AND c.state IN ('running','pending')
                ORDER BY c.state='running' DESC, c.parent_id LIMIT 1
                """,
                (snapshot_id, claim.job_id),
            )
        return ScanDirectory(**dict(row)) if row is not None else None

    async def record_page(
        self,
        claim: JobClaim,
        snapshot_id: str,
        binding_id: str,
        directory: ScanDirectory,
        page: DirectoryPage,
        recursive: bool,
        selection: ScanFilter | None = None,
    ) -> bool:
        async with self.db.transaction() as tx:
            await self._fence_directory(tx, claim, snapshot_id, directory)
            entries = await self._new_entries(tx, snapshot_id, binding_id, directory, page)
            if entries is None:
                await self._restart_directory(tx, snapshot_id, directory)
                return False
            descend = await self._descent(tx, snapshot_id, directory, recursive, selection)
            await self._write_entries(tx, snapshot_id, directory, entries, descend)
            await tx.execute(
                """
                UPDATE mw_scan_cursors SET state=?,cursor=?,revision=revision+1,observed_count=observed_count+?
                WHERE snapshot_id=? AND parent_id=?
                """,
                ("complete" if page.complete else "running", page.next_cursor, len(entries), snapshot_id, directory.parent_id),
            )
            progress = await tx.fetchone(
                """UPDATE mw_snapshots SET discovered_files=discovered_files+?,discovered_dirs=discovered_dirs+?,revision=revision+1
                   WHERE snapshot_id=? RETURNING discovered_files""",
                (sum(not entry.is_dir for entry in entries), sum(entry.is_dir for entry in entries), snapshot_id),
            )
            await self.jobs.checkpoint_in(
                tx,
                claim,
                "scan",
                {"snapshot_id": snapshot_id, "parent_id": directory.parent_id, "cursor": page.next_cursor, "processed": progress[0], "unit": "files"},
            )
            return True

    async def _fence_directory(self, tx: SqlTransaction, claim: JobClaim, snapshot_id: str, directory: ScanDirectory) -> None:
        await self.jobs.assert_fence(tx, claim, for_dispatch=True)
        row = await tx.fetchone(
            """
            SELECT 1 FROM mw_snapshots s JOIN mw_scan_cursors c ON c.snapshot_id=s.snapshot_id
            WHERE s.snapshot_id=? AND s.job_id=? AND s.state='scanning' AND c.parent_id=? AND c.revision=?
              AND c.state IN ('pending','running')
            """,
            (snapshot_id, claim.job_id, directory.parent_id, directory.revision),
        )
        if row is None:
            raise MediaWorkflowError("LEASE_LOST", "扫描目录检查点已改变")

    @staticmethod
    async def _new_entries(
        tx: SqlTransaction,
        snapshot_id: str,
        binding_id: str,
        directory: ScanDirectory,
        page: DirectoryPage,
    ) -> tuple[CloudEntry, ...] | None:
        valid_cursor = page.next_cursor is not None and page.next_cursor != directory.cursor and bool(page.entries)
        if (page.complete and page.next_cursor is not None) or (not page.complete and not valid_cursor):
            return None
        items = {entry.file_id: entry for entry in page.entries}
        if len(items) != len(page.entries):
            return None
        if any(
            item.binding_id != binding_id
            or item.parent_id != directory.parent_id
            or item.file_id in {"0", directory.parent_id}
            or not item.name
            or item.name in {".", ".."}
            or any(char in item.name for char in "/\\\x00")
            for item in items.values()
        ):
            return None
        if items:
            matched = await tx.fetchone(
                """SELECT 1 FROM mw_snapshot_entries WHERE snapshot_id=? AND file_id IN (SELECT value FROM json_each(?)) LIMIT 1""",
                (snapshot_id, _json(tuple(items))),
            )
            if matched:
                return None
        return page.entries

    async def _descent(
        self, tx: SqlTransaction, snapshot_id: str, directory: ScanDirectory, recursive: bool, selection: ScanFilter | None
    ) -> Callable[[CloudEntry], bool]:
        """Which child folders of this directory the scan reads next."""
        if selection is None:
            return lambda entry: recursive
        if await self._inside(tx, snapshot_id, directory, selection):
            return lambda entry: True
        parent = tuple(name_key(part) for part in directory.relative_path.split("/")) if directory.relative_path else ()

        def descend(entry: CloudEntry) -> bool:
            path = (*parent, name_key(entry.name))
            return selection.selects(path, entry.file_id, entry.name) or selection.leads_to(path, entry.file_id)

        return descend

    @staticmethod
    async def _inside(tx: SqlTransaction, snapshot_id: str, directory: ScanDirectory, selection: ScanFilter) -> bool:
        """Whether the filter selects this directory or a folder above it; the scan root itself is never selected."""
        if not directory.relative_path:
            return False
        rows = await tx.fetchall(
            """
            WITH RECURSIVE chain(file_id,parent_id,name,depth) AS (
              SELECT file_id,json_extract(metadata_json,'$.parent_id'),json_extract(metadata_json,'$.name'),0
              FROM mw_snapshot_entries WHERE snapshot_id=? AND file_id=?
              UNION ALL
              SELECT e.file_id,json_extract(e.metadata_json,'$.parent_id'),json_extract(e.metadata_json,'$.name'),chain.depth+1
              FROM mw_snapshot_entries e JOIN chain ON e.file_id=chain.parent_id
              WHERE e.snapshot_id=? AND chain.depth<128
            )
            SELECT file_id,name FROM chain ORDER BY depth DESC
            """,
            (snapshot_id, directory.parent_id, snapshot_id),
        )
        path: tuple[str, ...] = ()
        for row in rows:
            path = (*path, name_key(row["name"]))
            if selection.selects(path, row["file_id"], row["name"]):
                return True
        return False

    async def _write_entries(
        self,
        tx: SqlTransaction,
        snapshot_id: str,
        directory: ScanDirectory,
        entries: tuple[CloudEntry, ...],
        descend: Callable[[CloudEntry], bool],
    ) -> None:
        now = self.jobs.clock()
        for entry in entries:
            relative_path = f"{directory.relative_path}/{entry.name}" if directory.relative_path else entry.name
            metadata = asdict(entry)
            metadata["extension"] = entry.name.rpartition(".")[-1].lower() if "." in entry.name and not entry.is_dir else None
            await tx.execute(
                """
                INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,pickcode,modified_at_ms,verified_at_ms,state)
                VALUES (?,?,?,?,?,?,?,?,?,?,'present')
                ON CONFLICT(binding_id,file_id) DO UPDATE SET parent_id=excluded.parent_id,name=excluded.name,is_dir=excluded.is_dir,
                size=excluded.size,sha1=excluded.sha1,pickcode=excluded.pickcode,modified_at_ms=excluded.modified_at_ms,
                verified_at_ms=excluded.verified_at_ms,state='present'
                """,
                (entry.binding_id, entry.file_id, entry.parent_id, entry.name, entry.is_dir, entry.size, entry.sha1, entry.pickcode, entry.modified_at_ms, now),
            )
            await tx.execute(
                """INSERT INTO mw_snapshot_entries (snapshot_id,binding_id,file_id,relative_path,metadata_json) VALUES (?,?,?,?,?)""",
                (snapshot_id, entry.binding_id, entry.file_id, relative_path, _json(metadata)),
            )
            if entry.is_dir and descend(entry):
                await tx.execute(
                    "INSERT INTO mw_scan_cursors(snapshot_id,parent_id,state) VALUES (?,?,'pending') ON CONFLICT DO NOTHING",
                    (snapshot_id, entry.file_id),
                )

    @staticmethod
    async def _restart_directory(tx: SqlTransaction, snapshot_id: str, directory: ScanDirectory) -> None:
        if directory.error_code == _UNSTABLE:
            await tx.execute(
                "UPDATE mw_scan_cursors SET state='failed',revision=revision+1 WHERE snapshot_id=? AND parent_id=?",
                (snapshot_id, directory.parent_id),
            )
            await tx.execute("UPDATE mw_snapshots SET revision=revision+1 WHERE snapshot_id=?", (snapshot_id,))
            return
        match = "snapshot_id=? AND json_extract(metadata_json,'$.parent_id')=?"
        args = (snapshot_id, directory.parent_id)
        counts = await tx.fetchone(
            f"SELECT count(*),coalesce(sum(json_extract(metadata_json,'$.is_dir')),0) FROM mw_snapshot_entries WHERE {match}",
            args,
        )
        await tx.execute(
            f"""
            DELETE FROM mw_scan_cursors WHERE snapshot_id=? AND state='pending' AND parent_id IN
              (SELECT file_id FROM mw_snapshot_entries WHERE {match})
            """,
            (snapshot_id, *args),
        )
        await tx.execute(f"DELETE FROM mw_snapshot_entries WHERE {match}", args)
        await tx.execute(
            """UPDATE mw_scan_cursors SET state='running',cursor=NULL,observed_count=0,error_code=?,revision=revision+1
               WHERE snapshot_id=? AND parent_id=?""",
            (_UNSTABLE, snapshot_id, directory.parent_id),
        )
        await tx.execute(
            """UPDATE mw_snapshots SET discovered_files=discovered_files-?,discovered_dirs=discovered_dirs-?,revision=revision+1
               WHERE snapshot_id=?""",
            (counts[0] - counts[1], counts[1], snapshot_id),
        )

    async def fail_directory(self, claim: JobClaim, snapshot_id: str, directory: ScanDirectory, code: str, *, abort: bool = False) -> None:
        async with self.db.transaction() as tx:
            await self._fence_directory(tx, claim, snapshot_id, directory)
            await tx.execute(
                """UPDATE mw_scan_cursors SET state='failed',error_code=?,revision=revision+1 WHERE snapshot_id=? AND parent_id=?""",
                (code, snapshot_id, directory.parent_id),
            )
            if abort:
                await tx.execute(
                    """UPDATE mw_scan_cursors SET state='failed',error_code=?,revision=revision+1
                       WHERE snapshot_id=? AND state IN ('running','pending')""",
                    (code, snapshot_id),
                )
            await tx.execute("UPDATE mw_snapshots SET revision=revision+1 WHERE snapshot_id=?", (snapshot_id,))

    async def finish_scan(self, claim: JobClaim, snapshot_id: str) -> None:
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            failures = await tx.fetchone(
                "SELECT count(*) FROM mw_scan_cursors WHERE snapshot_id=? AND (state<>'complete')",
                (snapshot_id,),
            )
            changed = await tx.execute(
                """UPDATE mw_snapshots SET state=?,failure_count=?,revision=revision+1,finished_at_ms=?
                   WHERE snapshot_id=? AND job_id=? AND state='scanning'""",
                ("incomplete" if failures[0] else "complete", failures[0], self.jobs.clock(), snapshot_id, claim.job_id),
            )
            if changed:
                row = await tx.fetchone("SELECT discovered_files FROM mw_snapshots WHERE snapshot_id=?", (snapshot_id,))
                await self.jobs.checkpoint_in(
                    tx,
                    claim,
                    "scan",
                    {
                        "snapshot_id": snapshot_id,
                        "state": "failed" if failures[0] else "confirmed",
                        "processed": row[0],
                        "unit": "files",
                    },
                )

    async def record_interrupted(self, claim: JobClaim, snapshot_id: str) -> None:
        async with self.db.transaction() as tx:
            job = await tx.fetchone("SELECT state,error_code FROM mw_jobs WHERE job_id=? AND attempt_no=?", (claim.job_id, claim.attempt_no))
            if job is None or job["state"] not in {"cancel_requested", "cancelled", "failed"}:
                return
            await self._seal_interrupted(tx, snapshot_id, job)

    async def _seal_interrupted(self, tx: SqlTransaction, snapshot_id: str, job: Row) -> None:
        cancelled = job["state"] in {"cancel_requested", "cancelled"}
        changed = await tx.execute(
            """UPDATE mw_snapshots SET state=?,finished_at_ms=?,revision=revision+1,
                 failure_count=(SELECT count(*) FROM mw_scan_cursors WHERE snapshot_id=? AND state<>'complete')
               WHERE snapshot_id=? AND state='scanning'""",
            ("cancelled" if cancelled else "incomplete", self.jobs.clock(), snapshot_id, snapshot_id),
        )
        if changed:
            await tx.execute(
                """UPDATE mw_scan_cursors SET state='failed',error_code=?,revision=revision+1
                   WHERE snapshot_id=? AND state IN ('pending','running')""",
                ("SCAN_CANCELLED" if cancelled else job["error_code"] or "SCAN_INCOMPLETE", snapshot_id),
            )

    async def get_snapshot(self, snapshot_id: str) -> dict:
        async with self.db.transaction() as tx:
            row = await tx.fetchone("SELECT * FROM mw_snapshots WHERE snapshot_id=?", (snapshot_id,))
            if row is None:
                raise MediaWorkflowError("NOT_FOUND", "媒体库快照不存在")
            job = await tx.fetchone("SELECT state,error_code,attempt_no FROM mw_jobs WHERE job_id=?", (row["job_id"],))
            active_id = _snapshot_id(row["job_id"], job["attempt_no"])
            if row["state"] == "scanning" and (job["state"] in {"cancelled", "failed"} or active_id != snapshot_id):
                await self._seal_interrupted(tx, snapshot_id, job)
                row = await tx.fetchone("SELECT * FROM mw_snapshots WHERE snapshot_id=?", (snapshot_id,))
            failures = await tx.fetchall(
                "SELECT parent_id,error_code AS code FROM mw_scan_cursors WHERE snapshot_id=? AND state='failed' ORDER BY parent_id LIMIT 200",
                (snapshot_id,),
            )
            unstable = await tx.fetchone(
                """SELECT count(*) FROM mw_scan_cursors WHERE snapshot_id=? AND error_code=?""",
                (snapshot_id, _UNSTABLE),
            )
        snapshot = dict(row)
        snapshot["scope"] = json.loads(snapshot.pop("scope_json"))
        snapshot["complete"] = snapshot["state"] == "complete"
        snapshot["failed_directories"] = [dict(failure) for failure in failures]
        snapshot["unstable_directory_count"] = unstable[0]
        return snapshot

    async def list_files(
        self,
        snapshot_id: str,
        *,
        cursor: str | None = None,
        limit: int = 50,
        is_dir: bool | None = None,
        extension: str | None = None,
    ) -> dict:
        if not 1 <= limit <= 200:
            raise MediaWorkflowError("VALIDATION_ERROR", "快照分页大小应为 1 至 200")
        if await self.db.fetchone("SELECT 1 FROM mw_snapshots WHERE snapshot_id=?", (snapshot_id,)) is None:
            raise MediaWorkflowError("NOT_FOUND", "媒体库快照不存在")
        extension = extension.lower().lstrip(".") if extension else None
        scope = [snapshot_id, is_dir, extension]
        after = _file_cursor(scope, cursor)
        rows = await self.db.fetchall(
            """
            SELECT file_id,relative_path,metadata_json FROM mw_snapshot_entries
            WHERE snapshot_id=? AND file_id>? AND (? IS NULL OR json_extract(metadata_json,'$.is_dir')=?)
              AND (? IS NULL OR json_extract(metadata_json,'$.extension')=?)
            ORDER BY file_id LIMIT ?
            """,
            (snapshot_id, after, is_dir, is_dir, extension, extension, limit + 1),
        )
        items = []
        for row in rows[:limit]:
            item = json.loads(row["metadata_json"])
            item["relative_path"] = row["relative_path"]
            items.append(item)
        next_cursor = _encode_file_cursor(scope, rows[limit - 1]["file_id"]) if len(rows) > limit else None
        return {"items": items, "next_cursor": next_cursor, "total": None}


def _encode_file_cursor(scope: list, file_id: str) -> str:
    return base64.urlsafe_b64encode(_json([scope, file_id]).encode()).decode().rstrip("=")


def _file_cursor(scope: list, cursor: str | None) -> str:
    if cursor is None:
        return ""
    try:
        if len(cursor) > 512:
            raise ValueError
        cursor_scope, file_id = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if cursor_scope != scope or not isinstance(file_id, str) or not file_id:
            raise ValueError
        return file_id
    except (ValueError, TypeError):
        raise MediaWorkflowError("VALIDATION_ERROR", "快照分页游标无效") from None
