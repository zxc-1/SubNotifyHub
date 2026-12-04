"""Recover the schedule review recorded by an older import commit."""

from services.media_workflows.db import Db, SqlTransaction


async def imported_schedule_review(db: Db | SqlTransaction, kind: str, local_id: str) -> str | None:
    row = await db.fetchone(
        """SELECT json_extract(preview_row.value,'$.schedule_report.reason') AS reason
           FROM mw_legacy_links link
           JOIN mw_jobs committed ON committed.kind='legacy.import'
           JOIN json_each(committed.result_json,'$.mappings') mapping ON json_extract(mapping.value,'$.local_id')=link.local_id
           JOIN mw_job_steps preview ON preview.job_id=json_extract(committed.input_json,'$.import_id')
               AND preview.step_key='legacy_preview'
               AND json_extract(preview.checkpoint_json,'$.document.source_instance_id')=link.source_instance_id
           JOIN json_each(preview.checkpoint_json,'$.document.rows') preview_row
               ON json_extract(preview_row.value,'$.kind')=link.entity_kind
               AND json_extract(preview_row.value,'$.external_id')=link.external_id
               AND json_extract(preview_row.value,'$.digest')=link.payload_digest
           WHERE link.entity_kind=? AND link.local_id=?
           ORDER BY committed.created_at_ms,committed.job_id LIMIT 1""",
        (kind, local_id),
    )
    if row is not None:
        return row["reason"]
    linked = await db.fetchone("SELECT 1 FROM mw_legacy_links WHERE entity_kind=? AND local_id=?", (kind, local_id))
    return "LEGACY_PREVIEW_UNAVAILABLE" if linked else None
