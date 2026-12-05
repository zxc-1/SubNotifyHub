"""Owner-scoped subscription definitions and durable batch leaves."""

from __future__ import annotations

import json
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import timestamp
from services.media_workflows.stores.legacy_links import imported_schedule_review

ACTIVE_RUN_STATES = "'queued','running','waiting_retry','waiting_external','waiting_review','reconciling','cancel_requested'"
_ROW_VIEW = """SELECT s.*, j.job_id AS latest_job_id, j.result_json AS latest_result,
       j.error_code AS latest_error, j.state AS latest_job_state, j.created_at_ms AS last_run_at_ms,
       p.enabled AS schedule_enabled,p.cron,p.timezone,
       CASE WHEN s.lifecycle='active' AND p.enabled=1 AND p.next_run_at_ms>=0 AND
                  (SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1)=0 THEN p.next_run_at_ms END AS next_run_at_ms,
       (SELECT count(*) FROM mw_subscription_items i WHERE i.subscription_id=s.subscription_id AND acquisition_state<>'waiting') AS wanted,
       (SELECT count(*) FROM mw_subscription_items i WHERE i.subscription_id=s.subscription_id AND acquisition_state='verified') AS verified,
       (SELECT count(*) FROM mw_subscription_items i WHERE i.subscription_id=s.subscription_id AND acquisition_state='unknown') AS unknown,
       (SELECT count(*) FROM mw_subscription_items i WHERE i.subscription_id=s.subscription_id AND artifact_state='committed') AS strm_committed
    FROM mw_subscriptions s
    LEFT JOIN mw_schedules p ON p.subject_type='subscription' AND p.subject_id=s.subscription_id
    LEFT JOIN mw_jobs j ON j.job_id=(SELECT m.job_id FROM mw_jobs m WHERE kind='subscription.run'
        AND m.subject_ref=s.subscription_id AND m.owner_key=s.owner_key ORDER BY m.created_at_ms DESC,m.job_id DESC LIMIT 1)"""


