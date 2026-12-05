from dataclasses import replace

import pytest

from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from tests.unit.media_workflows.test_jobs import command

pytestmark = pytest.mark.asyncio


async def test_queue_and_history_show_frozen_names_and_business_types_after_reopen(tmp_path):
    path = tmp_path / "display.db"
    await apply_migrations(path)
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 100)
    cases = [
        ("subscription.run", {"subscription": {"display_name": "我的剧集", "title": "原标题"}}, "我的剧集", "subscription"),
        ("automation.run", {"definition": {"name": "每日转存", "kind": "auto_save", "notify": False}}, "每日转存", "auto_save"),
        ("automation.run", {"definition": {"name": "定时整理", "kind": "organize", "notify": False}}, "定时整理", "organize"),
        ("strm.generate", {"profile": {"name": "电影映射"}}, "电影映射", "strm"),
        ("library.scan", {"strm_followup": {"profile": {"name": "多集映射"}}}, "多集映射", "strm"),
        ("telegram.command", {"name": "签到", "notify_enabled": False}, "签到", "telegram_command"),
    ]
    created = []
    try:
        for i, (kind, payload, name, task_type) in enumerate(cases):
            receipt = await jobs.create(replace(command(str(i), kind=kind, payload=payload), subject_ref=str(i)))
            created.append((receipt.job_id, name, task_type))
        for job_id, name, task_type in created:
            row = await jobs.get(job_id)
            assert (row.get("task_name"), row.get("task_type")) == (name, task_type)
        for _ in cases:
            claim = await jobs.claim("worker", 100, 1000)
            await jobs.finish(claim, "succeeded", {})
    finally:
        await db.close()
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 200)
    try:
        expected = {job_id: (name, task_type) for job_id, name, task_type in created}
        for page in ((await jobs.list(view="history"))["items"], (await jobs.queue_health(owner_key="library:default"))["recent_history"]):
            assert {row["job_id"]: (row.get("task_name"), row.get("task_type")) for row in page} == expected
    finally:
        await db.close()


async def test_legacy_previews_name_the_instance_they_read():
    """几个旧实例的导入预览并排时，靠任务名里的实例名区分。"""
    from services.media_workflows.jobs.display import job_display

    home = job_display("legacy.preview", {"source_instance_id": "mediahelp-home"})
    assert home == {"task_name": "旧数据导入预览（mediahelp-home）", "task_type": "legacy.preview"}
    assert job_display("legacy.preview", '{"source_instance_id": "mediahelp-office"}')["task_name"] == "旧数据导入预览（mediahelp-office）"
    assert job_display("legacy.preview", {})["task_name"] == "旧数据导入预览"
