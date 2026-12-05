"""Store immutable preview inputs and durable, individually identified actions."""

import hashlib
import hmac
import json
from collections import Counter
from collections.abc import Sequence
from sqlite3 import Row
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import PlanAction
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import wall_time_ms

DEFAULT_TTL_MS = 24 * 60 * 60 * 1000
# A partial legacy attempt could drop its unread page before retry. A failed read kept the last accepted page.
COMPLETE_SHARE_MANIFEST_SQL = """json_extract(s.checkpoint_json,'$.complete')=1 AND (
    j.attempt_no=1 OR json_type(s.checkpoint_json,'$.attempt_no')='integer'
    OR (SELECT count(*) FROM mw_job_attempts a WHERE a.job_id=j.job_id AND a.attempt_no<j.attempt_no
        AND a.outcome='failed')=j.attempt_no-1)"""
_ACTION_KINDS = {
    "organize": {"mkdir", "rename", "move", "copy", "skip"},
    "strm": {"write_strm", "relocate_strm", "skip"},
    "strm_cleanup": {"remove_strm", "skip"},
    "strm_adopt": {"adopt_strm", "skip"},
    "share_receive": {"mkdir", "receive", "skip"},
}
_PLAN_VIEW = """
    SELECT p.*, build.owner_key, execution.job_id AS execution_job_id, execution.state AS execution_state,
           execution.error_code AS execution_error_code
    FROM mw_plans p JOIN mw_jobs build ON build.job_id=p.job_id
    LEFT JOIN mw_jobs execution ON execution.kind='plan.execute' AND execution.dedupe_key='plan.execute:'||p.plan_id
    WHERE p.plan_id=? AND build.owner_key=?
"""


def assert_plan_fresh(*, revision: int, expected_revision: int, digest: str, expected_digest: str, expires_at_ms: int, now_ms: int) -> None:
    if revision != expected_revision or not hmac.compare_digest(digest.encode(), expected_digest.encode()) or now_ms >= expires_at_ms:
        raise MediaWorkflowError("PLAN_STALE", "计划已变化或过期，请重新预览")


def execution_key(plan_id: str) -> str:
    return f"plan.execute:{plan_id}"


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _action_rows(kind: str, actions: Sequence[PlanAction]) -> list[tuple]:
    rows = []
    seen_ids: set[str] = set()
    operation_keys: set[str] = set()
    previous_ordinal = -1
    for action in sorted(actions, key=lambda action: action.ordinal):
        if (
            action.kind not in _ACTION_KINDS[kind]
            or action.ordinal <= previous_ordinal
            or action.action_id in seen_ids
            or action.operation_key in operation_keys
            or not seen_ids.issuperset(action.depends_on)
        ):
            raise MediaWorkflowError("VALIDATION_ERROR", "计划动作、顺序或依赖无效")
        rows.append(
            (
                action.action_id,
                action.ordinal,
                action.kind,
                _canonical(action.depends_on),
                _canonical({"file_ref": action.file_ref, "before": action.before}),
                _canonical(action.after),
                action.operation_key,
            )
        )
        seen_ids.add(action.action_id)
        operation_keys.add(action.operation_key)
        previous_ordinal = action.ordinal
    return rows


def _view(row: Row) -> dict:
    plan = dict(row)
    plan.update(json.loads(plan.pop("input_json")))
    execution_state = plan.pop("execution_state")
    execution_error = plan.pop("execution_error_code")
    if plan["state"] == "executing":
        if execution_error == "PLAN_STALE" and execution_state in {"failed", "waiting_review"}:
            plan["state"] = "stale"
        else:
            # Derive the final view from the same Job that commits execution results.
            plan["state"] = {
                "succeeded": "complete",
                "partial_success": "partial",
                "failed": "partial",
                "cancelled": "cancelled",
            }.get(execution_state, "executing")
    return plan


def _action_view(row: Row) -> dict:
    action = dict(row)
    action.update(json.loads(action.pop("before_json")))
    action["after"] = json.loads(action.pop("after_json"))
    action["depends_on"] = json.loads(action.pop("depends_on_json"))
    return action


