import json

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.share_sources import ShareSources
from services.media_workflows.library import share_analysis

_SOURCE = {"url": "https://115.com/s/fixture", "password": "fixture"}


async def _post(client, route, key, body, status=202):
    response = await client.post("/api/media/" + route, headers={"Idempotency-Key": key}, json=body)
    assert response.status_code == status, response.text
    return response.json()["data"] if response.is_success else response.json()["error"]["code"]


async def _run(client, job_id):
    runtime = client.runtime
    assert await runtime.run_once(runtime.jobs.clock())
    response = await client.get("/api/media/share-analyses/" + job_id)
    assert response.status_code == 200
    return response.json()["data"]


def _file(number):
    return {"id": str(number), "name": f"{number}.mkv", "is_dir": False, "size": number}


@pytest.fixture
def snap_share(monkeypatch):
    from integrations.share115.share115_client import Share115Client

    replies = {}
    calls = []

    async def snap(self, *, share_code, receive_code, cid, offset, limit):
        assert (share_code, receive_code, limit) == ("fixture", "fixture", 200)
        calls.append((cid, offset))
        return replies[cid, offset]

    monkeypatch.setattr(Share115Client, "snap", snap)
    return replies, calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"data": {"list": {}}},
        {"data": {"list": "unreadable", "count": 0}},
        {"data": {"count": 0}},
        {"data": {}},
        {"data": {"list": [{"fid": "1", "cid": "0", "n": "Film.mkv"}]}},
        {"data": {"count": True, "list": []}},
        {"data": {"count": 0, "list": [], "files": [{"fid": "1", "n": "Film.mkv"}]}},
        {"data": {"count": 2, "list": [{"fid": "1", "n": "Film.mkv"}]}, "count": 1},
    ],
)
async def test_115_share_rejects_pages_without_explicit_list_and_consistent_count(snap_share, payload):
    replies, _ = snap_share
    replies[0, 0] = payload

    with pytest.raises(MediaWorkflowError) as error:
        await ShareSources().page({"share_code": "fixture", "receive_code": "fixture"}, "0", None)

    assert error.value.code == "SCAN_INCOMPLETE"


@pytest.mark.asyncio
@pytest.mark.parametrize("parent_field", [{"fid": "25", "cid": "12"}, {"cid": "25", "pid": "12", "fc": 0}])
async def test_115_share_rejects_entry_from_another_explicit_parent(snap_share, parent_field):
    replies, _ = snap_share
    replies[11, 0] = {"data": {"count": 1, "list": [{"n": "Entry", **parent_field}]}}

    with pytest.raises(MediaWorkflowError) as error:
        await ShareSources().page({"share_code": "fixture", "receive_code": "fixture"}, "11", None)

    assert error.value.code == "SCAN_INCOMPLETE"


@pytest.mark.asyncio
@pytest.mark.parametrize("row", [{"cid": "12", "s": 1, "n": "Film.mkv"}, {"fid": "5", "cid": True, "n": "Film.mkv"}])
async def test_115_share_rejects_ambiguous_identity_at_virtual_root(snap_share, row):
    replies, _ = snap_share
    replies[0, 0] = {"data": {"count": 1, "list": [row]}}

    with pytest.raises(MediaWorkflowError) as error:
        await ShareSources().page({"share_code": "fixture", "receive_code": "fixture"}, "0", None)

    assert error.value.code == "SCAN_INCOMPLETE"


@pytest.mark.asyncio
async def test_115_share_supports_virtual_root_legacy_shapes_and_empty_directories(snap_share):
    replies, calls = snap_share
    replies[0, 0] = {
        "count": "2",
        "files": [
            {"fid": "5", "cid": "74", "n": "Film.mkv"},
            {"cid": "11", "pid": "62", "fc": 0, "n": "Season"},
        ],
    }
    replies[11, 0] = {"data": {"count": 1, "list": [{"cid": "12", "pid": 11, "fc": 0, "n": "Disc"}]}}
    replies[12, 0] = {"data": {"count": 2, "list": [{"fid": "13", "cid": 12, "n": "Clip.mkv"}, {"cid": "14", "n": "Empty", "is_dir": True}]}}
    replies[14, 0] = {"data": {"count": 0, "list": []}}
    credential = {"share_code": "fixture", "receive_code": "fixture"}

    for parent, expected in (("0", [("5", False), ("11", True)]), ("11", [("12", True)]), ("12", [("13", False), ("14", True)]), ("14", [])):
        rows, cursor, complete = await ShareSources().page(credential, parent, None)
        assert [(row["id"], row["is_dir"]) for row in rows] == expected
        assert cursor is None and complete
    assert calls == [(0, 0), (11, 0), (12, 0), (14, 0)]


