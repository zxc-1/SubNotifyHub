import pytest

from tests.media_workflows_support import advance_job

pytestmark = pytest.mark.asyncio


async def test_strm_task_history_paginates_completed_runs_and_accepts_job_cursor(media_client):
    client = media_client
    runtime = client.runtime
    binding = await runtime.library.confirm_binding(None, "principal", "history-test")
    base = "/api/media/strm-tasks"
    response = await client.post(base, json={"name": "History", "binding_id": binding.binding_id}, headers={"Idempotency-Key": "history-definition"})
    assert response.status_code == 201, response.text
    task = response.json()["data"]
    task_path = base + "/" + task["task_id"]
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]

    finished = []
    for index in range(3):
        now[0] += 1000
        response = await client.post(
            task_path + "/runs",
            json={"expected_revision": task["revision"]},
            headers={"Idempotency-Key": f"history-run-{index}"},
        )
        assert response.status_code == 202, response.text
        job_id = response.json()["data"]["job_id"]
        if index < 2:
            job = await advance_job(runtime.runner, runtime.jobs, job_id, now=now)
            assert job["state"] == "succeeded"
            finished.append(job_id)

    latest = (await client.get(task_path)).json()["data"]
    assert latest["last_job_id"] == job_id
    assert latest["last_state"] == "queued"

    history_path = task_path + "/history"
    response = await client.get(history_path, params={"limit": 1})
    assert response.status_code == 200, response.text
    first = response.json()["data"]
    assert [item["job_id"] for item in first["items"]] == [finished[1]]
    assert first["next_cursor"]

    continuation = {"limit": 1, "cursor": first["next_cursor"]}
    response = await client.get("/api/media/jobs", params=continuation | {"view": "history", "kind": "strm.task", "subject_ref": task["task_id"]})
    assert response.status_code == 200, response.text
    second = response.json()["data"]
    assert [item["job_id"] for item in second["items"]] == [finished[0]]
    assert second["next_cursor"] is None
    assert second.pop("event_cursor") >= 0, "/jobs publishes the event cursor; task history pages do not"
    assert (await client.get(history_path, params=continuation)).json()["data"] == second

    response = await client.get(history_path, params={"cursor": "invalid-cursor"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    for limit in (0, 201):
        response = await client.get(history_path, params={"limit": limit})
        assert response.status_code == 422
