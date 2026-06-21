from __future__ import annotations

from types import SimpleNamespace

import pytest

from integrations import cd2_task_flow


def test_normalize_task_info_parses_string_progress_values() -> None:
    out = cd2_task_flow.normalize_task_info({"status": "running", "progress": "0.5"})

    assert out == {"ok": True, "status": "running", "progress": 50}


def test_normalize_task_info_ignores_non_finite_progress_values() -> None:
    out = cd2_task_flow.normalize_task_info({"status": "running", "progress": "nan"})

    assert out == {"ok": True, "status": "running"}


@pytest.mark.asyncio
async def test_get_cloudapi_task_accepts_sync_task_response() -> None:
    class DownloadTaskList:
        def get(self, task_id: str, async_: bool = False):
            return {"id": task_id, "status": "completed", "progress": 1}

    client = SimpleNamespace(
        cfg=SimpleNamespace(mode="cloudapi"),
        _client=SimpleNamespace(download_tasklist=DownloadTaskList()),
        _ensure=lambda: None,
    )

    out = await cd2_task_flow._get_cloudapi_task(client, "task-1")

    assert out == {"ok": True, "status": "success", "progress": 100}