class PlanStore:
    def __init__(self, db: Db) -> None:
        self.db = db

    async def create_in(
        self,
        tx: SqlTransaction,
        *,
        job_id: str,
        kind: str,
        binding_id: str,
        config_revision: int,
        inputs: dict,
        actions: Sequence[PlanAction],
        snapshot_id: str | None = None,
        analysis_id: str | None = None,
        share_analysis_job_id: str | None = None,
        conflicts: Sequence[dict] = (),
        expires_at_ms: int | None = None,
    ) -> str:
        if kind not in _ACTION_KINDS:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "不支持该计划类型")
        if share_analysis_job_id is not None:
            owned_share = await tx.fetchone(
                """SELECT 1 FROM mw_jobs share JOIN mw_jobs build ON build.owner_key=share.owner_key
                    WHERE share.kind='share.analyze' AND share.job_id=? AND build.job_id=?""",
                (share_analysis_job_id, job_id),
            )
            if owned_share is None:
                raise MediaWorkflowError("NOT_FOUND", "分享分析不存在")

        existing = await tx.fetchone("SELECT plan_id,digest,expires_at_ms FROM mw_plans WHERE job_id=? AND kind=?", (job_id, kind))
        now = wall_time_ms()
        if expires_at_ms is None:
            expires_at_ms = existing["expires_at_ms"] if existing else now + DEFAULT_TTL_MS
        rows = _action_rows(kind, actions)
        document = {
            "inputs": inputs,
            "conflicts": list(conflicts),
            "summary": {"total_actions": len(rows), "counts_by_kind": dict(Counter(row[2] for row in rows))},
        }
        digest = hashlib.sha256(
            _canonical(
                {
                    "kind": kind,
                    "binding_id": binding_id,
                    "config_revision": config_revision,
                    "snapshot_id": snapshot_id,
                    "analysis_id": analysis_id,
                    "share_analysis_job_id": share_analysis_job_id,
                    "expires_at_ms": expires_at_ms,
                    "document": document,
                    "actions": rows,
                }
            ).encode()
        ).hexdigest()
        if existing:
            if existing["digest"] != digest:
                raise MediaWorkflowError("PLAN_STALE", "同一预览任务已保存不同的计划")
            return existing["plan_id"]

        plan_id = uuid4().hex
        await tx.execute(
            """INSERT INTO mw_plans(plan_id,kind,job_id,analysis_id,snapshot_id,binding_id,config_revision,
                input_json,share_analysis_job_id,digest,state,expires_at_ms,created_at_ms)
               VALUES(?,?,?,?,?,?,?,?,?,?,'ready',?,?)""",
            (
                plan_id,
                kind,
                job_id,
                analysis_id,
                snapshot_id,
                binding_id,
                config_revision,
                _canonical(document),
                share_analysis_job_id,
                digest,
                expires_at_ms,
                now,
            ),
        )
        for action_id, ordinal, action_kind, depends, before, after, operation_key in rows:
            await tx.execute(
                """INSERT INTO mw_plan_actions(plan_id,action_id,ordinal,kind,depends_on_json,before_json,after_json,operation_key,state)
                   VALUES(?,?,?,?,?,?,?,?,'pending')""",
                (plan_id, action_id, ordinal, action_kind, depends, before, after, operation_key),
            )
        return plan_id

    async def get_in(self, tx: SqlTransaction, plan_id: str, owner_key: str = "library:default") -> dict:
        row = await tx.fetchone(_PLAN_VIEW, (plan_id, owner_key))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "计划不存在")
        return _view(row)

    async def get(self, plan_id: str, owner_key: str = "library:default") -> dict:
        async with self.db.transaction() as tx:
            return await self.get_in(tx, plan_id, owner_key)

    async def actions(self, plan_id: str, *, limit: int = 50, cursor: str | None = None, owner_key: str = "library:default") -> dict:
        if not 1 <= limit <= 200:
            raise MediaWorkflowError("VALIDATION_ERROR", "每页动作数量必须为 1–200")
        ordinal = -1
        if cursor is not None:
            plan_key, _, raw_ordinal = cursor.partition(":")
            if plan_key != plan_id or not raw_ordinal.isascii() or not raw_ordinal.isdecimal() or len(raw_ordinal) > 19:
                raise MediaWorkflowError("INVALID_CURSOR", "无效的计划动作游标")
            ordinal = int(raw_ordinal)
            if ordinal > 2**63 - 1:
                raise MediaWorkflowError("INVALID_CURSOR", "无效的计划动作游标")

        async with self.db.transaction() as tx:
            await self.get_in(tx, plan_id, owner_key)
            rows = await tx.fetchall(
                """SELECT action_id,ordinal,kind,depends_on_json,before_json,after_json,operation_key,state,error_code
                   FROM mw_plan_actions WHERE plan_id=? AND ordinal>? ORDER BY ordinal LIMIT ?""",
                (plan_id, ordinal, limit + 1),
            )
        return {
            "items": [_action_view(row) for row in rows[:limit]],
            "next_cursor": f"{plan_id}:{rows[limit - 1]['ordinal']}" if len(rows) > limit else None,
        }

    async def start_in(self, tx: SqlTransaction, plan_id: str) -> None:
        if not await tx.execute("UPDATE mw_plans SET state='executing' WHERE plan_id=? AND state='ready'", (plan_id,)):
            raise MediaWorkflowError("PLAN_NOT_READY", "计划尚不可执行")

    async def action_state_in(self, tx: SqlTransaction, plan_id: str, action_id: str, state: str, *, error_code: str | None = None) -> None:
        if state not in {"pending", "dispatched", "confirmed", "failed", "unknown", "skipped"}:
            raise MediaWorkflowError("VALIDATION_ERROR", "无效的计划动作状态")
        updated = await tx.execute("UPDATE mw_plan_actions SET state=?,error_code=? WHERE plan_id=? AND action_id=?", (state, error_code, plan_id, action_id))
        if not updated:
            raise MediaWorkflowError("NOT_FOUND", "计划动作不存在")

    async def assert_sources_in(self, tx: SqlTransaction, plan: dict) -> None:
        """Check local references frozen at preview before dispatching side effects."""
        inputs = plan["inputs"]
        if plan["share_analysis_job_id"] and inputs.get("share_analysis_revision") is not None:
            share = await tx.fetchone(
                f"""SELECT 1 FROM mw_jobs j JOIN mw_job_steps s ON s.job_id=j.job_id AND s.step_key='share_manifest'
                    WHERE j.job_id=? AND j.kind='share.analyze' AND j.owner_key=? AND j.revision=? AND j.state='succeeded'
                      AND {COMPLETE_SHARE_MANIFEST_SQL}""",
                (plan["share_analysis_job_id"], plan["owner_key"], inputs["share_analysis_revision"]),
            )
            if share is None:
                raise MediaWorkflowError("PLAN_STALE", "分享分析版本已变化，请重新预览")
        if plan["snapshot_id"] and inputs.get("snapshot_revision") is not None:
            snapshot = await tx.fetchone(
                """SELECT 1 FROM mw_snapshots s JOIN mw_jobs j ON j.job_id=s.job_id
                    WHERE s.snapshot_id=? AND s.revision=? AND s.binding_id=? AND s.state='complete' AND j.owner_key=?""",
                (plan["snapshot_id"], inputs["snapshot_revision"], plan["binding_id"], plan["owner_key"]),
            )
            if snapshot is None:
                raise MediaWorkflowError("PLAN_STALE", "扫描快照已变化，请重新预览")

        analysis_ref = inputs.get("analysis_ref") or {}
        analysis_id = plan["analysis_id"] or analysis_ref.get("analysis_id")
        analysis_revision = inputs.get("analysis_revision", analysis_ref.get("revision"))
        if analysis_id and analysis_revision is not None:
            analysis = await tx.fetchone(
                """SELECT 1 FROM mw_analyses a JOIN mw_snapshots s ON s.snapshot_id=a.snapshot_id
                    JOIN mw_jobs j ON j.job_id=a.job_id
                    WHERE a.analysis_id=? AND a.revision=? AND a.state='complete' AND s.binding_id=? AND j.owner_key=?""",
                (analysis_id, analysis_revision, plan["binding_id"], plan["owner_key"]),
            )
            if analysis is None:
                raise MediaWorkflowError("PLAN_STALE", "分析版本已变化，请重新预览")

        if inputs.get("profile_id") and inputs.get("profile_revision") is not None:
            profile = await tx.fetchone(
                "SELECT 1 FROM mw_strm_profiles WHERE profile_id=? AND revision=? AND binding_id=? AND archived_at_ms IS NULL",
                (inputs["profile_id"], inputs["profile_revision"], plan["binding_id"]),
            )
            if profile is None:
                raise MediaWorkflowError("PLAN_STALE", "STRM 配置已变化，请重新预览")

        if plan["kind"] == "strm" and (used := inputs.get("used_naming_templates")):
            await self._assert_naming_templates_in(tx, used)
        if plan["kind"] == "organize":
            await self._assert_organization_rules_in(tx, plan)

    @staticmethod
    async def _assert_naming_templates_in(tx: SqlTransaction, used: dict) -> None:
        row = await tx.fetchone(
            """SELECT coalesce(json_extract(c.payload_json,'$.organization'),'{}') FROM mw_runtime_control r
                   JOIN mw_config_versions c ON c.revision=r.active_config_revision WHERE r.singleton=1"""
        )
        active = OrganizationConfig.model_validate_json(row[0]).active_filenames()
        if any(active.get(kind) != pattern for kind, pattern in used.items()):
            raise MediaWorkflowError("PLAN_STALE", "STRM 文件实际使用的命名模板已变化，请重新预览")

    @staticmethod
    async def _assert_organization_rules_in(tx: SqlTransaction, plan: dict) -> None:
        frozen_subscription = await tx.fetchone(
            """SELECT 1 FROM mw_jobs build JOIN mw_jobs parent ON parent.job_id=build.parent_job_id
                     WHERE build.job_id=? AND build.kind='plan.build' AND parent.kind='subscription.run'
                       AND build.owner_key=? AND parent.owner_key=build.owner_key
                       AND build.config_revision=? AND parent.config_revision=build.config_revision""",
            (plan["job_id"], plan["owner_key"], plan["config_revision"]),
        )
        # Subscription runs keep their accepted rules; interactive previews must still match the active rules.
        if frozen_subscription:
            return
        config = await tx.fetchone(
            """SELECT coalesce(json_extract(original.payload_json,'$.organization'),'{}') AS original,
                          coalesce(json_extract(active.payload_json,'$.organization'),'{}') AS active
                     FROM mw_config_versions original CROSS JOIN mw_runtime_control r
                     JOIN mw_config_versions active ON active.revision=r.active_config_revision WHERE original.revision=?""",
            (plan["config_revision"],),
        )
        original = OrganizationConfig.model_validate_json(config["original"]).model_dump(exclude={"default_operation_mode"})
        active = OrganizationConfig.model_validate_json(config["active"]).model_dump(exclude={"default_operation_mode"})
        if original != active:
            raise MediaWorkflowError("PLAN_STALE", "整理配置已变化，请重新预览")
