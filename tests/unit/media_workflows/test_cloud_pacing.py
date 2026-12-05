import asyncio

import httpx
import pytest

from integrations.media_workflows.cloud_drive import CloudDrive
from services.media_workflows.config import Pan115Config


def test_wait_settings_accept_half_speed_and_apply_upper_bound():
    from services.media_workflows.cloud_pacing import transfer_wait_seconds

    config = Pan115Config(delay_multiplier=0.5, transfer_wait_multiplier=2, transfer_wait_max=4)
    assert transfer_wait_seconds(config, "cloud189", 1) == 4
    assert transfer_wait_seconds(config, "pan115", 300, batch=True) == 4
    assert transfer_wait_seconds(Pan115Config(transfer_wait_multiplier=0.5), "quark", 1) == pytest.approx(1.525)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["quark", "uc", "cloud189"])
async def test_all_drives_consume_operation_pacing_with_shared_share_client(provider):
    calls, waits, now = [], [], [100.0]

    async def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    def respond(request):
        calls.append(now[0])
        return httpx.Response(200, json={"code": 0, "status": 200, "res_code": 0, "data": {"stoken": "fixture"}})

    credentials = {"session_key": "fixture", "session_secret": "fixture"} if provider == "cloud189" else {"cookie": "fixture"}
    drive = CloudDrive(provider, "binding", credentials, transport=httpx.MockTransport(respond))
    try:
        drive.configure_pacing(Pan115Config(delay_multiplier=2, rename_seconds=0.75, path_lookup_seconds=0.5))
        drive.pacer.sleep, drive.pacer.clock = sleep, lambda: now[0]
        await drive._request("POST", "https://example.test/file/rename", headers={}, write=True)
        if provider == "cloud189":
            await drive._request("GET", "https://example.test/listFiles.action", headers={})
        else:
            await drive._quark.open_share("share", "", "fixture")
        assert calls[1] - calls[0] == pytest.approx(1.5)
        await drive._request("GET", "https://example.test/file/sort", headers={})
        await drive._request("GET", "https://example.test/file/sort", headers={})
        assert calls[-1] - calls[-2] == pytest.approx(1)
        assert waits
    finally:
        await drive.close()


@pytest.mark.asyncio
async def test_execution_pacing_is_frozen_and_context_is_restored():
    from services.media_workflows.cloud_pacing import current_pacing, pacing_scope

    fallback = Pan115Config(delay_multiplier=3)
    frozen = Pan115Config(delay_multiplier=0.5)
    with pacing_scope(frozen):

        async def observed():
            await asyncio.sleep(0)
            return current_pacing(fallback).delay_multiplier

        assert await asyncio.create_task(observed()) == 0.5
    assert current_pacing(fallback).delay_multiplier == 3


@pytest.mark.asyncio
async def test_cloud189_polling_obeys_wait_cap(monkeypatch):
    from domain.media_workflows.errors import MediaWorkflowError
    from integrations.media_workflows import cloud_drive

    waits, calls = [], []

    async def sleep(seconds):
        waits.append(seconds)

    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"taskStatus": 1})

    monkeypatch.setattr(cloud_drive.asyncio, "sleep", sleep)
    drive = CloudDrive("cloud189", "binding", {"session_key": "fixture", "session_secret": "fixture"}, transport=httpx.MockTransport(respond))
    drive.configure_pacing(Pan115Config(transfer_wait_max=0.5))
    try:
        with pytest.raises(MediaWorkflowError) as error:
            await drive._poll_cloud189("SHARE_SAVE", "task")
        assert error.value.code == "OPERATION_OUTCOME_UNKNOWN"
        assert sum(waits) <= 0.5
        assert len(calls) <= 3
    finally:
        await drive.close()


