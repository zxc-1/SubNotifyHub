"""Durable analysis versions, one selection predicate, and verified inventory projection."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Sequence
from sqlite3 import Row
from uuid import NAMESPACE_URL, uuid5

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobClaim
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.library.corrections import inherited_correction, same_file_content, validated_episodes
from services.media_workflows.library.parser import normalized_title
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import PlanStore

MAX_SELECTION = 5000
_OWNER = "library:default"
_RESOLVED = {"auto", "manual"}
_ORG_STATES = {"pending", "confirmed", "partial", "failed", "unknown"}
_MATCH_SOURCE = """
    FROM mw_media_matches m JOIN mw_analyses a ON a.analysis_id=m.analysis_id
    JOIN mw_snapshot_entries e ON e.snapshot_id=a.snapshot_id AND e.binding_id=m.binding_id AND e.file_id=m.file_id
"""
_MEDIA_HINT = """
    CASE
        WHEN m.decision IN ('auto','manual') AND m.media_type IN ('movie','tv') THEN m.media_type
        WHEN json_extract(m.evidence_json,'$.manual_identity.media_type') IN ('movie','tv')
            THEN json_extract(m.evidence_json,'$.manual_identity.media_type')
        WHEN json_extract(m.evidence_json,'$.kind') IS NOT 'video' THEN 'unknown'
        WHEN json_extract(m.evidence_json,'$.original.media_type')='tv' THEN 'tv'
        ELSE coalesce((
            SELECT CASE WHEN count(DISTINCT json_extract(candidate.value,'$.media_type'))=1
                THEN min(json_extract(candidate.value,'$.media_type')) END
            FROM json_each(m.evidence_json,'$.candidates') candidate
            WHERE json_extract(candidate.value,'$.media_type') IN ('movie','tv')
        ),'unknown')
    END
