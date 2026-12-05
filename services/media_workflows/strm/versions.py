"""Reject retries whose frozen STRM ownership was superseded by an edit."""

import json

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.stores.strm import StrmStore


def stale():
    return MediaWorkflowError("PLAN_STALE", "STRM 任务或路径映射已修改，请从当前配置新建运行")


async def validate_retry(tx, job):
    args = json.loads(job["input_json"])
    if job["kind"] == "strm.task":
        current = await tx.fetchone("SELECT revision,archived FROM mw_strm_tasks WHERE task_id=?", (job["subject_ref"],))
        if current is None or current["archived"] or args.get("task_revision", current["revision"]) != current["revision"]:
            raise stale()
        profiles = args["profiles"]
    elif job["kind"] == "library.scan" and args.get("strm_followup"):
        profiles = [args["strm_followup"]]
    elif job["kind"] in {"strm.generate", "strm.repair", "strm.cleanup_preview"} and args.get("profile"):
        profiles = [args]
    else:
        return
    for item in profiles:
        frozen = item["profile"]
        current = await tx.fetchone("SELECT revision,archived_at_ms FROM mw_strm_profiles WHERE profile_id=?", (frozen["profile_id"],))
        if current is None or current["archived_at_ms"] is not None or current["revision"] != frozen["revision"]:
            raise stale()
        if "mappings" in item:
            current_mappings = await StrmStore.mappings(tx, frozen)
            if sorted(current_mappings, key=lambda item: item["profile_id"]) != sorted(item["mappings"], key=lambda item: item["profile_id"]):
                raise stale()