@pytest.mark.asyncio
async def test_quark_polling_obeys_wait_cap(monkeypatch):
    from services.netdisk_rapid import quark_share_client
    from services.netdisk_rapid.errors import NetdiskRapidError

    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(quark_share_client.asyncio, "sleep", sleep)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"status": 200, "data": {"status": 1}}))) as http:
        client = quark_share_client.QuarkShareClient(http)
        with pytest.raises(NetdiskRapidError) as error:
            await client.wait_save_task("task", "folder", "fixture", wait_seconds=0.5, poll_seconds=0.25)
        assert error.value.code == "QUARK_SAVE_TASK_PENDING"
        assert sum(waits) <= 0.5


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["cloud189", "quark", "uc"])
@pytest.mark.parametrize("blocked_at", ["http", "pacer"])
async def test_transfer_deadline_cancels_a_pending_read(provider, blocked_at):
    from contextlib import nullcontext

    from domain.media_workflows.errors import MediaWorkflowError
    from services.netdisk_rapid.errors import NetdiskRapidError

    release, entered = asyncio.Event(), asyncio.Event()

    async def slow():
        entered.set()
        await release.wait()

    async def respond(request):
        if blocked_at == "http":
            await slow()
        return httpx.Response(200, json={"taskStatus": 1, "status": 200, "data": {"status": 1}})

    credentials = {"session_key": "fixture", "session_secret": "fixture"} if provider == "cloud189" else {"cookie": "fixture"}
    drive = CloudDrive(provider, "binding", credentials, transport=httpx.MockTransport(respond))
    drive.configure_pacing(Pan115Config(transfer_wait_max=0.06))
    lock = drive.pacer._lock if blocked_at == "pacer" else nullcontext()
    try:
        async with lock, asyncio.timeout(0.5):
            expected = MediaWorkflowError if provider == "cloud189" else NetdiskRapidError
            with pytest.raises(expected) as error:
                if provider == "cloud189":
                    await drive._poll_cloud189("SHARE_SAVE", "task")
                else:
                    await drive._quark.wait_save_task("task", "folder", "fixture", wait_seconds=0.06)
            assert error.value.code == ("OPERATION_OUTCOME_UNKNOWN" if provider == "cloud189" else "QUARK_SAVE_TASK_PENDING")
            assert entered.is_set() == (blocked_at == "http")
    finally:
        await drive.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["cloud189", "quark", "uc"])
async def test_zero_transfer_wait_still_performs_one_status_check(provider):
    from domain.media_workflows.errors import MediaWorkflowError
    from services.netdisk_rapid.errors import NetdiskRapidError

    count = 0

    def respond(request):
        nonlocal count
        count += 1
        return httpx.Response(200, json={"taskStatus": 1, "status": 200, "data": {"status": 1}})

    credentials = {"session_key": "fixture", "session_secret": "fixture"} if provider == "cloud189" else {"cookie": "fixture"}
    drive = CloudDrive(provider, "binding", credentials, transport=httpx.MockTransport(respond))
    drive.configure_pacing(Pan115Config(transfer_wait_max=0))
    try:
        if provider == "cloud189":
            with pytest.raises(MediaWorkflowError) as error:
                await drive._poll_cloud189("SHARE_SAVE", "task")
            assert error.value.code == "OPERATION_OUTCOME_UNKNOWN"
        else:
            with pytest.raises(NetdiskRapidError) as error:
                await drive._quark.wait_save_task("task", "folder", "fixture", wait_seconds=0)
            assert error.value.code == "QUARK_SAVE_TASK_PENDING"
        assert count == 1
    finally:
        await drive.close()


@pytest.mark.asyncio
async def test_115_preserves_the_previous_job_pacing_across_config_updates(monkeypatch):
    from types import SimpleNamespace

    from integrations.media_workflows.pan115_drive import Pan115Drive
    from services.media_workflows.cloud_pacing import pacing_scope

    time, waits = [100.0], []

    async def sleep(seconds):
        waits.append(seconds)
        time[0] += seconds

    async def rename(**kwargs):
        time[0] += 0.2

    async def read(**kwargs):
        return {"ok": True}

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "time", lambda: time[0])
    monkeypatch.setattr(asyncio, "sleep", sleep)
    drive = Pan115Drive(None, min_interval_seconds=0.2)
    sd = SimpleNamespace(fs_rename_app=rename, fs_file=read)
    with pacing_scope(Pan115Config(delay_multiplier=2, rename_seconds=0.75)):
        await drive._invoke(sd, "fs_rename_app", write=True)
    drive.configure_pacing(Pan115Config(delay_multiplier=0.5, rename_seconds=0))
    assert await drive._invoke(sd, "fs_file") == {"ok": True}
    assert waits == [pytest.approx(1.5)]