"""
_MATCH_VIEW = f"SELECT m.*,e.relative_path,e.metadata_json,{_MEDIA_HINT} AS media_hint " + _MATCH_SOURCE
_FILTERS = {
    "title": "(instr(json_extract(m.evidence_json,'$.title_key'),?)>0 OR instr(json_extract(m.evidence_json,'$.original.title_key'),?)>0)",
    "tmdb_id": "m.tmdb_id=?",
    "year": "coalesce(json_extract(m.evidence_json,'$.canonical.year'),json_extract(m.evidence_json,'$.original.year'))=?",
    "media_type": "m.media_type=?",
    "media_hint": f"({_MEDIA_HINT})=?",
    "decision": "m.decision=?",
    "organization_state": "coalesce(json_extract(m.evidence_json,'$.organization.state'),'pending')=?",
    "group_key": "m.group_key=?",
}


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _error(code: str, message: str) -> MediaWorkflowError:
    return MediaWorkflowError(code, message)


def _criteria(filters: dict | None) -> tuple[str, list]:
    clauses, arguments = [], []
    for key, value in sorted((filters or {}).items()):
        if key not in _FILTERS:
            raise _error("VALIDATION_ERROR", "不支持该媒体分析筛选字段")
        if value is None:
            continue
        clauses.append(_FILTERS[key])
        if key == "title":
            title = normalized_title(value) if isinstance(value, str) else ""
            if not title:
                raise _error("VALIDATION_ERROR", "分析标题筛选不能为空")
            arguments.extend((title, title))
        else:
            _check_filter(key, value)
            arguments.append(value)
    return "".join(" AND " + clause for clause in clauses), arguments


def _check_organization_revision(key: str, value, organization_revision, current: Row) -> None:
    """An organization revision may only pin an organization-state filter, and must still be current."""
    if organization_revision is None:
        return
    if (
        key != "filter"
        or not isinstance(value, dict)
        or value.get("organization_state") is None
        or type(organization_revision) is not int
        or organization_revision < 0
    ):
        raise _error("VALIDATION_ERROR", "整理状态版本需要与整理状态筛选一起使用")
    if organization_revision != json.loads(current["summary_json"]).get("organization_revision", 0):
        raise _error("PLAN_STALE", "整理状态已改变，请重新加载筛选结果")


def _selection_criteria(key: str, value) -> tuple[str, list, set[str] | None]:
    """Return the SQL fragment, its parameters, and the explicitly requested IDs (None for a filter)."""
    if key in {"match_ids", "group_keys"}:
        if not isinstance(value, list) or not value or len(value) > MAX_SELECTION or any(not isinstance(item, str) or not item for item in value):
            raise _error("VALIDATION_ERROR", "媒体文件选择为空或超过上限")
        requested = set(value)
        column = "m.match_id" if key == "match_ids" else "m.group_key"
        return f" AND {column} IN (SELECT value FROM json_each(?))", [_json(sorted(requested))], requested
    if key == "filter" and isinstance(value, dict):
        fragment, params = _criteria(value)
        return fragment, params, None
    raise _error("VALIDATION_ERROR", "媒体文件选择方式无效")


def _check_filter(key: str, value) -> None:
    choices = {
        "media_type": {"movie", "tv"},
        "media_hint": {"movie", "tv", "unknown"},
        "decision": {"auto", "manual", "review", "ignored"},
        "organization_state": _ORG_STATES,
    }
    if key in choices:
        valid = isinstance(value, str) and value in choices[key]
    elif key == "tmdb_id":
        valid = type(value) is int and 1 <= value <= 2**63 - 1
    elif key == "year":
        valid = type(value) is int and 1800 <= value <= 2200
    else:
        valid = isinstance(value, str) and 1 <= len(value) <= 128
    if not valid:
        raise _error("VALIDATION_ERROR", "媒体分析筛选值不合法")


def _cursor(scope: list, value: str | None) -> str:
    if value is None:
        return ""
    try:
        if len(value) > 1024:
            raise ValueError
        previous, after = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        if previous not in (scope, hashlib.sha256(_json(scope).encode()).hexdigest()) or not isinstance(after, str):
            raise ValueError
        return after
    except (ValueError, TypeError):
        raise _error("VALIDATION_ERROR", "媒体分析分页游标与查询或版本不一致") from None


def _encode_cursor(scope: list, after: str) -> str:
    scope_hash = hashlib.sha256(_json(scope).encode()).hexdigest()
    return base64.urlsafe_b64encode(_json([scope_hash, after]).encode()).decode().rstrip("=")


def match_id(analysis_id: str, binding_id: str, file_id: str) -> str:
    return uuid5(NAMESPACE_URL, f"subnotifyhub:analysis:{analysis_id}:{binding_id}:{file_id}").hex


def group_key(identity: dict | None, stable_match_id: str) -> str:
    if identity is None:
        return f"unresolved:{stable_match_id}"
    if identity.get("tmdb_id") is None:
        name = uuid5(NAMESPACE_URL, normalized_title(identity["title"])).hex
        return f"unmatched:{identity['media_type']}:{name}"
    return f"{identity['media_type']}:{identity['tmdb_id']}"


def correction_id(item: dict) -> str:
    return f"{item['match_id']}:{item['revision']}"


def match_view(row: Row) -> dict:
    result = dict(row)
    result["evidence"] = evidence = json.loads(result.pop("evidence_json"))
    result["metadata"] = json.loads(result.pop("metadata_json"))
    result["episodes"] = json.loads(result.pop("episodes_json"))
    organization = evidence.get("organization", {})
    result["organization_state"] = organization.get("state", "pending")
    result["organization_target"] = organization.get("target")
    return result


class AnalysisStore:
    def __init__(self, db: Db, jobs: JobStore) -> None:
        self.db = db
        self.jobs = jobs

    async def snapshot(self, snapshot_id: str, *, tx: SqlTransaction | None = None) -> Row:
        row = await (tx or self.db).fetchone(
            """SELECT s.* FROM mw_snapshots s JOIN mw_jobs j ON j.job_id=s.job_id
               WHERE s.snapshot_id=? AND j.owner_key=?""",
            (snapshot_id, _OWNER),
        )
        if row is None:
            raise _error("NOT_FOUND", "媒体库快照不存在")
        if row["state"] != "complete":
            raise _error("SCAN_INCOMPLETE", "仅可分析已完成的媒体库快照")
        return row

    async def _get_in(self, tx: SqlTransaction, analysis_id: str, *, require_complete: bool = False) -> Row:
        row = await tx.fetchone(
            """SELECT a.*,s.binding_id,s.root_id,j.state AS job_state
               FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id JOIN mw_snapshots s ON s.snapshot_id=a.snapshot_id
               WHERE a.analysis_id=? AND j.owner_key=?""",
            (analysis_id, _OWNER),
        )
        if row is None:
            raise _error("NOT_FOUND", "媒体分析不存在")
        if require_complete and row["state"] != "complete":
            raise _error("ANALYSIS_REVIEW_REQUIRED", "媒体分析尚未完成")
        return row

    @staticmethod
    def _view(row: Row) -> dict:
        result = dict(row)
        job_state = result.pop("job_state")
        if result["state"] in {"pending", "running"} and job_state in {"failed", "cancelled"}:
            result["state"] = "failed"
        summary = json.loads(result.pop("summary_json"))
        result["mode"] = summary.pop("mode", None)
        result["organization_revision"] = summary.pop("organization_revision", 0)
        result["summary"] = summary
        return result

    async def get(self, analysis_id: str) -> dict:
        async with self.db.transaction() as tx:
            result = self._view(await self._get_in(tx, analysis_id))
            if result["state"] == "complete" and "video_count" not in result["summary"]:
                current = await self._summary_values(tx, analysis_id, result["mode"])
                current.pop("mode")
                result["summary"] = {**result["summary"], **current}
            return result

    async def latest_directory(self) -> dict:
        async with self.db.transaction() as tx:
            scan = await tx.fetchone(
                """SELECT j.job_id,j.state,json_extract(j.input_json,'$.binding_id') AS binding_id,
                          json_extract(j.input_json,'$.root_id') AS root_id,json_extract(j.input_json,'$.recursive') AS recursive,
                          (SELECT s.snapshot_id FROM mw_snapshots s WHERE s.job_id=j.job_id
                           ORDER BY s.created_at_ms DESC,s.rowid DESC LIMIT 1) AS snapshot_id
                   FROM mw_jobs j WHERE j.owner_key=? AND j.kind='library.scan' AND j.parent_job_id IS NULL
                     AND j.origin='admin_api' AND json_type(j.input_json,'$.strm_followup') IS NULL
                     AND json_type(j.input_json,'$.binding_id')='text' AND json_type(j.input_json,'$.root_id')='text'
                   ORDER BY j.created_at_ms DESC,j.rowid DESC LIMIT 1""",
                (_OWNER,),
            )
            analysis = await tx.fetchone(
                """SELECT j.job_id,j.state,s.snapshot_id,s.binding_id,s.root_id,
                          json_extract(j.input_json,'$.mode') AS mode,a.analysis_id
                   FROM mw_jobs j JOIN mw_snapshots s ON s.snapshot_id=j.subject_ref
                   LEFT JOIN mw_analyses a ON a.job_id=j.job_id
                   WHERE j.owner_key=? AND j.kind='library.analyze' AND j.parent_job_id IS NULL AND j.origin='admin_api'
                     AND json_extract(j.input_json,'$.mode') IN ('raw','tmdb')
                   ORDER BY j.created_at_ms DESC,j.rowid DESC LIMIT 1""",
                (_OWNER,),
            )
            organization = await tx.fetchone(
                """SELECT j.job_id,j.state,j.subject_ref AS analysis_id,p.plan_id,
                          json_extract(j.input_json,'$.target_root_id') AS target_root_id,
                          json_extract(j.input_json,'$.operation_mode') AS operation_mode,
                          x.job_id AS execution_job_id,x.state AS execution_state
                   FROM mw_jobs j JOIN mw_analyses a ON a.analysis_id=j.subject_ref
                   LEFT JOIN mw_plans p ON p.job_id=j.job_id AND p.kind='organize'
                   LEFT JOIN mw_jobs x ON x.parent_job_id=j.job_id AND x.kind='plan.execute'
                     AND x.owner_key=j.owner_key AND x.subject_ref=p.plan_id
                   WHERE j.owner_key=? AND j.kind='plan.build' AND j.parent_job_id IS NULL AND j.origin='admin_api'
                     AND json_extract(j.input_json,'$.plan_kind')='organize'
                   ORDER BY j.created_at_ms DESC,j.rowid DESC LIMIT 1""",
                (_OWNER,),
            )
            result = {"scan": dict(scan) if scan else None, "analysis": dict(analysis) if analysis else None, "organization": None}
            if organization:
                plan_id = organization["plan_id"]
                plan = await PlanStore(self.db).get_in(tx, plan_id, _OWNER) if plan_id else None
                result["organization"] = {**dict(organization), "plan_state": plan["state"] if plan else None}
        return result

    async def has_confirmed_video(self) -> bool:
        row = await self.db.fetchone(
            """SELECT 1 FROM mw_analyses a
               JOIN mw_jobs j ON j.job_id=a.job_id
               JOIN mw_snapshots s ON s.snapshot_id=a.snapshot_id
               JOIN mw_bindings b ON b.binding_id=s.binding_id
               WHERE j.owner_key=? AND b.state='verified' AND a.state='complete' AND a.confirmed_revision=a.revision
                 AND EXISTS (SELECT 1 FROM mw_media_matches m WHERE m.analysis_id=a.analysis_id
                             AND m.decision IN ('auto','manual') AND json_extract(m.evidence_json,'$.kind')='video')
               LIMIT 1""",
            (_OWNER,),
        )
        return row is not None

    async def begin(self, claim: JobClaim, snapshot_id: str, mode: str) -> str:
        if mode not in {"raw", "tmdb"}:
            raise _error("VALIDATION_ERROR", "媒体分析模式不合法")
        analysis_id = claim.job_id
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            if job["kind"] != "library.analyze" or job["owner_key"] != _OWNER:
                raise _error("VALIDATION_ERROR", "任务没有媒体库分析权限")
            await self.snapshot(snapshot_id, tx=tx)
            await tx.execute(
                """INSERT INTO mw_analyses (analysis_id,job_id,snapshot_id,state,summary_json,created_at_ms)
                   VALUES (?,?,?,'running',?,?) ON CONFLICT DO NOTHING""",
                (analysis_id, claim.job_id, snapshot_id, _json({"mode": mode}), self.jobs.clock()),
            )
            current = await self._get_in(tx, analysis_id)
            if current["snapshot_id"] != snapshot_id or json.loads(current["summary_json"]).get("mode") != mode:
                raise _error("SCAN_SCOPE_MISMATCH", "分析恢复范围与原任务不一致")
        return analysis_id

    async def unparsed_files(self, analysis_id: str, *, limit: int) -> list[dict]:
        rows = await self.db.fetchall(
            """SELECT e.relative_path,e.metadata_json
               FROM mw_analyses a JOIN mw_snapshot_entries e ON a.snapshot_id=e.snapshot_id
               LEFT JOIN mw_media_matches m ON m.analysis_id=a.analysis_id AND m.binding_id=e.binding_id AND m.file_id=e.file_id
               WHERE a.analysis_id=? AND a.state='running' AND m.match_id IS NULL AND json_extract(e.metadata_json,'$.is_dir')=0
               ORDER BY e.file_id LIMIT ?""",
            (analysis_id, limit),
        )
        return [{**json.loads(row["metadata_json"]), "relative_path": row["relative_path"]} for row in rows]

    async def stage_parsed(self, claim: JobClaim, analysis_id: str, rows: Sequence[dict]) -> None:
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            for row in rows:
                metadata, evidence = row["metadata"], row["evidence"]
                identifier = match_id(analysis_id, metadata["binding_id"], metadata["file_id"])
                await tx.execute(
                    """INSERT INTO mw_media_matches
                       (match_id,analysis_id,binding_id,file_id,group_key,evidence_json,confidence,decision)
                       VALUES (?,?,?,?,?,?,0,?) ON CONFLICT DO NOTHING""",
                    (identifier, analysis_id, metadata["binding_id"], metadata["file_id"], group_key(None, identifier), _json(evidence), row["decision"]),
                )
            await self._checkpoint(tx, claim, analysis_id, "parse")

    async def pending(self, analysis_id: str, stage: str, *, limit: int) -> list[dict]:
        rows = await self.db.fetchall(
            _MATCH_VIEW + "WHERE m.analysis_id=? AND a.state='running' AND json_extract(m.evidence_json,'$.stage')=? ORDER BY m.match_id LIMIT ?",
            (analysis_id, stage, limit),
        )
        return [match_view(row) for row in rows]

    async def observations(self, analysis_id: str, original: dict) -> tuple[tuple[int, int], ...]:
        rows = await self.db.fetchall(
            """
            SELECT DISTINCT json_extract(ep.value,'$.season'),json_extract(ep.value,'$.episode')
            FROM mw_media_matches m, json_each(m.evidence_json,'$.original.episodes') ep
            WHERE m.analysis_id=? AND json_extract(m.evidence_json,'$.original.title_key')=?
              AND json_extract(m.evidence_json,'$.original.year') IS ?
              AND json_extract(m.evidence_json,'$.kind')='video'
            ORDER BY 1,2 LIMIT 1024
            """,
            (analysis_id, original["title_key"], original["year"]),
        )
        return tuple(tuple(row) for row in rows)

    async def subtitle_main(self, analysis_id: str, evidence: dict) -> dict | None:
        rows = await self.db.fetchall(
            _MATCH_VIEW
            + """WHERE m.analysis_id=? AND json_extract(m.evidence_json,'$.kind')='video'
             AND json_extract(m.evidence_json,'$.companion_key')=? LIMIT 2""",
            (analysis_id, evidence["companion_key"]),
        )
        return match_view(rows[0]) if len(rows) == 1 and rows[0]["decision"] in _RESOLVED else None

    async def save_matches(self, claim: JobClaim, analysis_id: str, rows: Sequence[dict]) -> None:
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            for row in rows:
                await self._apply_match(tx, row, increment=False)
            await self._checkpoint(tx, claim, analysis_id, "match")

    async def _checkpoint(self, tx: SqlTransaction, claim: JobClaim, analysis_id: str, phase: str) -> None:
        count = await tx.fetchone("SELECT count(*) FROM mw_media_matches WHERE analysis_id=?", (analysis_id,))
        await self.jobs.checkpoint_in(tx, claim, "analyze", {"analysis_id": analysis_id, "phase": phase, "processed": count[0], "unit": "files"})

    async def finish(self, claim: JobClaim, analysis_id: str) -> None:
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            row = await self._get_in(tx, analysis_id)
            if row["state"] == "complete":
                return
            await self._summarize(tx, analysis_id, json.loads(row["summary_json"])["mode"])
            await tx.execute("UPDATE mw_analyses SET state='complete' WHERE analysis_id=?", (analysis_id,))
            await self.jobs.checkpoint_in(tx, claim, "analyze", {"analysis_id": analysis_id, "state": "confirmed", "unit": "files"})

    async def _summary_values(self, tx: SqlTransaction, analysis_id: str, mode: str) -> dict:
        count = await tx.fetchone(
            """SELECT count(*) FILTER (WHERE m.decision IN ('manual','auto')) AS recognized,
               count(*) FILTER (WHERE m.decision='review') AS review,count(*) FILTER (WHERE m.decision='ignored') AS ignored,
               count(*) FILTER (WHERE m.decision IN ('manual','auto') AND json_extract(m.evidence_json,'$.kind')='video') AS version_files,
               count(*) FILTER (WHERE json_extract(m.evidence_json,'$.kind')='video') AS video_count,
               count(*) FILTER (WHERE json_extract(m.evidence_json,'$.kind')='subtitle') AS subtitle_count,
               count(*) FILTER (WHERE json_extract(m.evidence_json,'$.kind')='other') AS other_count,
               count(DISTINCT m.group_key) FILTER (WHERE m.media_type='movie' AND m.decision IN ('manual','auto')
                   AND json_extract(m.evidence_json,'$.kind')='video') AS movie_count,
               count(DISTINCT m.group_key) FILTER (WHERE m.media_type='tv' AND m.decision IN ('manual','auto')
                   AND json_extract(m.evidence_json,'$.kind')='video') AS tv_count,
               coalesce(sum(json_extract(e.metadata_json,'$.size')) FILTER (WHERE json_extract(m.evidence_json,'$.kind')='video'),0) AS video_bytes,
               coalesce(sum(json_extract(e.metadata_json,'$.size')) FILTER (WHERE json_extract(m.evidence_json,'$.kind')='subtitle'),0) AS subtitle_bytes,
               coalesce(sum(json_extract(e.metadata_json,'$.size')),0) AS total_bytes """
            + _MATCH_SOURCE
            + "WHERE m.analysis_id=?",
            (analysis_id,),
        )
        episodes = await tx.fetchone(
            """SELECT count(*) FROM (
                   SELECT m.tmdb_id,json_extract(ep.value,'$.season'),json_extract(ep.value,'$.episode')
                   FROM mw_media_matches m, json_each(m.episodes_json) ep
                   WHERE m.analysis_id=? AND m.media_type='tv' AND m.decision IN ('manual','auto')
                     AND json_extract(m.evidence_json,'$.kind')='video'
                   GROUP BY 1,2,3)""",
            (analysis_id,),
        )
        qualities, quality_bytes = {}, {}
        for key in ("resolution", "hdr", "video_codec"):
            values = await tx.fetchall(
                "SELECT coalesce(json_extract(m.evidence_json,?),'unknown') AS label,count(*) AS n,"
                "coalesce(sum(json_extract(e.metadata_json,'$.size')),0) AS size "
                + _MATCH_SOURCE
                + " WHERE m.analysis_id=? AND json_extract(m.evidence_json,'$.kind')='video' GROUP BY 1",
                (f"$.quality.{key}", analysis_id),
            )
            qualities[key] = {row["label"]: row["n"] for row in values}
            quality_bytes[key] = {row["label"]: row["size"] for row in values}
        directories = await tx.fetchone(
            "SELECT count(*) FROM mw_snapshot_entries e JOIN mw_analyses a USING(snapshot_id)"
            " WHERE a.analysis_id=? AND json_extract(e.metadata_json,'$.is_dir')=1",
            (analysis_id,),
        )
        return {
            **dict(count),
            "mode": mode,
            "directory_count": directories[0],
            "unique_episodes": episodes[0],
            "quality_distributions": qualities,
            "quality_bytes": quality_bytes,
        }

    async def _summarize(self, tx: SqlTransaction, analysis_id: str, mode: str) -> None:
        summary = await self._summary_values(tx, analysis_id, mode)
        await tx.execute(
            """UPDATE mw_analyses
               SET summary_json=json_set(?,'$.organization_revision',coalesce(json_extract(summary_json,'$.organization_revision'),0))
               WHERE analysis_id=?""",
            (_json(summary), analysis_id),
        )

    async def list_files(self, analysis_id: str, *, filters: dict | None = None, cursor: str | None = None, limit: int = 50) -> dict:
        return await self._list(analysis_id, filters, cursor, limit, groups=False)

    async def list_groups(self, analysis_id: str, *, filters: dict | None = None, cursor: str | None = None, limit: int = 50) -> dict:
        return await self._list(analysis_id, filters, cursor, limit, groups=True)

    async def _list(self, analysis_id: str, filters: dict | None, cursor: str | None, limit: int, *, groups: bool) -> dict:
        if type(limit) is not int or not 1 <= limit <= 200:
            raise _error("VALIDATION_ERROR", "分析分页大小应为 1 至 200")
        where, params = _criteria(filters)
        async with self.db.transaction() as tx:
            row = await self._get_in(tx, analysis_id, require_complete=True)
            organization_revision = json.loads(row["summary_json"]).get("organization_revision", 0)
            scope = [analysis_id, row["revision"], filters or {}, "groups" if groups else "files"]
            if (filters or {}).get("organization_state") is not None:
                scope.append(organization_revision)
            after = _cursor(scope, cursor)
            if groups:
                rows = await tx.fetchall(
                    "SELECT DISTINCT m.group_key FROM mw_media_matches m WHERE m.analysis_id=? AND m.group_key>?" + where + " ORDER BY m.group_key LIMIT ?",
                    (analysis_id, after, *params, limit + 1),
                )
                items = [await self._group(tx, analysis_id, entry["group_key"], where, params) for entry in rows[:limit]]
                key = "group_key"
            else:
                rows = await tx.fetchall(
                    _MATCH_VIEW + " WHERE m.analysis_id=? AND m.match_id>?" + where + " ORDER BY m.match_id LIMIT ?",
                    (analysis_id, after, *params, limit + 1),
                )
                items = [match_view(entry) for entry in rows[:limit]]
                key = "match_id"
            count_expression = "count(DISTINCT m.group_key)" if groups else "count(*)"
            total = (await tx.fetchone("SELECT " + count_expression + " FROM mw_media_matches m WHERE m.analysis_id=?" + where, (analysis_id, *params)))[0]
        next_cursor = _encode_cursor(scope, rows[limit - 1][key]) if len(rows) > limit else None
        return {
            "items": items,
            "next_cursor": next_cursor,
            "total": total,
            "revision": row["revision"],
            "organization_revision": organization_revision,
        }

    async def _group(self, tx: SqlTransaction, analysis_id: str, key: str, where: str, params: list) -> dict:
        args = (analysis_id, key, *params)
        predicate = " WHERE m.analysis_id=? AND m.group_key=?" + where
        first = match_view(await tx.fetchone(_MATCH_VIEW + predicate + " ORDER BY m.match_id LIMIT 1", args))
        row = await tx.fetchone(
            "SELECT count(*) AS files,count(*) FILTER (WHERE json_extract(m.evidence_json,'$.kind')='video') AS version_files,"
            "coalesce(sum(json_extract(e.metadata_json,'$.size')),0) AS total_bytes " + _MATCH_SOURCE + predicate,
            args,
        )
        episodes = await tx.fetchall(
            "SELECT DISTINCT json_extract(ep.value,'$.season'),json_extract(ep.value,'$.episode') "
            + _MATCH_SOURCE
            + ",json_each(m.episodes_json) ep"
            + predicate
            + " AND json_extract(m.evidence_json,'$.kind')='video' ORDER BY 1,2",
            args,
        )
        qualities, quality_bytes = {}, {}
        for field in ("resolution", "hdr", "video_codec"):
            distribution = await tx.fetchall(
                "SELECT coalesce(json_extract(m.evidence_json,?),'unknown') AS label,count(*) AS n,"
                "coalesce(sum(json_extract(e.metadata_json,'$.size')),0) AS size "
                + _MATCH_SOURCE
                + predicate
                + " AND json_extract(m.evidence_json,'$.kind')='video' GROUP BY 1",
                (f"$.quality.{field}", *args),
            )
            qualities[field] = {value["label"]: value["n"] for value in distribution}
            quality_bytes[field] = {value["label"]: value["size"] for value in distribution}
        parents = await tx.fetchall(
            "SELECT DISTINCT json_extract(m.evidence_json,'$.source_directory') " + _MATCH_SOURCE + predicate + " ORDER BY 1 LIMIT 201",
            args,
        )
        identity = first["evidence"].get("canonical") or first["evidence"].get("manual_identity") or first["evidence"]["original"]
        return {
            "group_key": key,
            "title": identity.get("title"),
            "year": identity.get("year"),
            "media_type": first["media_type"],
            "media_hint": first["media_hint"],
            "tmdb_id": first["tmdb_id"],
            "seasons": sorted({episode[0] for episode in episodes}),
            "episode_count": len(episodes),
            "quality_distributions": qualities,
            "quality_bytes": quality_bytes,
            "source_directories": [parent[0] for parent in parents[:200]],
            "source_directories_truncated": len(parents) > 200,
            **dict(row),
        }

    async def freeze_selection(self, analysis_id: str, revision: int, selection: dict, *, tx: SqlTransaction | None = None) -> list[dict]:
        if tx is None:
            async with self.db.transaction() as connection:
                return await self.freeze_selection(analysis_id, revision, selection, tx=connection)
        current = await self._get_in(tx, analysis_id, require_complete=True)
        if type(revision) is not int or revision != current["revision"]:
            raise _error("PLAN_STALE", "媒体分析版本已改变")
        if not isinstance(selection, dict):
            raise _error("VALIDATION_ERROR", "必须指定一种媒体文件选择方式")
        organization_revision = selection.get("organization_revision")
        selector = {key: value for key, value in selection.items() if key != "organization_revision"}
        if len(selector) != 1:
            raise _error("VALIDATION_ERROR", "必须指定一种媒体文件选择方式")
        key, value = next(iter(selector.items()))
        _check_organization_revision(key, value, organization_revision, current)
        fragment, params, requested = _selection_criteria(key, value)
        rows = await tx.fetchall(
            _MATCH_VIEW + " WHERE m.analysis_id=?" + fragment + " ORDER BY m.match_id LIMIT ?",
            (analysis_id, *params, MAX_SELECTION + 1),
        )
        if not rows or len(rows) > MAX_SELECTION:
            raise _error("VALIDATION_ERROR", "请在 1 至 5000 个媒体文件的范围内选择")
        if requested is not None:
            field = "match_id" if key == "match_ids" else "group_key"
            if {row[field] for row in rows} != requested:
                raise _error("PLAN_STALE", "部分选项已不在当前分析")
        return [match_view(row) for row in rows]

    async def confirmed_matches(
        self,
        analysis_id: str,
        revision: int,
        *,
        binding_id: str | None = None,
        file_ids: Sequence[str] | None = None,
        tx: SqlTransaction | None = None,
    ) -> list[dict]:
        if tx is None:
            async with self.db.transaction() as connection:
                return await self.confirmed_matches(analysis_id, revision, binding_id=binding_id, file_ids=file_ids, tx=connection)
        row = await self._get_in(tx, analysis_id, require_complete=True)
        if type(revision) is not int or row["confirmed_revision"] != revision or binding_id is not None and row["binding_id"] != binding_id:
            raise _error("ANALYSIS_REVIEW_REQUIRED", "指定媒体分析版本或绑定尚未确认")
        rows = await tx.fetchall(
            _MATCH_VIEW
            + """
             WHERE m.analysis_id=? AND m.decision IN ('manual','auto')
               AND json_extract(m.evidence_json,'$.kind')='video'
               AND (? IS NULL OR m.file_id IN (SELECT value FROM json_each(?))
                    OR json_extract(m.evidence_json,'$.organization.target.file_id') IN (SELECT value FROM json_each(?)))
             ORDER BY m.match_id""",
            (analysis_id, None if file_ids is None else 1, _json(file_ids), _json(file_ids)),
        )
        matches = [match_view(match) for match in rows]
        if file_ids is not None:
            covered = {item["file_id"] for item in matches}
            covered.update(target["file_id"] for item in matches if (target := item["organization_target"]) and "file_id" in target)
            if set(file_ids) - covered:
                raise _error("ANALYSIS_REVIEW_REQUIRED", "指定分析版本未覆盖选中的全部文件")
        return matches

    async def confirm_in(self, tx: SqlTransaction, analysis_id: str, expected_revision: int) -> dict:
        row = await self._get_in(tx, analysis_id, require_complete=True)
        self._check_revision(row, expected_revision)
        if row["confirmed_revision"] != expected_revision:
            after = ""
            while matches := await tx.fetchall(
                _MATCH_VIEW + " WHERE m.analysis_id=? AND m.decision IN ('manual','auto') AND m.match_id>? ORDER BY m.match_id LIMIT 200",
                (analysis_id, after),
            ):
                for match in matches:
                    await self._sync_inventory(tx, match_view(match))
                after = matches[-1]["match_id"]
            await tx.execute("UPDATE mw_analyses SET confirmed_revision=revision WHERE analysis_id=?", (analysis_id,))
        return {"analysis_id": analysis_id, "confirmed_revision": expected_revision}

    @staticmethod
    def _check_revision(row: Row, expected_revision: int) -> None:
        if type(expected_revision) is not int or row["revision"] != expected_revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "媒体分析或文件识别版本已改变", details={"current_revision": row["revision"]})

    async def correct_one_in(
        self,
        tx: SqlTransaction,
        analysis_id: str,
        identifier: str,
        expected_revision: int,
        *,
        decision: str,
        canonical: dict | None,
        episodes: Sequence[dict],
    ) -> dict:
        analysis = await self._get_in(tx, analysis_id, require_complete=True)
        row = await tx.fetchone(_MATCH_VIEW + " WHERE m.analysis_id=? AND m.match_id=?", (analysis_id, identifier))
        if row is None:
            raise _error("NOT_FOUND", "媒体文件识别不存在")
        self._check_revision(row, expected_revision)
        item = await self._correct_match(tx, match_view(row), decision, canonical, episodes)
        revision = await self._after_correction(tx, analysis)
        return {**item, "analysis_revision": revision}

    async def correct_in(
        self,
        tx: SqlTransaction,
        analysis_id: str,
        expected_revision: int,
        selection: dict,
        *,
        decision: str,
        canonical: dict | None,
        episode_map: dict,
        episodes: Sequence[dict] = (),
    ) -> dict:
        analysis = await self._get_in(tx, analysis_id, require_complete=True)
        items = await self.freeze_selection(analysis_id, expected_revision, selection, tx=tx)
        if set(episode_map) - {item["match_id"] for item in items}:
            raise _error("VALIDATION_ERROR", "季集映射包含未选择的文件")
        updated = []
        for item in items:
            item_episodes = episode_map.get(item["match_id"], episodes)
            if canonical and canonical["media_type"] == "tv" and episode_map and not item_episodes:
                continue
            updated.append(await self._correct_match(tx, item, decision, canonical, item_episodes, cascade=False))
        for main in updated:
            await self._correct_subtitles(tx, main, decision, canonical)
        if not updated:
            raise _error("VALIDATION_ERROR", "请至少为一个所选文件指定季集")
        revision = await self._after_correction(tx, analysis)
        return {"analysis_id": analysis_id, "revision": revision, "items": updated}

    async def _legacy_correction_sources(self, tx: SqlTransaction, item: dict) -> list[str]:
        rows = await tx.fetchall(
            _MATCH_VIEW
            + """ WHERE m.binding_id=? AND m.file_id=? AND m.match_id<>? AND a.state='complete'
              AND a.created_at_ms<=(SELECT created_at_ms FROM mw_analyses WHERE analysis_id=?)
              AND json_type(m.evidence_json,'$.correction')='object'""",
            (item["binding_id"], item["file_id"], item["match_id"], item["analysis_id"]),
        )
        source = item["evidence"].get("organization", {}).get("target") or item["metadata"]
        sources = set()
        for row in rows:
            evidence = json.loads(row["evidence_json"])
            correction = evidence["correction"]
            if correction.get("id") or inherited_correction(evidence, row["revision"]):
                continue
            metadata = evidence.get("organization", {}).get("target") or json.loads(row["metadata_json"])
            if (
                same_file_content(metadata, source)
                and row["decision"] == item["decision"]
                and evidence.get("canonical") == item["evidence"].get("canonical")
                and json.loads(row["episodes_json"]) == item["episodes"]
            ):
                sources.add(correction_id(row))
        # Old copies did not record their sources. Multiple possible originals still require review.
        return list(sources) if len(sources) == 1 else []

    async def _correct_subtitles(self, tx: SqlTransaction, main: dict, decision: str, canonical: dict | None) -> None:
        if main["evidence"].get("kind") != "video":
            return
        rows = await tx.fetchall(
            _MATCH_VIEW + " WHERE m.analysis_id=? AND json_extract(m.evidence_json,'$.kind')='subtitle'"
            " AND json_extract(m.evidence_json,'$.companion_match_id')=?",
            (main["analysis_id"], main["match_id"]),
        )
        for row in rows:
            subtitle = match_view(row)
            correction = subtitle["evidence"].get("correction")
            # Older corrections have no marker to distinguish a direct edit from a cascade.
            if not correction or correction.get("companion"):
                await self._correct_match(tx, subtitle, decision, canonical, main["episodes"], cascade=False, companion=True)

    async def _correct_match(
        self, tx: SqlTransaction, item: dict, decision: str, canonical: dict | None, episodes: Sequence[dict], *, cascade: bool = True, companion: bool = False
    ) -> dict:
        if decision not in {"manual", "review", "ignored"} or (decision == "manual") != (canonical is not None):
            raise _error("VALIDATION_ERROR", "手工匹配需要媒体身份，解绑或忽略时请清除媒体身份")
        if canonical is None and episodes:
            raise _error("VALIDATION_ERROR", "未匹配的文件不能登记季集")
        if canonical is not None:
            media_type, tmdb_id = canonical.get("media_type"), canonical.get("tmdb_id")
            unbound = tmdb_id is None and isinstance(canonical.get("title"), str) and bool(canonical["title"].strip())
            if media_type not in {"movie", "tv"} or not unbound and (type(tmdb_id) is not int or not 1 <= tmdb_id <= 2**63 - 1):
                raise _error("VALIDATION_ERROR", "需要有效的 TMDB 类型与身份")
            episodes = validated_episodes(episodes, media_type, tmdb_id)
        else:
            media_type, tmdb_id, episodes = None, None, []
        evidence = item["evidence"]
        previous = evidence.get("correction", {})
        if previous.get("inherited"):
            sources = previous["sources"]
        elif inherited_correction(evidence, item["revision"]):
            sources = await self._legacy_correction_sources(tx, item)
        else:
            sources = [previous.get("id") or correction_id(item)] if previous else []
        classification = canonical if canonical is not None and canonical.get("tmdb_id") is None else None
        evidence["canonical"] = None if classification else canonical
        if classification:
            evidence["manual_identity"] = classification
            decision = "review"
        else:
            evidence.pop("manual_identity", None)
        evidence["title_key"] = normalized_title(canonical["title"]) if canonical is not None else evidence["original"]["title_key"]
        evidence["correction"] = {
            "decision": decision,
            "episodes": episodes,
            "id": f"{item['match_id']}:{item['revision'] + 1}",
            "supersedes": sorted(set(sources) | set(previous.get("supersedes", []))),
        }
        if companion:
            evidence["correction"]["companion"] = True
        item.update(
            decision=decision,
            media_type=media_type,
            tmdb_id=tmdb_id,
            episodes=episodes,
            confidence=1.0 if canonical is not None and not classification else 0.0,
            group_key=group_key(canonical, item["match_id"]),
            revision=item["revision"] + 1,
        )
        await self._apply_match(tx, item, increment=True)
        await self._sync_inventory(tx, item)
        if cascade:
            await self._correct_subtitles(tx, item, "manual" if canonical else decision, canonical)
        return match_view(await tx.fetchone(_MATCH_VIEW + " WHERE m.match_id=?", (item["match_id"],)))

    async def _apply_match(self, tx: SqlTransaction, row: dict, *, increment: bool) -> None:
        await tx.execute(
            """UPDATE mw_media_matches SET media_type=?,tmdb_id=?,episodes_json=?,confidence=?,decision=?,group_key=?,evidence_json=?,revision=revision+?
               WHERE analysis_id=? AND match_id=?""",
            (
                row["media_type"],
                row["tmdb_id"],
                _json(row["episodes"]),
                row["confidence"],
                row["decision"],
                row["group_key"],
                _json(row["evidence"]),
                int(increment),
                row["analysis_id"],
                row["match_id"],
            ),
        )

    async def _after_correction(self, tx: SqlTransaction, analysis: Row) -> int:
        analysis_id = analysis["analysis_id"]
        await self._summarize(tx, analysis_id, json.loads(analysis["summary_json"])["mode"])
        await tx.execute("UPDATE mw_analyses SET revision=revision+1,confirmed_revision=NULL WHERE analysis_id=?", (analysis_id,))
        await tx.execute(
            "UPDATE mw_plans SET state='stale',revision=revision+1 WHERE analysis_id=? AND state IN ('building','ready')",
            (analysis_id,),
        )
        return analysis["revision"] + 1

    async def _sync_inventory(self, tx: SqlTransaction, match: dict) -> None:
        await tx.execute("DELETE FROM mw_episode_files WHERE match_id=?", (match["match_id"],))
        if match["evidence"].get("kind") != "video":
            return
        target = match.get("organization_target")
        metadata = target if target else match["metadata"]
        verified = await tx.fetchone(
            """SELECT verified_at_ms FROM mw_cloud_files
               WHERE binding_id=? AND file_id=? AND state='present' AND verified_at_ms IS NOT NULL
                 AND is_dir=0 AND parent_id=? AND name=? AND size=? AND sha1 IS ?
                 AND (? OR modified_at_ms IS ?)""",
            (
                metadata["binding_id"],
                metadata["file_id"],
                metadata["parent_id"],
                metadata["name"],
                metadata["size"],
                metadata.get("sha1"),
                target is not None,
                metadata.get("modified_at_ms"),
            ),
        )
        if verified is None:
            return
        await tx.execute("DELETE FROM mw_episode_files WHERE binding_id=? AND file_id=?", (metadata["binding_id"], metadata["file_id"]))
        if match["decision"] not in _RESOLVED:
            return
        episodes = match["episodes"] if match["media_type"] == "tv" else [{"season": -1, "episode": -1}]
        for episode in episodes:
            await tx.execute(
                """INSERT INTO mw_episode_files (binding_id,file_id,media_type,tmdb_id,season,episode,match_id,verified_at_ms)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    metadata["binding_id"],
                    metadata["file_id"],
                    match["media_type"],
                    match["tmdb_id"],
                    episode["season"],
                    episode["episode"],
                    match["match_id"],
                    verified["verified_at_ms"],
                ),
            )

    async def record_organization_in(
        self,
        tx: SqlTransaction,
        analysis_id: str,
        match_id: str,
        state: str,
        target: dict | None = None,
    ) -> None:
        if state not in _ORG_STATES or state == "confirmed" and target is None or target is not None and state not in {"confirmed", "partial"}:
            raise _error("VALIDATION_ERROR", "整理状态与目标回执不一致")
        row = await tx.fetchone(_MATCH_VIEW + " WHERE m.analysis_id=? AND m.match_id=?", (analysis_id, match_id))
        if row is None:
            raise _error("NOT_FOUND", "媒体文件识别不存在")
        if target is not None and target.get("binding_id") != row["binding_id"]:
            raise _error("VALIDATION_ERROR", "整理目标必须保留分析绑定")
        item = match_view(row)
        organization = {"state": state, "target": target if state == "confirmed" else None}
        if state == "partial" and target is not None:
            organization["observed_target"] = target
        await tx.execute(
            """UPDATE mw_media_matches SET evidence_json=json_set(evidence_json,'$.organization',json(?)) WHERE analysis_id=? AND match_id=?""",
            (_json(organization), analysis_id, match_id),
        )
        if item["organization_state"] != state:
            await tx.execute(
                """UPDATE mw_analyses SET summary_json=json_set(
                       summary_json,'$.organization_revision',coalesce(json_extract(summary_json,'$.organization_revision'),0)+1)
                   WHERE analysis_id=?""",
                (analysis_id,),
            )
        if state == "confirmed":
            item["organization_target"] = target
            await self._sync_inventory(tx, item)

    async def inventory(self, binding_id: str, media_type: str, tmdb_id: int, *, limit: int = 1000) -> list[dict]:
        """Return verified materialized candidates for the consumer's current policy and root check."""
        rows = await self.db.fetchall(
            """WITH candidates AS (
                 SELECT ep.*,f.parent_id,f.name,f.size,f.sha1,f.modified_at_ms,f.verified_at_ms AS current_verified_at_ms,m.evidence_json,
                        coalesce(json_extract(m.evidence_json,'$.organization.target'),e.metadata_json) AS expected_metadata
                 FROM mw_episode_files ep JOIN mw_cloud_files f USING(binding_id,file_id)
                 LEFT JOIN mw_media_matches m ON m.match_id=ep.match_id
                 LEFT JOIN mw_analyses a ON a.analysis_id=m.analysis_id
                 LEFT JOIN mw_snapshot_entries e ON e.snapshot_id=a.snapshot_id AND e.binding_id=m.binding_id AND e.file_id=m.file_id
                 WHERE ep.binding_id=? AND ep.media_type=? AND ep.tmdb_id=? AND f.state='present' AND f.verified_at_ms>=ep.verified_at_ms
               )
               SELECT * FROM candidates WHERE current_verified_at_ms=verified_at_ms OR (
                 file_id=json_extract(expected_metadata,'$.file_id') AND parent_id=json_extract(expected_metadata,'$.parent_id')
                 AND name=json_extract(expected_metadata,'$.name') AND size=json_extract(expected_metadata,'$.size')
                 AND sha1 IS json_extract(expected_metadata,'$.sha1') AND modified_at_ms IS json_extract(expected_metadata,'$.modified_at_ms')
               )
               ORDER BY season,episode,file_id LIMIT ?""",
            (binding_id, media_type, tmdb_id, limit),
        )
        result = []
        for row in rows:
            item = dict(row)
            evidence = item.pop("evidence_json")
            item.pop("expected_metadata")
            item.pop("current_verified_at_ms")
            item["evidence"] = json.loads(evidence) if evidence else None
            result.append(item)
        return result