def json_value(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _view(row, *, private: bool = False) -> dict:
    item = dict(row)
    item["target"] = {"binding_id": item.pop("binding_id"), "root_id": item.pop("target_root_id")}
    item["selection"] = json.loads(item.pop("selection_json"))
    item["policy"] = json.loads(item.pop("policy_json"))
    if "legacy_schedule_review" in item["policy"]:
        review = item["policy"].pop("legacy_schedule_review")
        if private:
            item["legacy_schedule_review"] = review
    sources = json.loads(item.pop("manual_sources_json"))
    if private:
        item["manual_sources"] = sources
    item["schedule"] = {
        "enabled": item["policy"].get("schedule_enabled", bool(item.pop("schedule_enabled"))),
        "cron": item.pop("cron") or "0 */6 * * *",
        "timezone": item.pop("timezone") or "Asia/Shanghai",
    }
    item["policy"].pop("schedule_enabled", None)
    result = json.loads(item.pop("latest_result") or "{}")
    item["last_outcome"] = result.get("outcome") or item.pop("latest_error")
    item.pop("latest_error", None)
    item["progress"] = {name: item.pop(name) for name in ("wanted", "verified", "unknown", "strm_committed")}
    if item["completion"] == "unknown":
        item["progress"]["wanted"] = None
    for key in ("created", "updated", "last_run", "next_run", "last_saved"):
        item[key + "_at"] = timestamp(item.pop(key + "_at_ms"))
    return item


class SubscriptionStore:
    def __init__(self, db: Db) -> None:
        self.db = db

    async def record_delivery_in(self, tx, subscription_id, received, artifacts):
        for episode, file in received.items():
            stamp = file["received_at_ms"]
            binding, file_id = file["binding_id"], file["file_id"]
            identity = {key: file.get(key) for key in ("binding_id", "file_id", "parent_id", "name", "size", "sha1", "modified_at_ms", "quality")}
            await tx.execute(
                """INSERT INTO mw_subscription_deliveries(subscription_id,season,episode,binding_id,file_id,identity_json,artifact_id,saved_at_ms)
                   VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(subscription_id,season,episode,binding_id,file_id) DO UPDATE SET
                   artifact_id=coalesce(excluded.artifact_id,mw_subscription_deliveries.artifact_id),
                   identity_json=excluded.identity_json,saved_at_ms=max(saved_at_ms,excluded.saved_at_ms)""",
                (subscription_id, episode.season, episode.episode, binding, file_id, json_value(identity), artifacts.get(file_id), stamp),
            )
        if received:
            latest = max(file["received_at_ms"] for file in received.values())
            await tx.execute(
                "UPDATE mw_subscriptions SET last_saved_at_ms=max(coalesce(last_saved_at_ms,?),?) WHERE subscription_id=?",
                (latest, latest, subscription_id),
            )

    async def record_artwork_in(
        self, tx: SqlTransaction, subscription_id: str, *, poster_path: str | None, backdrop_path: str | None, year: int | None
    ) -> None:
        """Store what TMDB returned this round; revision and updated_at stay, so an edit in progress never conflicts with it."""
        await tx.execute(
            """UPDATE mw_subscriptions SET poster_path=?,backdrop_path=?,year=?
               WHERE subscription_id=? AND (poster_path IS NOT ? OR backdrop_path IS NOT ? OR year IS NOT ?)""",
            (poster_path, backdrop_path, year, subscription_id, poster_path, backdrop_path, year),
        )

    async def compatibility_id(self, identifier: str, owner: str) -> str:
        rows = await self.db.fetchall(
            """SELECT subscription_id FROM mw_subscriptions WHERE subscription_id=? AND owner_key=?
               UNION
               SELECT s.subscription_id FROM mw_legacy_links l JOIN mw_subscriptions s ON s.subscription_id=l.local_id
               WHERE l.entity_kind='subscription' AND l.external_id=? AND s.owner_key=? LIMIT 2""",
            (identifier, owner, identifier, owner),
        )
        if not rows:
            raise MediaWorkflowError("NOT_FOUND", "找不到该订阅或已导入的旧标识")
        if len(rows) > 1:
            raise MediaWorkflowError("SUBSCRIPTION_AMBIGUOUS", "旧标识对应多个订阅，请从当前订阅列表重新选择")
        return rows[0]["subscription_id"]

    async def get(self, subscription_id: str, owner_key: str, *, tx: SqlTransaction | None = None, private: bool = False) -> dict:
        row = await (tx or self.db).fetchone(
            _ROW_VIEW + " WHERE s.subscription_id=? AND s.owner_key=?",
            (subscription_id, owner_key),
        )
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "subscription was not found")
        item = _view(row, private=private)
        if private and item["created_origin"] == "import" and "legacy_schedule_review" not in item:
            item["legacy_schedule_review"] = await imported_schedule_review(tx or self.db, "subscription", subscription_id)
        return item

    async def list(
        self,
        owner_key: str,
        *,
        title: str | None = None,
        lifecycle: str | None = None,
        media_type: str | None = None,
        binding_id: str | None = None,
        progress: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> dict:
        if not 1 <= limit <= 200:
            raise MediaWorkflowError("VALIDATION_ERROR", "invalid subscription page size")
        conditions = """
            s.owner_key=? AND ((? IS NULL AND s.lifecycle<>'archived') OR s.lifecycle=?)
            AND (? IS NULL OR s.media_type=?) AND (? IS NULL OR s.binding_id=?)
            AND (? IS NULL OR instr(lower(s.title),lower(?))>0 OR instr(lower(s.display_name),lower(?))>0)"""
        parameters = (owner_key, lifecycle, lifecycle, media_type, media_type, binding_id, binding_id, title, title, title)
        if progress is not None:
            conditions += """
                AND CASE WHEN s.completion<>'unknown'
                    AND EXISTS (SELECT 1 FROM mw_subscription_items i WHERE i.subscription_id=s.subscription_id)
                    AND NOT EXISTS (SELECT 1 FROM mw_subscription_items i WHERE i.subscription_id=s.subscription_id AND i.acquisition_state<>'verified')
                    THEN 'complete' ELSE 'incomplete' END=?"""
            parameters += (progress,)
        rows = await self.db.fetchall(
            _ROW_VIEW + f" WHERE {conditions} AND s.subscription_id>? ORDER BY s.subscription_id LIMIT ?",
            (*parameters, cursor or "", limit + 1),
        )
        total = await self.db.fetchone(f"SELECT count(*) FROM mw_subscriptions s WHERE {conditions}", parameters)
        return {
            "items": [_view(row) for row in rows[:limit]],
            "total": total[0],
            "next_cursor": rows[limit - 1]["subscription_id"] if len(rows) > limit else None,
        }

    async def find_in(self, tx: SqlTransaction, owner_key: str, data: dict) -> str | None:
        target = data["target"]
        row = await tx.fetchone(
            """SELECT subscription_id FROM mw_subscriptions WHERE owner_key=? AND media_type=? AND tmdb_id=? AND
               binding_id=? AND target_root_id=? AND variant=?""",
            (owner_key, data["media_type"], data["tmdb_id"], target["binding_id"], target["root_id"], data["variant"]),
        )
        return row[0] if row else None

    async def insert_in(self, tx: SqlTransaction, owner_key: str, actor: str, origin: str, data: dict, now: int) -> str:
        subscription_id = uuid4().hex
        target = data["target"]
        policy = {**data["policy"], "schedule_enabled": data["schedule"]["enabled"]}
        if origin == "import":
            policy["legacy_schedule_review"] = data.get("legacy_schedule_review")
        await tx.execute(
            """INSERT INTO mw_subscriptions(subscription_id,owner_key,created_by,created_origin,media_type,tmdb_id,
               title,display_name,binding_id,target_root_id,variant,selection_json,policy_json,strm_profile_id,lifecycle,
               completion,created_at_ms,updated_at_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'unknown',?,?)""",
            (
                subscription_id,
                owner_key,
                actor,
                origin,
                data["media_type"],
                data["tmdb_id"],
                data["title"],
                data.get("display_name"),
                target["binding_id"],
                target["root_id"],
                data["variant"],
                json_value(data["selection"]),
                json_value(policy),
                data.get("strm_profile_id"),
                data["lifecycle"],
                now,
                now,
            ),
        )
        return subscription_id

    async def replace_in(self, tx: SqlTransaction, subscription_id: str, owner_key: str, data: dict, now: int) -> None:
        target = data["target"]
        policy = {**data["policy"], "schedule_enabled": data["schedule"]["enabled"]}
        if "legacy_schedule_review" in data:
            policy["legacy_schedule_review"] = data["legacy_schedule_review"]
        await tx.execute(
            """UPDATE mw_subscriptions SET title=?,display_name=?,binding_id=?,target_root_id=?,variant=?,selection_json=?,
               policy_json=?,strm_profile_id=?,lifecycle=?,completion=?,updated_at_ms=?,revision=revision+1
               WHERE subscription_id=? AND owner_key=?""",
            (
                data["title"],
                data.get("display_name"),
                target["binding_id"],
                target["root_id"],
                data["variant"],
                json_value(data["selection"]),
                json_value(policy),
                data.get("strm_profile_id"),
                data["lifecycle"],
                data.get("completion", "unknown"),
                now,
                subscription_id,
                owner_key,
            ),
        )

    async def sources_in(self, tx: SqlTransaction, subscription_id: str, owner_key: str, sources: list[dict], now: int) -> None:
        await tx.execute(
            """UPDATE mw_subscriptions SET manual_sources_json=?,updated_at_ms=?,revision=revision+1
               WHERE subscription_id=? AND owner_key=?""",
            (json_value(sources), now, subscription_id, owner_key),
        )

    async def record_source_validation(
        self,
        subscription_id: str,
        owner_key: str,
        source_id: str,
        expected_source_revision: int,
        *,
        state: str,
        checked_at_ms: int,
        next_check_at_ms: int | None,
        reason: str | None = None,
    ) -> bool:
        if state not in {"valid", "invalid", "transient", "unchecked"}:
            raise MediaWorkflowError("VALIDATION_ERROR", "invalid manual source validation result")
        async with self.db.transaction() as tx:
            item = await self.get(subscription_id, owner_key, tx=tx, private=True)
            sources = item["manual_sources"]
            for entry in sources:
                if entry["source_id"] == source_id and entry["revision"] == expected_source_revision:
                    if (entry.get("checked_at_ms") or 0) > checked_at_ms:
                        return False
                    entry.update(validation_state=state, checked_at_ms=checked_at_ms, next_check_at_ms=next_check_at_ms, reason=reason)
                    await tx.execute(
                        "UPDATE mw_subscriptions SET manual_sources_json=? WHERE subscription_id=? AND owner_key=?",
                        (json_value(sources), subscription_id, owner_key),
                    )
                    return True
            return False

    async def active_run_in(self, tx: SqlTransaction, subscription_id: str, owner_key: str):
        return await tx.fetchone(
            f"""SELECT job_id,state,attempt_no,revision FROM mw_jobs WHERE subject_ref=? AND owner_key=?
                AND kind='subscription.run' AND state IN ({ACTIVE_RUN_STATES})""",
            (subscription_id, owner_key),
        )

    @staticmethod
    def revision(item: dict, expected_revision: int | None) -> None:
        if expected_revision is not None and item["revision"] != expected_revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "subscription revision changed", details={"current_revision": item["revision"]})

    async def items(
        self,
        subscription_id: str,
        owner_key: str,
        *,
        season: int | None = None,
        acquisition_state: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> dict:
        await self.get(subscription_id, owner_key)
        if cursor is not None:
            try:
                last_season, last_episode = (int(value) for value in cursor.split(":"))
            except (ValueError, TypeError):
                raise MediaWorkflowError("INVALID_CURSOR", "invalid subscription item cursor") from None
        else:
            last_season, last_episode = -2, -2
        rows = await self.db.fetchall(
            """SELECT * FROM mw_subscription_items WHERE subscription_id=? AND (? IS NULL OR season=?)
               AND (? IS NULL OR acquisition_state=?) AND (season,episode)>(?,?)
               ORDER BY season,episode LIMIT ?""",
            (subscription_id, season, season, acquisition_state, acquisition_state, last_season, last_episode, limit + 1),
        )
        items = []
        for row in rows[:limit]:
            item = dict(row)
            for name in ("expected_air_at", "verified_at"):
                item[name] = timestamp(item.pop(name + "_ms"))
            items.append(item)
        return {"items": items, "next_cursor": f"{rows[limit - 1]['season']}:{rows[limit - 1]['episode']}" if len(rows) > limit else None}

    async def freeze_batch_in(self, tx: SqlTransaction, job_id: str, owner: str, now: int) -> None:
        await tx.execute(
            """INSERT INTO mw_job_steps(job_id,step_key,ordinal,state,checkpoint_json,updated_at_ms)
               SELECT ?,'subscription:'||subscription_id,row_number() OVER(ORDER BY subscription_id)-1,'pending',
               json_object('subscription_id',subscription_id,'observed_revision',revision),?
               FROM mw_subscriptions WHERE owner_key=? AND lifecycle='active'""",
            (job_id, now, owner),
        )

    async def batch_items(self, batch_id: str, owner_key: str, *, cursor: int = -1, limit: int = 50, pending: bool = False) -> dict:
        job = await self.db.fetchone(
            "SELECT 1 FROM mw_jobs WHERE job_id=? AND owner_key=? AND kind='subscription.batch_run'",
            (batch_id, owner_key),
        )
        if job is None:
            raise MediaWorkflowError("NOT_FOUND", "subscription batch was not found")
        rows = await self.db.fetchall(
            """SELECT ordinal,step_key,checkpoint_json FROM mw_job_steps WHERE job_id=? AND ordinal>?
               AND (?=0 OR state='pending') AND step_key LIKE 'subscription:%' ORDER BY ordinal LIMIT ?""",
            (batch_id, cursor, int(pending), limit + 1),
        )
        return {
            "items": [{**json.loads(row["checkpoint_json"]), "step_key": row["step_key"]} for row in rows[:limit]],
            "next_cursor": rows[limit - 1]["ordinal"] if len(rows) > limit else None,
        }
