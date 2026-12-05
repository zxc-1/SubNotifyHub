"""Target capacity checks and shared native download ownership."""

import hashlib
import json

from domain.media_workflows.acquisition import normalize_infohash
from domain.media_workflows.errors import MediaWorkflowError
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.db import Db, SqlTransaction


async def require_free_space(drive: MediaDrivePort, binding_id: str, minimum: int) -> None:
    try:
        available = await drive.free_space_bytes(binding_id)
    except (MediaWorkflowError, OSError):
        raise MediaWorkflowError("TARGET_SPACE_UNKNOWN", "cannot verify available target space", retryable=True) from None
    if type(available) is not int or available < 0:
        raise MediaWorkflowError("TARGET_SPACE_UNKNOWN", "cannot verify available target space", retryable=True)
    if available < minimum:
        raise MediaWorkflowError("TARGET_SPACE_LOW", "available target space is below the subscription threshold")


def offline_operation_key(binding_id: str, infohash: str) -> str:
    pair = json.dumps((binding_id, normalize_infohash(infohash)), separators=(",", ":"))
    return "offline_" + hashlib.sha256(pair.encode()).hexdigest()


class AcquisitionOperations:
    def __init__(self, db: Db) -> None:
        self.db = db

    async def minimum_free_bytes(self, job_id: str) -> int | None:
        # A shared download uses the strictest active subscriber. If all have finished,
        # a manual retry still respects the policies that originally authorized it.
        row = await self.db.fetchone(
            """SELECT CASE WHEN json_extract(j.input_json,'$.subscription.policy.space_guard.enabled') THEN
                         json_extract(j.input_json,'$.subscription.policy.space_guard.min_free_bytes') END AS minimum
               FROM mw_job_steps s JOIN mw_jobs j USING(job_id)
               WHERE s.step_key='offline_dependencies' AND j.kind='subscription.run'
                 AND EXISTS (SELECT 1 FROM json_each(s.checkpoint_json,'$.dependency_job_ids') WHERE value=?)
               ORDER BY (j.state IN ('succeeded','failed','partial_success','cancelled','cancel_requested')), minimum DESC LIMIT 1""",
            (job_id,),
        )
        return row["minimum"] if row else None

    async def find(self, binding_id: str, infohash: str, *, tx: SqlTransaction | None = None) -> dict | None:
        executor = tx or self.db
        operation = offline_operation_key(binding_id, infohash)
        row = await executor.fetchone(
            "SELECT job_id,owner_key,state,revision,error_code,input_json,result_json FROM mw_jobs WHERE kind='acquisition.offline' AND dedupe_key=?",
            (operation,),
        )
        if row is None:
            return None
        result = dict(row)
        result["input"] = json.loads(result.pop("input_json"))
        result["result"] = json.loads(result.pop("result_json") or "null")
        return result