@pytest.mark.asyncio
@pytest.mark.parametrize("second_count", [200, 201, 202])
async def test_115_share_count_drift_cannot_publish_partial_manifest(media_client, snap_share, second_count):
    replies, calls = snap_share
    replies[0, 0] = {
        "data": {"count": 201, "list": [{"fid": str(number), "cid": "0", "n": f"{number}.mkv"} for number in range(1, 201)]},
    }
    final_rows = [{"fid": str(number), "cid": "0", "n": f"{number}.mkv"} for number in range(201, second_count + 1)]
    replies[0, 200] = {"data": {"count": second_count, "list": final_rows}}
    job_id = (await _post(media_client, "share-analyses", "live-pages", _SOURCE | {"mode": "raw"}))["job_id"]

    analysis = await _run(media_client, job_id)

    assert calls == [(0, 0), (0, 200)]
    if second_count == 201:
        assert (analysis["state"], analysis["complete"], analysis["summary"]["files"]) == ("succeeded", True, 201)
    else:
        response = await media_client.get(f"/api/media/jobs/{job_id}")
        job = response.json()["data"]
        assert (job["state"], analysis["complete"]) == ("failed", False)
        assert job["error"]["code"] == "SCAN_INCOMPLETE"


@pytest.mark.asyncio
async def test_115_share_legacy_cursor_cannot_resume_without_previous_count(snap_share):
    replies, _ = snap_share
    replies[0, 200] = {"data": {"count": 200, "list": []}}

    with pytest.raises(MediaWorkflowError) as error:
        await ShareSources().page({"share_code": "fixture", "receive_code": "fixture"}, "0", "200")

    assert error.value.code == "SCAN_INCOMPLETE"


@pytest.fixture
def paged_share(monkeypatch):
    calls = []

    async def page(self, credential, parent, cursor):
        calls.append((parent, cursor))
        if parent == "1":
            return [_file(6000)], None, True
        assert parent == "0"
        offset = int(cursor or 0)
        end = min(offset + 200, 5001)
        entries = [_file(index + 1) for index in range(offset, end)]
        if offset == 0:
            entries[0] = {"id": "1", "name": "Season", "is_dir": True}
        return entries, str(end) if end < 5001 else None, end == 5001

    monkeypatch.setattr(ShareSources, "page", page)
    return calls


