"""Read the file counts and unsettled operations recorded by each job."""

import json
from collections.abc import Sequence
from sqlite3 import Row

from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.db import SqlTransaction


def apply_file_counts(effects: dict, counts: dict) -> None:
    for name in ("verified_files", "committed_artifacts"):
        value = counts.get(name)
        if type(value) is int and value >= 0:
            effects[name] = value


def _result_counts(row: Row) -> dict[str, int]:
    result = json.loads(row["result_json"]) if row["result_json"] else None
    counts = {}
    if isinstance(result, dict):
        apply_file_counts(counts, result)
    return counts


async def retain_attempt_counts_in(tx: SqlTransaction, row: Row) -> None:
    # A retry clears the previous result. Older jobs may have no other record of reused files.
    counts = _result_counts(row)
    if counts:
        await tx.execute(
            """INSERT INTO mw_job_steps (job_id,step_key,ordinal,state,checkpoint_json,processed,updated_at_ms)
               VALUES (?,?,(SELECT coalesce(max(ordinal)+1,0) FROM mw_job_steps WHERE job_id=?),'confirmed',?,?,?)
               ON CONFLICT(job_id,step_key) DO NOTHING""",
            (
                row["job_id"],
                f"result.{row['attempt_no']}",
                row["job_id"],
                json.dumps({**counts, "unit": "files"}),
                counts.get("verified_files", 0),
                row["updated_at_ms"],
            ),
        )


async def job_effects_in(tx: SqlTransaction, rows: Sequence[Row]) -> dict[str, dict[str, int]]:
    effects = {}
    for row in rows:
        item = {"verified_files": 0, "committed_artifacts": 0, "unknown_operations": 0}
        if row["state"] not in TERMINAL_JOB_STATES | {"waiting_review"}:
            item.update(_result_counts(row))
        effects[row["job_id"]] = item
    if not effects:
        return effects
    ids = (json.dumps(list(effects)),)
    steps = await tx.fetchall(
        """SELECT job_id,
                  coalesce(json_extract(checkpoint_json,'$.verified_files'),json_extract(checkpoint_json,'$.result.verified_files'),
                      CASE WHEN step_key='scan' AND json_extract(checkpoint_json,'$.unit')='files' AND json_type(checkpoint_json,'$.snapshot_id')='text'
                           THEN processed END) AS verified_files,
                  coalesce(json_extract(checkpoint_json,'$.committed_artifacts'),json_extract(checkpoint_json,'$.result.committed_artifacts'),
                      json_extract(checkpoint_json,'$.committed')) AS committed_artifacts
           FROM mw_job_steps WHERE job_id IN (SELECT value FROM json_each(?))
             AND (step_key IN ('scan','verify','write','strm','finalize') OR step_key GLOB 'verify.[0-9]*' OR step_key GLOB 'write.[0-9]*'
                  OR step_key GLOB 'strm.[0-9]*' OR step_key GLOB 'finalize.[0-9]*' OR step_key GLOB 'result.[0-9]*')
           ORDER BY job_id,updated_at_ms,ordinal""",
        ids,
    )
    for step in steps:
        apply_file_counts(effects[step["job_id"]], dict(step))
    receipts = await tx.fetchall(
        """SELECT r.job_id, count(*) FILTER (WHERE r.state IN ('dispatched','unknown')) AS unresolved,
                  count(DISTINCT json_extract(r.receipt_json,'$.artifact_id')) FILTER (
                      WHERE r.kind IN ('write_strm','relocate_strm','adopt_strm')
                        AND (r.state='confirmed' OR json_extract(r.receipt_json,'$.mapped')=1)
                        AND coalesce(json_extract(a.after_json,'$.direction'),'adopt') <> 'rollback'
                  ) AS committed
           FROM mw_operation_receipts r LEFT JOIN mw_plan_actions a ON r.kind='adopt_strm' AND a.operation_key=r.operation_key
           WHERE r.job_id IN (SELECT value FROM json_each(?)) GROUP BY r.job_id""",
        ids,
    )
    for row in receipts:
        item = effects[row["job_id"]]
        item["unknown_operations"] = row["unresolved"]
        # A crash can separate the writer's durable confirmation from its progress checkpoint.
        item["committed_artifacts"] = max(item["committed_artifacts"], row["committed"])
    targets = await tx.fetchall(
        """WITH file_receipts AS (
               SELECT job_id, CASE
                   WHEN kind='offline.add' THEN json_extract(receipt_json,'$.targets')
                   WHEN kind IN ('rapid.transfer','transfer.promote') THEN json_array(json_extract(receipt_json,'$.target'))
                   ELSE json_array(json_extract(receipt_json,'$.entry')) END AS entries
               FROM mw_operation_receipts WHERE job_id IN (SELECT value FROM json_each(?)) AND state='confirmed'
                 AND kind IN ('share.receive','share.destination.move','copy','move','rename','skip','offline.add','rapid.transfer','transfer.promote')
                 AND (kind<>'rapid.transfer' OR json_extract(receipt_json,'$.state')='verified')
           ), files AS (
               SELECT DISTINCT job_id,json_extract(f.value,'$.binding_id') AS binding_id,json_extract(f.value,'$.file_id') AS file_id
               FROM file_receipts JOIN json_each(entries) f
               WHERE f.type='object' AND json_type(f.value,'$.is_dir')='false'
           )
           SELECT job_id,count(*) AS verified FROM files WHERE binding_id<>'' AND file_id<>'' GROUP BY job_id""",
        ids,
    )
    for row in targets:
        item = effects[row["job_id"]]
        item["verified_files"] = max(item["verified_files"], row["verified"])
    return effects
