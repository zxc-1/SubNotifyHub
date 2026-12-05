"""Admin-defined outbound Telegram commands use the native job lifecycle."""

import json

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from tests.media_workflows_support import iso_ms

pytestmark = pytest.mark.asyncio
ROOT = "/api/media/telegram-command-tasks"


async def create_task(client, *, key="create", **overrides):
    body = {"name": "Daily fixture", "bot_username": "@fixture_bot", "command": "/status", "cron": "* * * * *", **overrides}
    response = await client.post(ROOT, headers={"Idempotency-Key": key}, json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def run_task(client, task, key):
    response = await client.post(f"{ROOT}/{task['task_id']}/runs", headers={"Idempotency-Key": key}, json={"expected_revision": task["revision"]})
    assert response.status_code == 202, response.text
    return response.json()["data"]["job_id"]


async def test_command_definition_crud_manual_run_history_and_notification(media_client, monkeypatch):
    client = media_client
    runtime = client.runtime
    task = await create_task(client, enabled=False)
    assert await create_task(client, enabled=False) == task
    assert (await client.get(ROOT)).json()["data"]["items"] == [task]
    detail = f"{ROOT}/{task['task_id']}"
    assert (await client.get(detail)).json()["data"] == task
    job_id = await run_task(client, task, "run")
    assert await run_task(client, task, "run") == job_id
    changed = await client.patch(detail, headers={"Idempotency-Key": "change"}, json={"expected_revision": 1, "command": "/new", "enabled": True})
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["revision"] == 2
    stale = await client.patch(detail, headers={"Idempotency-Key": "stale"}, json={"expected_revision": 1, "enabled": False})
    assert stale.status_code == 409
    calls = []

    async def telegram(generation, bot_username, command, timeout, before_send):
        await before_send()
        calls.append((bot_username, command, timeout))
        return {"sent_message_id": 10, "outcome": "success", "response_received": "Fixture reply"}

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(runtime.jobs.clock())
    assert calls == [("fixture_bot", "/status", 60)]
    (item,) = (await client.get(detail + "/history")).json()["data"]["items"]
    assert (item["job_id"], item["state"], item["command"], item["response_received"]) == (job_id, "succeeded", "/status", "Fixture reply")
    assert item["duration_ms"] >= 0
    queued = await runtime.db.fetchall("SELECT payload_json FROM mw_outbox WHERE job_id=?", (job_id,))
    assert len(queued) == 1
    assert json.loads(queued[0][0])["kind"] == "media.telegram_command.finished"
    payload = json.loads(queued[0][0])
    assert payload["bot_username"] == "fixture_bot"
    assert payload["command"] == "/status"
    assert payload["response_received"] == "Fixture reply"
    from domain.media_workflows.delivery import DeliveryEvent
    from services.media_workflows.delivery_format import format_media_delivery

    content = format_media_delivery(DeliveryEvent("fixture", 1, "notify", "library:default", job_id, None, payload))
    assert "fixture_bot" in content.text and "/status" in content.text and "Fixture reply" in content.text
    archived = await client.post(detail + "/archive", headers={"Idempotency-Key": "archive"}, json={"expected_revision": 2})
    assert archived.status_code == 200, archived.text
    assert (await client.get(ROOT)).json()["data"]["items"] == []
    assert len((await client.get(detail + "/history")).json()["data"]["items"]) == 1
    assert (await client.post(detail + "/runs", headers={"Idempotency-Key": "after-archive"}, json={"expected_revision": 3})).status_code == 409


async def test_command_explicit_retry_budget_and_unacknowledged_dispatch(media_client, monkeypatch):
    client = media_client
    runtime = client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(client, retry_count=1, retry_delay=10, notify_enabled=False)
    job_id = await run_task(client, task, "retryable")
    sent = []

    async def telegram(generation, bot_username, command, timeout, before_send):
        sent.append(command)
        if len(sent) == 1:
            raise MediaWorkflowError("TELEGRAM_FLOOD_WAIT", "not dispatched", retryable=True)
        await before_send()
        raise MediaWorkflowError("TELEGRAM_NETWORK_UNAVAILABLE", "lost after dispatch", retryable=True)

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(now[0])
    stopped = await runtime.jobs.get(job_id)
    assert stopped["state"] == "waiting_retry"
    assert not await runtime.run_once(now[0] + 9999)
    now[0] += 10_000
    assert await runtime.run_once(now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "waiting_review"
    assert not await runtime.run_once(now[0] + 30_000)
    assert sent == ["/status", "/status"]
    assert not await runtime.db.fetchall("SELECT event_id FROM mw_outbox WHERE job_id=?", (job_id,))


@pytest.mark.parametrize("retry_count", [0, 1, 3])
async def test_command_reply_timeout_consumes_configured_retries_and_keeps_each_delivery(media_client, monkeypatch, retry_count):
    runtime = media_client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(media_client, retry_count=retry_count, retry_delay=10)
    job_id = await run_task(media_client, task, "sent-timeout")
    sent = []

    async def telegram(*args):
        await args[-1]()
        sent.append(now[0])
        return {"sent_message_id": 10 + len(sent), "outcome": "timeout", "response_received": None}

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    for attempt in range(1, retry_count + 2):
        assert await runtime.run_once(now[0])
        job = await runtime.jobs.get(job_id)
        assert len(sent) == attempt
        if attempt <= retry_count:
            assert job["state"] == "waiting_retry"
            assert job["attempt_no"] == attempt + 1
            assert job["available_at_ms"] == now[0] + 10_000
            assert not await runtime.db.fetchall("SELECT event_id FROM mw_outbox WHERE job_id=?", (job_id,))
            assert not await runtime.run_once(now[0] + 9999)
            now[0] += 10_000
    assert job["state"] == "failed"
    assert job["error"]["code"] == "TELEGRAM_COMMAND_REPLY_TIMEOUT"
    assert job["actions"]["retry"] is False
    retry = await media_client.post(f"/api/media/jobs/{job_id}/retry", headers={"Idempotency-Key": "retry"}, json={"expected_revision": job["revision"]})
    assert retry.status_code == 409, retry.text
    receipts = await runtime.db.fetchall("SELECT state,receipt_json FROM mw_operation_receipts WHERE job_id=? ORDER BY step_key", (job_id,))
    assert [row["state"] for row in receipts] == ["confirmed"] * (retry_count + 1)
    assert [json.loads(row["receipt_json"])["sent_message_id"] for row in receipts] == list(range(11, 12 + retry_count))
    history = (await media_client.get(f"{ROOT}/{task['task_id']}/history")).json()["data"]
    assert history["items"][0]["sent_message_id"] == 11 + retry_count
    queued = await runtime.db.fetchall("SELECT payload_json FROM mw_outbox WHERE job_id=?", (job_id,))
    assert len(queued) == 1
    assert json.loads(queued[0][0])["error_code"] == "TELEGRAM_COMMAND_REPLY_TIMEOUT"


async def test_command_timeout_retry_survives_restart_and_uses_frozen_definition(media_client, monkeypatch):
    runtime = media_client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(media_client, retry_count=1, retry_delay=10)
    job_id = await run_task(media_client, task, "retry-after-timeout")
    sent = []

    async def telegram(generation, bot_username, command, timeout, before_send):
        await before_send()
        sent.append(command)
        return {"sent_message_id": len(sent), "outcome": "timeout" if len(sent) == 1 else "success", "response_received": None if len(sent) == 1 else "done"}

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "waiting_retry"
    changed = await media_client.patch(
        f"{ROOT}/{task['task_id']}", headers={"Idempotency-Key": "new-definition"}, json={"expected_revision": 1, "command": "/new", "retry_count": 0}
    )
    assert changed.status_code == 200, changed.text
    await runtime.stop()
    await runtime.start()
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert not await runtime.run_once(now[0] + 9999)
    now[0] += 10_000
    assert await runtime.run_once(now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "succeeded"
    assert sent == ["/status", "/status"]
    assert len(await runtime.db.fetchall("SELECT event_id FROM mw_outbox WHERE job_id=?", (job_id,))) == 1


async def test_command_timeout_receipt_recovery_preserves_retry_deadline_without_resending(media_client, monkeypatch):
    from domain.media_workflows.models import CommandContext
    from services.media_workflows.jobs.registry import JobExecution

    runtime = media_client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(media_client, retry_count=1, retry_delay=10)
    job_id = await run_task(media_client, task, "recover-confirmed-timeout")
    claim = await runtime.jobs.claim("lost-worker", now[0], 1000)
    job = await runtime.jobs.execution_details(claim)
    execution = JobExecution(claim, job, runtime.jobs, CommandContext(**job["attempts"][-1]["trigger_context"]), "fixture-span")
    sent = []

    async def telegram(*args):
        await args[-1]()
        sent.append(True)
        return {"sent_message_id": 10, "outcome": "timeout", "response_received": None}

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    outcome = await runtime.telegram_commands.execute(execution)
    assert outcome.state == "waiting_retry"
    due = now[0] + 10_000
    # The confirmed reply timeout survives a process exit before the job transition.
    await runtime.stop()
    await runtime.start()
    now[0] += 2000
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(now[0])
    job = await runtime.jobs.get(job_id)
    assert job["state"] == "waiting_retry"
    assert job["attempt_no"] == 2
    assert job["available_at_ms"] == due
    assert sent == [True]
    assert not await runtime.run_once(due - 1)
    now[0] = due
    assert await runtime.run_once(now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "failed"
    assert sent == [True, True]


async def test_command_cancel_during_timeout_retry_prevents_next_send(media_client, monkeypatch):
    runtime = media_client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(media_client, retry_count=3, retry_delay=10)
    job_id = await run_task(media_client, task, "cancel-timeout-retry")
    sent = []

    async def telegram(*args):
        await args[-1]()
        sent.append(True)
        return {"sent_message_id": 10, "outcome": "timeout", "response_received": None}

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(now[0])
    job = await runtime.jobs.get(job_id)
    assert job["state"] == "waiting_retry"
    cancelled = await media_client.post(f"/api/media/jobs/{job_id}/cancel", headers={"Idempotency-Key": "cancel"}, json={"expected_revision": job["revision"]})
    assert cancelled.status_code == 202, cancelled.text
    now[0] += 10_000
    await runtime.run_once(now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "cancelled"
    assert sent == [True]


async def test_command_unknown_dispatch_after_reply_timeout_stops_remaining_retries(media_client, monkeypatch):
    runtime = media_client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(media_client, retry_count=3, retry_delay=10)
    job_id = await run_task(media_client, task, "timeout-then-unknown")
    sent = []

    async def telegram(*args):
        await args[-1]()
        sent.append(True)
        if len(sent) == 2:
            raise MediaWorkflowError("TELEGRAM_NETWORK_UNAVAILABLE", "lost after dispatch", retryable=True)
        return {"sent_message_id": 10, "outcome": "timeout", "response_received": None}

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "waiting_retry"
    now[0] += 10_000
    assert await runtime.run_once(now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "waiting_review"
    await runtime.stop()
    await runtime.start()
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    now[0] += 60_000
    assert not await runtime.run_once(now[0])
    job = await runtime.jobs.get(job_id)
    assert job["state"] == "waiting_review"
    assert sent == [True, True]
    resolved = await media_client.post(
        f"{ROOT}/{task['task_id']}/runs/{job_id}/resolve",
        headers={"Idempotency-Key": "checked-second-send"},
        json={
            "expected_revision": job["revision"],
            "resolution": "reply_received",
            "reason": "Checked the second message in bot history",
            "sent_message_id": 11,
            "response_received": "second reply",
        },
    )
    assert resolved.status_code == 202, resolved.text
    assert (await runtime.jobs.get(job_id))["state"] == "succeeded"
    assert not await runtime.run_once(now[0])
    assert sent == [True, True]
    row = await runtime.db.fetchone("SELECT payload_json FROM mw_outbox WHERE job_id=?", (job_id,))
    assert json.loads(row[0])["response_received"] == "second reply"


async def test_command_notification_redacts_private_command_and_reply_before_outbox(media_client, monkeypatch):
    runtime = media_client.runtime
    task = await create_task(media_client, command="/login password=fixture-private", name="Private fixture")
    job_id = await run_task(media_client, task, "notify-private")

    async def telegram(*args):
        await args[-1]()
        return {"sent_message_id": 10, "outcome": "success", "response_received": "token=fixture-reply-secret"}

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(runtime.jobs.clock())
    row = await runtime.db.fetchone("SELECT payload_json FROM mw_outbox WHERE job_id=?", (job_id,))
    payload = json.loads(row[0])
    assert payload["command"] == "[已隐藏]"
    assert payload["response_received"] == "[已隐藏]"
    assert "fixture-private" not in row[0] and "fixture-reply-secret" not in row[0]


async def test_command_schedule_coalesces_and_can_be_disabled(media_client):
    client = media_client
    runtime = client.runtime
    task = await create_task(client)
    due = iso_ms(task["next_run_at"])
    assert await runtime.scheduled_tick(due) == 1
    assert await runtime.scheduled_tick(due) == 0
    page = await runtime.jobs.list(kind="telegram.command", subject_ref=task["task_id"])
    assert len(page["items"]) == 1 and page["items"][0]["context"]["origin"] == "scheduler"
    update = await client.patch(f"{ROOT}/{task['task_id']}", headers={"Idempotency-Key": "stop"}, json={"expected_revision": 1, "enabled": False})
    assert update.status_code == 200
    assert await runtime.scheduled_tick(due + 120_000) == 0


async def test_command_next_run_respects_global_scheduler_pause(media_client):
    task = await create_task(media_client)
    async with media_client.runtime.db.transaction() as tx:
        await tx.execute("UPDATE mw_runtime_control SET scheduler_paused=1 WHERE singleton=1")
    assert (await media_client.get(f"{ROOT}/{task['task_id']}")).json()["data"]["next_run_at"] is None
    assert (await media_client.get(ROOT)).json()["data"]["items"][0]["next_run_at"] is None


async def test_command_without_login_records_failure_and_validates_definition(media_client):
    client = media_client
    task = await create_task(client)
    for key, value in (("cron", "bad"), ("command", "  "), ("bot_username", "invalid peer"), ("timeout", 301)):
        response = await client.patch(f"{ROOT}/{task['task_id']}", headers={"Idempotency-Key": key}, json={"expected_revision": 1, key: value})
        assert response.status_code == 422, response.text
    job_id = await run_task(client, task, "unauthenticated")
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    (row,) = (await client.get(f"{ROOT}/{task['task_id']}/history")).json()["data"]["items"]
    assert (row["job_id"], row["state"], row["error_code"]) == (job_id, "failed", "SEARCH_AUTH_REQUIRED")


async def test_command_definition_counts_and_capability_report_account_readiness(media_client):
    task = await create_task(media_client)
    await create_task(media_client, key="disabled", enabled=False)
    summary = (await media_client.get("/api/media/task-definitions/summary")).json()["data"]
    assert summary["telegram_command"] == {"total": 2, "enabled": 1}
    capability = (await media_client.get("/api/media/capabilities")).json()["data"]["features"]["telegram_commands"]
    assert capability == {"available": False, "reason": "SEARCH_AUTH_REQUIRED", "actions": []}
    await media_client.post(f"{ROOT}/{task['task_id']}/archive", headers={"Idempotency-Key": "archive"}, json={"expected_revision": 1})
    summary = (await media_client.get("/api/media/task-definitions/summary")).json()["data"]
    assert summary["telegram_command"] == {"total": 1, "enabled": 0}


@pytest.mark.parametrize("resolution,expected", [("reply_received", "succeeded"), ("sent_without_reply", "failed"), ("not_sent", "failed")])
async def test_command_unknown_outcome_requires_recorded_review_before_completion(media_client, monkeypatch, resolution, expected):
    client, runtime = media_client, media_client.runtime
    task = await create_task(client, retry_count=3)
    job_id = await run_task(client, task, "unknown")
    sent = []

    async def telegram(*args):
        await args[-1]()
        sent.append(True)
        raise MediaWorkflowError("TELEGRAM_NETWORK_UNAVAILABLE", "lost after dispatch", retryable=True)

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    assert await runtime.run_once(runtime.jobs.clock())
    await runtime.stop()
    await runtime.start()
    monkeypatch.setattr(runtime.telegram, "execute_bot_command", telegram)
    job = await runtime.jobs.get(job_id)
    assert job["state"] == "waiting_review"
    body = {"expected_revision": job["revision"], "resolution": resolution, "reason": "Checked bot conversation"}
    if resolution != "not_sent":
        body["sent_message_id"] = 101
    if resolution == "reply_received":
        body["response_received"] = "confirmed reply"
    url = f"{ROOT}/{task['task_id']}/runs/{job_id}/resolve"
    result = await client.post(url, headers={"Idempotency-Key": "resolve"}, json=body)
    assert result.status_code == 202, result.text
    assert (await client.post(url, headers={"Idempotency-Key": "resolve"}, json=body)).json()["data"] == result.json()["data"]
    assert not await runtime.run_once(runtime.jobs.clock())
    assert (await runtime.jobs.get(job_id))["state"] == expected
    assert sent == [True]
    assert len(await runtime.db.fetchall("SELECT event_id FROM mw_outbox WHERE job_id=?", (job_id,))) == 1
    events = await runtime.events.list(job_id=job_id)
    assert any(event["payload"].get("outcome") == resolution for event in events)
    (item,) = (await client.get(f"{ROOT}/{task['task_id']}/history")).json()["data"]["items"]
    assert item["resolution"] == resolution


async def test_command_review_after_execution_budget_expiry_finishes_atomically(media_client):
    runtime = media_client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(media_client)
    job_id = await run_task(media_client, task, "watchdog")
    claim = await runtime.jobs.claim("lost-worker", now[0], 4_000_000)
    job = await runtime.jobs.execution_details(claim)
    payload = job["input"]
    operation_key = f"telegram:{job_id}:1"
    async with runtime.db.transaction() as tx:
        await runtime.jobs.checkpoint_in(tx, claim, "send:1", {"state": "running"})
        await runtime.receipts.prepare_in(
            tx,
            operation_key,
            job_id,
            "send:1",
            "telegram.command",
            {"task_id": task["task_id"], "revision": 1, "account_generation": payload["account_generation"]},
            operation_key,
        )
    await runtime.receipts.mark_dispatched(claim, operation_key)
    now[0] += job["attempts"][-1]["timeout_seconds"] * 1000 + 1
    await runtime.jobs.timeout(claim, now[0])
    assert await runtime.run_once(now[0])
    stopped = await runtime.jobs.get(job_id)
    assert stopped["state"] == "waiting_review"
    resolved = await media_client.post(
        f"{ROOT}/{task['task_id']}/runs/{job_id}/resolve",
        headers={"Idempotency-Key": "review"},
        json={
            "expected_revision": stopped["revision"],
            "resolution": "reply_received",
            "reason": "Checked bot history",
            "sent_message_id": 100,
            "response_received": "ok",
        },
    )
    assert resolved.status_code == 202, resolved.text
    assert (await runtime.jobs.get(job_id))["state"] == "succeeded"
    assert not await runtime.run_once(now[0])
    history = (await media_client.get(f"{ROOT}/{task['task_id']}/history")).json()["data"]["items"]
    assert history[0]["response_received"] == "ok"


async def test_command_rejected_before_dispatch_retains_retry_after_restart(media_client, monkeypatch):
    from domain.media_workflows.models import CommandContext
    from services.media_workflows.jobs.registry import JobExecution

    runtime = media_client.runtime
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    task = await create_task(media_client, retry_count=1, retry_delay=10)
    job_id = await run_task(media_client, task, "retry-after-reopen")
    claim = await runtime.jobs.claim("lost-worker", now[0], 1000)
    job = await runtime.jobs.execution_details(claim)
    execution = JobExecution(claim, job, runtime.jobs, CommandContext(**job["attempts"][-1]["trigger_context"]), "fixture-span")

    async def before_send_failure(*args):
        raise MediaWorkflowError("TELEGRAM_FLOOD_WAIT", "wait", retryable=True, details={"retry_at_ms": now[0] + 60_000})

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", before_send_failure)
    outcome = await runtime.telegram_commands.execute(execution)
    assert outcome.state == "waiting_retry"
    # Simulate process loss after persisting rejection but before persisting the job outcome.
    await runtime.stop()
    await runtime.start()
    now[0] += 2000
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]

    async def unexpected_send(*args):
        pytest.fail("recovery must consume the existing rejection")

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", unexpected_send)
    assert await runtime.run_once(now[0])
    job = await runtime.jobs.get(job_id)
    assert job["state"] == "waiting_retry"
    assert job["attempt_no"] == 2
    assert job["available_at_ms"] == now[0] + 58_000


async def test_command_manual_and_scheduled_runs_coalesce_while_result_is_pending(media_client, monkeypatch):
    runtime = media_client.runtime
    task = await create_task(media_client)
    first = await run_task(media_client, task, "first")
    assert await run_task(media_client, task, "second") == first

    async def unknown(*args):
        await args[-1]()
        raise MediaWorkflowError("TELEGRAM_NETWORK_UNAVAILABLE", "uncertain")

    monkeypatch.setattr(runtime.telegram, "execute_bot_command", unknown)
    assert await runtime.run_once(runtime.jobs.clock())
    assert await runtime.scheduled_tick(iso_ms(task["next_run_at"])) == 1
    jobs = await runtime.jobs.list(kind="telegram.command", subject_ref=task["task_id"])
    assert [item["job_id"] for item in jobs["items"]] == [first]
