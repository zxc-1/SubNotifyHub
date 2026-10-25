from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing
from tg_bot.features.rapid import pick_jobs, service

pytestmark = pytest.mark.asyncio


class NativeLister:
    def detect(self, url, password):
        return SimpleNamespace(provider="123_share")

    def is_native(self, detected):
        return True

    def is_bridge(self, detected):
        return False

    def is_dynamic(self, detected):
        return False


async def test_tg_file_selection_submits_native_fid(monkeypatch):
    calls = []

    async def submit_selection(**kwargs):
        calls.append(kwargs)
        return [SimpleNamespace(task_id="synthetic-task")]

    facade = SimpleNamespace(share_lister=NativeLister(), submit_selection=submit_selection)
    token = pick_jobs.create_pick_job(chat_id=1, user_id=1, url="https://123pan.com/s/synthetic", password=None)
    pick_jobs.toggle_selection(token, "native-fid")

    async def no_notification(*args, **kwargs):
        return None

    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", no_notification)
    try:
        result = await service.submit_rapid_selection(token, facade=facade)
        assert calls[0]["refs"] == ["native-fid"]
        assert "已提交" in result
    finally:
        pick_jobs.delete_pick_job(token)


async def test_tg_directory_preview_and_confirm_use_native_batch(monkeypatch):
    calls = []

    async def probe_share(**kwargs):
        return RapidShareListing((RapidShareEntry("folder", 0, True, "dir-fid"),), 1)

    async def preview_selection(**kwargs):
        return SimpleNamespace(file_count=2, total_bytes=6, truncated=False)

    async def submit_directory(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(batch_id="synthetic-batch")

    facade = SimpleNamespace(share_lister=NativeLister(), probe_share=probe_share, preview_selection=preview_selection, submit_directory=submit_directory)
    service.set_rapid_facade_provider(lambda: facade)
    token = pick_jobs.create_pick_job(chat_id=1, user_id=1, url="https://123pan.com/s/synthetic", password=None)

    async def no_notification(*args, **kwargs):
        return None

    monkeypatch.setattr(service, "schedule_rapid_batch_terminal_notification", no_notification)
    try:
        prompt, keyboard = await service.preview_or_submit_rapid_directory(token, 0, facade=facade)
        assert "2 个文件" in prompt and keyboard is not None
        result = await service.submit_confirmed_rapid_directory(token, facade=facade)
        assert calls[0]["entry_ref"] == "dir-fid" and "synthetic-batch" in result
    finally:
        service.set_rapid_facade_provider(None)
        pick_jobs.delete_pick_job(token)


@pytest.mark.parametrize("mode,label", [("target_hash_rapid", "哈希秒传"), ("target_native_upload", "普通上传")])
async def test_terminal_notification_distinguishes_hash_reuse_and_upload(mode, label):
    context = service.RapidTaskNotificationContext(chat_id=1, task_id="synthetic")
    text = service._format_terminal_notification(context, SimpleNamespace(transfer_mode=mode), status="success")
    assert label in text