@pytest.mark.asyncio
async def test_budgeted_share_retries_the_unread_page_after_restart(media_client, paged_share):
    client = media_client
    job_id = (await _post(client, "share-analyses", "read", _SOURCE))["job_id"]
    route = "share-analyses/" + job_id
    first = await _run(client, job_id)
    assert (first["state"], first["complete"], first["truncated"], first["summary"]["files"]) == ("partial_success", False, True, 4999)
    binding = (await client.runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
    receive = {"expected_revision": first["revision"], "selection": {"filter": {}}, "binding_id": binding, "target_root_id": "0"}
    assert await _post(client, route + "/receive-plans", "incomplete", receive, 409) == "PLAN_STALE"
    await client.runtime.stop()
    await client.runtime.start()
    paged_share.clear()
    await _post(client, f"jobs/{job_id}/retry", "continue", {"expected_revision": first["revision"]})
    final = await _run(client, job_id)
    assert (final["state"], final["complete"], final["truncated"], final["summary"]["files"]) == ("succeeded", True, False, 5001)
    assert paged_share == [("0", "5000"), ("1", None)]
    page = (await client.get(f"/api/media/{route}/files", params={"limit": 199})).json()["data"]
    for _ in range(24):
        page = (await client.get(f"/api/media/{route}/files", params={"limit": 200, "cursor": page["next_cursor"]})).json()["data"]
    tail = await client.get(f"/api/media/{route}/files", params={"cursor": page["next_cursor"]})
    assert [item["relative_path"] for item in tail.json()["data"]["items"]] == ["5001.mkv", "Season/6000.mkv"]
    receive["expected_revision"] = final["revision"]
    assert await _post(client, route + "/receive-plans", "oversized", receive, 422) == "VALIDATION_ERROR"
    receive["selection"] = {"group_keys": ["Season"]}
    preview = await _post(client, route + "/receive-plans", "selected", receive)
    assert preview["job_id"] != job_id


@pytest.mark.asyncio
async def test_transient_provider_retry_preserves_share_scan_budget(media_client, paged_share, monkeypatch):
    client = media_client
    original = ShareSources.page
    interrupted = False

    async def page(self, credential, parent, cursor):
        nonlocal interrupted
        if parent == "0" and cursor == "5000" and not interrupted:
            interrupted = True
            raise MediaWorkflowError("SHARE_SOURCE_UNAVAILABLE", "fixture", retryable=True)
        return await original(self, credential, parent, cursor)

    monkeypatch.setattr(ShareSources, "page", page)
    config = (await client.get("/api/media/config")).json()["data"]
    response = await client.patch(
        "/api/media/config",
        headers={"Idempotency-Key": "retry-delay"},
        json={"expected_revision": config["revision"], "patch": {"retry_delays_seconds": [0]}},
    )
    assert response.status_code == 200, response.text
    job_id = (await _post(client, "share-analyses", "read", _SOURCE))["job_id"]
    waiting = await _run(client, job_id)
    assert (waiting["state"], waiting["summary"]["files"]) == ("waiting_retry", 4999)
    clipped = await _run(client, job_id)
    assert (clipped["state"], clipped["truncated"], clipped["summary"]["files"]) == ("partial_success", True, 4999)
    await _post(client, f"jobs/{job_id}/retry", "continue", {"expected_revision": clipped["revision"]})
    final = await _run(client, job_id)
    assert (final["state"], final["summary"]["files"]) == ("succeeded", 5001)


@pytest.mark.asyncio
async def test_clipped_manifest_scopes_read_only_analysis_to_same_share_and_password(media_client, paged_share):
    client = media_client
    job_id = (await _post(client, "share-analyses", "read", _SOURCE))["job_id"]
    first = await _run(client, job_id)
    (directory,) = first["directories"]
    assert (first["state"], first["truncated"], directory["relative_path"]) == ("partial_success", True, "Season")
    scoped = {**_SOURCE, "root_entry_key": directory["entry_key"]}
    for field, value in (("url", "https://115.com/s/different"), ("password", "different"), ("root_entry_key", "1")):
        assert await _post(client, "share-analyses", field, {**scoped, field: value}, 404) == "NOT_FOUND"
    paged_share.clear()
    branch_id = (await _post(client, "share-analyses", "branch", scoped))["job_id"]
    branch = await _run(client, branch_id)
    assert branch["complete"] and branch["summary"]["files"] == 1
    assert paged_share == [("1", None)]
    listing = await client.get(f"/api/media/share-analyses/{branch_id}/files")
    assert [entry["relative_path"] for entry in listing.json()["data"]["items"]] == ["6000.mkv"]
    assert (await client.runtime.db.fetchone("SELECT COUNT(*) FROM mw_operation_receipts"))[0] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_checkpoint", [False, True])
async def test_retry_keeps_unread_page_when_source_omits_its_cursor(media_client, monkeypatch, legacy_checkpoint):
    client = media_client
    calls = []
    source_recovered = False

    async def page(self, credential, parent, cursor):
        calls.append((parent, cursor))
        if parent == "0" and cursor is None:
            return [{"id": "1", "name": "Season", "is_dir": True}], "1", False
        if parent == "0":
            return [_file(2)], None, source_recovered
        return [_file(3)], None, True

    monkeypatch.setattr(ShareSources, "page", page)
    job_id = (await _post(client, "share-analyses", "read", _SOURCE))["job_id"]
    first = await _run(client, job_id)
    assert (first["state"], first["complete"], first["truncated"]) == ("partial_success", False, False)
    (directory,) = first["directories"]
    scoped = {**_SOURCE, "root_entry_key": directory["entry_key"]}
    assert await _post(client, "share-analyses", "branch", scoped, 404) == "NOT_FOUND"
    if legacy_checkpoint:
        db = client.runtime.db
        (stored,) = await db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=?", (job_id,))
        saved = json.loads(stored)
        old = {key: saved[key] for key in ("entries", "seen", "directories", "complete", "truncated")}
        old["queue"] = [["1", "Season", None]]
        await db.execute("UPDATE mw_job_steps SET checkpoint_json=? WHERE job_id=?", (json.dumps(old), job_id))
    source_recovered = True
    calls.clear()
    await _post(client, f"jobs/{job_id}/retry", "retry", {"expected_revision": first["revision"]})
    final = await _run(client, job_id)
    assert final["state"] == "succeeded" and final["summary"]["files"] == 2
    assert calls == ([("0", None)] if legacy_checkpoint else []) + [("0", "1"), ("1", None)]


@pytest.mark.asyncio
@pytest.mark.parametrize("had_incomplete_page", [False, True])
async def test_legacy_finished_share_requires_continuous_pages_for_new_receives(media_client, monkeypatch, had_incomplete_page):
    client = media_client
    recovered = False

    async def page(self, credential, parent, cursor):
        if parent == "0":
            return [{"id": "1", "name": "Season", "is_dir": True}, _file(2)], None, True
        if not recovered and not had_incomplete_page:
            raise MediaWorkflowError("SHARE_SOURCE_UNAVAILABLE", "fixture")
        return [_file(3)], None, recovered

    monkeypatch.setattr(ShareSources, "page", page)
    job_id = (await _post(client, "share-analyses", "read", _SOURCE))["job_id"]
    route = "share-analyses/" + job_id
    first = await _run(client, job_id)
    assert first["state"] == ("partial_success" if had_incomplete_page else "failed")
    scoped = {**_SOURCE, "root_entry_key": first["directories"][0]["entry_key"]}
    assert await _post(client, "share-analyses", "unavailable", scoped, 404) == "NOT_FOUND"
    recovered = True
    await _post(client, f"jobs/{job_id}/retry", "retry", {"expected_revision": first["revision"]})
    final = await _run(client, job_id)
    assert final["state"] == "succeeded" and final["summary"]["files"] == 2
    binding = (await client.runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
    receive = {"expected_revision": final["revision"], "selection": {"group_keys": ["2.mkv"]}, "binding_id": binding, "target_root_id": "0"}
    ready = await _post(client, route + "/receive-plans", "ready-before-upgrade", receive)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    plan_id = (await client.runtime.jobs.get(ready["job_id"]))["result"]["plan_id"]
    plan = await client.runtime.plans.get(plan_id)
    queued = await _post(client, route + "/receive-plans", "queued-before-upgrade", receive)

    db = client.runtime.db
    (stored,) = await db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=?", (job_id,))
    saved = json.loads(stored)
    old = {key: saved[key] for key in ("entries", "seen", "directories", "complete", "truncated", "queue")}
    if had_incomplete_page:
        old["entries"] = [entry for entry in old["entries"] if entry["id"] != "3"]
        old["seen"].remove("3")
    await db.execute("UPDATE mw_job_steps SET checkpoint_json=? WHERE job_id=?", (json.dumps(old), job_id))

    view = (await client.get("/api/media/" + route)).json()["data"]
    assert view["complete"] is (not had_incomplete_page)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    built = await client.runtime.jobs.get(queued["job_id"])
    confirmation = {"expected_revision": plan["revision"], "digest": plan["digest"]}
    if had_incomplete_page:
        assert built["error"]["code"] == "PLAN_STALE"
        assert await _post(client, "share-analyses", "branch", scoped, 404) == "NOT_FOUND"
        assert await _post(client, route + "/receive-plans", "fresh", receive, 409) == "PLAN_STALE"
        assert await _post(client, f"plans/{plan_id}/execute", "confirm", confirmation, 409) == "PLAN_STALE"
    else:
        assert built["state"] == "succeeded"
        assert (await _post(client, "share-analyses", "branch", scoped))["job_id"]
        assert (await _post(client, f"plans/{plan_id}/execute", "confirm", confirmation))["job_id"]
    assert (await db.fetchone("SELECT COUNT(*) FROM mw_operation_receipts"))[0] == 0


def test_large_share_accepts_its_own_pagination_cursor():
    entries = [{}] * 100_001
    scope = ["analysis", 1, 0, {}, "files"]
    cursor = share_analysis._encode_cursor(scope, "99999")
    penultimate = share_analysis._page(scope, entries, 1, cursor)
    assert share_analysis._page(scope, entries, 1, penultimate["next_cursor"]) == {
        "items": [{}],
        "next_cursor": None,
        "total": 100_001,
        "revision": 1,
        "organization_revision": 0,
    }
