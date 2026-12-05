import json
from contextlib import asynccontextmanager

import httpx
import pytest

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.share115.share115_client import Share115Client
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.events import wall_time_ms
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app


def _share_snapshot(name, digest, calls=None):
    """``Share115Client.snap`` for the synthetic share that holds one file; records the call when ``calls`` is given."""

    async def share_snapshot(self, *, share_code, receive_code, cid, offset, limit):
        assert (share_code, receive_code, cid, offset, limit) == ("synthetic", "test", 0, 0, 200)
        if calls is not None:
            calls.append("share_snapshot")
        return {"data": {"count": 1, "list": [{"fid": "12", "n": name, "s": 5, "sha": digest}]}}

    return share_snapshot


class _ShareFileDrive(FakeDrive):
    """Receives the synthetic share's single file into the requested directory."""

    def __init__(self, file_name, file_digest, received):
        super().__init__()
        self.file_name, self.file_digest, self.received = file_name, file_digest, received

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        assert (share_code, receive_code, source_file_id) == ("synthetic", "test", "12")
        self.received.append(source_file_id)
        self.add(CloudEntry(binding_id, "received", parent_id, self.file_name, False, 5, self.file_digest, None, None))


class _PaidShare:
    """What the budget test's fakes saw: calls, received files, and whether the matching share was paid for."""

    def __init__(self, expected):
        self.expected = expected
        self.calls = []
        self.receives = []
        self.paid = False
        self.name, self.digest = "Fixture Film (2024).mkv", "1" * 40


async def _no_uncontrolled_http(*args, **kwargs):
    pytest.fail("A search or run sent uncontrolled HTTP traffic")


def _pansou_wrong_magnets(calls):
    async def pansou_get(url, params, timeout):
        assert (url, params["cloud_types"]) == ("https://pansou.invalid/api/search", "115,magnet")
        calls.append("pansou")
        rows = [{"url": f"magnet:?xt=urn:btih:{character * 40}", "note": f"Wrong {character} (2024)"} for character in "ab"]
        return httpx.Response(200, json={"code": 0, "data": {"total": 2, "merged_by_type": {"magnet": rows}}})

    return pansou_get


class _Point115Sdk:
    """Lists a wrong-title share and the matching paid share; unlocking the matching one is allowed once, when the budget permits."""

    def __init__(self, world):
        self.world = world

    async def account_identity(self, app):
        assert app.api_key == "fixture-api-key"
        return "fixture-stable-account"

    async def request(self, app, path, params):
        world = self.world
        world.calls.append(path)
        if path == "/api/portal/openapi/list-shares":
            assert params == {"media_type": "movie", "tmdb_id": 42, "size": 50, "page": 1}
            rows = [
                {"share_id": "wrong-title", "title": "Wrong Film (2024)", "is_unlocked": False, "share_kind": "115", "unlock_points": 1},
                {"share_id": "matching", "title": "Fixture Film (2024)", "is_unlocked": False, "share_kind": "115", "unlock_points": 3},
            ]
            return {"total": len(rows), "items": rows}
        if path != "/api/portal/openapi/unlock" or params != {"share_id": "matching"} or world.paid or world.expected is not None:
            pytest.fail(f"Unexpected SDK operation {path} {params}")
        world.paid = True
        return {"share_id": "matching", "share_url": "https://115.com/s/synthetic", "password": "test"}


class _FixtureFilmTmdb:
    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        assert (media_type, tmdb_id) == ("movie", 42)
        return {"id": 42, "title": "Fixture Film", "release_date": "2024-01-01"}


async def _configure_point_unlock(runtime, enabled, points, unlock_limit):
    ref = await runtime.secrets.put({"api_key": "fixture-api-key"}, purpose="search_credential", owner_ref="search:dian115", created_at_ms=wall_time_ms())
    config = {
        "sources": [{"id": "pansou", "enabled": True}, {"id": "dian115", "enabled": True}],
        "max_hits": 2,
        "max_keywords": 1,
        "pansou": {"base_url": "https://pansou.invalid"},
        "dian115": {
            "sdk_binding_ref": "fixture",
            "credential_ref": ref,
            "unlock": {"enabled": enabled, "max_points_per_run": points, "max_unlocks_per_run": unlock_limit},
        },
    }
    async with runtime.db.transaction() as tx:
        await runtime.config.update_in(tx, 1, {"search": config}, "test", credential_command=True)


async def _create_fixture_film_subscription(client, binding):
    response = await client.post(
        "/api/media/subscriptions",
        json={
            "media_type": "movie",
            "tmdb_id": 42,
            "title": "Fixture Film",
            "target": {"binding_id": binding, "root_id": "0"},
            "policy": {"generate_strm": False, "postprocess": {"notify": False, "emby_refresh": False}},
        },
        headers={"Idempotency-Key": "create"},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["subscription"]


async def _submit(client, base, sub, action):
    reply = await client.post(base + "/" + action, json={"expected_revision": sub["revision"]}, headers={"Idempotency-Key": action})
    assert reply.status_code == 202, reply.text
    return reply.json()["data"]["job_id"]


async def _candidates(client, job_id):
    reply = await client.get(f"/api/media/search-results/{job_id}/candidates")
    assert reply.status_code == 200, reply.text
    return reply.json()["data"]["items"]


async def _assert_preview_keeps_shares_locked(client, runtime, world, base, sub):
    """A search preview rejects the wrong magnets and lists both paid shares as locked, without paying, receiving or notifying."""
    preview_id = await _submit(client, base, sub, "search")
    assert await runtime.run_once(runtime.jobs.clock())
    preview_rows = await _candidates(client, preview_id)
    assert [(row["decision"], row["reason_code"]) for row in preview_rows if row["source_hint"] == "pansou"] == [
        ("rejected", "MEDIA_TITLE_MISMATCH"),
        ("rejected", "MEDIA_TITLE_MISMATCH"),
    ]
    assert [(row["access_state"], row["reason_code"]) for row in preview_rows if row["source_hint"] == "dian115"] == [
        ("locked", "RESOURCE_ACCESS_REQUIRED"),
        ("locked", "RESOURCE_ACCESS_REQUIRED"),
    ]
    assert world.calls == ["pansou", "/api/portal/openapi/list-shares"] and not world.paid and not world.receives
    assert not await runtime.db.fetchall("SELECT 1 FROM mw_operation_receipts")
    assert not await runtime.db.fetchall("SELECT 1 FROM mw_outbox")


async def _settle_run(runtime, run_id):
    """Run the job on a clock that moves 5 s whenever the runner is idle; returns the settled job and that clock."""
    now = runtime.jobs.clock()
    runtime.jobs.clock = lambda: now
    for _ in range(20):
        if not await runtime.run_once(now):
            now += 5_000
        run = await runtime.jobs.get(run_id)
        if run["state"] in {"succeeded", "partial_success", "failed", "waiting_review"}:
            return run, now
    pytest.fail(f"Run did not settle: {run}")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "points", "unlock_limit", "expected"),
    [(True, 3, 1, None), (True, 2, 1, "UNLOCK_BUDGET_EXCEEDED"), (True, 3, 0, "UNLOCK_BUDGET_EXCEEDED"), (False, 0, 0, "UNLOCK_BUDGET_REQUIRED")],
)
async def test_run_can_unlock_matching_later_source_within_budget(tmp_path, monkeypatch, enabled, points, unlock_limit, expected):
    world = _PaidShare(expected)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _no_uncontrolled_http)
    monkeypatch.setattr(PansouSource, "_get", staticmethod(_pansou_wrong_magnets(world.calls)))
    monkeypatch.setattr(Share115Client, "snap", _share_snapshot(world.name, world.digest, world.calls))
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = _ShareFileDrive(world.name, world.digest, world.receives)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    runtime = app.state.media_workflows

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime.search_sites.dian115_bindings["fixture"] = _Point115Sdk(world)
        runtime.search.catalog._gateway = _FixtureFilmTmdb()
        binding = (await runtime.library.confirm_binding(None, "principal", credential_ref("fixture-target"))).binding_id
        await _configure_point_unlock(runtime, enabled, points, unlock_limit)
        sub = await _create_fixture_film_subscription(client, binding)
        base = f"/api/media/subscriptions/{sub['subscription_id']}"
        await _assert_preview_keeps_shares_locked(client, runtime, world, base, sub)

        run_id = await _submit(client, base, sub, "run")
        run, now = await _settle_run(runtime, run_id)

        checkpoint = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='search'", (run_id,))
        discovery = json.loads(checkpoint["checkpoint_json"])["discovery"]
        assert len(discovery["hits"]) == 2 and all(hit["provenance"][0]["source_id"] == "pansou" for hit in discovery["hits"])
        rows = await _candidates(client, run_id)
        matching = next(row for row in rows if row["source_hint"] == "dian115" and row["media"]["title"] == "Fixture Film")
        receipts = await runtime.db.fetchall("SELECT job_id,state,intent_json,receipt_json FROM mw_operation_receipts WHERE kind='resource.unlock'")
        if expected is not None:
            assert matching["reason_code"] == expected
            assert not receipts and not world.paid and not world.receives
            assert world.calls.count("/api/portal/openapi/list-shares") == 3
            return

        assert matching["decision"] == "accepted" and matching["acquisition_mode"] == "pan115_receive"
        assert run["state"] == "succeeded" and run["result"]["verified_files"] == 1, run
        (receipt,) = receipts
        assert (receipt["job_id"], receipt["state"], json.loads(receipt["intent_json"])["cost"]) == (run_id, "confirmed", 3)
        assert set(json.loads(receipt["receipt_json"])) == {"secret_ref"}
        assert world.paid and world.receives == ["12"]
        assert await _submit(client, base, sub, "run") == run_id
        assert not await runtime.run_once(now)
        assert world.calls.count("/api/portal/openapi/unlock") == 1


class _LostUnlock:
    """What the restart test's fakes share with it: source account, whether the source proves the unlock, charges and the clock."""

    def __init__(self):
        self.calls = []
        self.received = []
        self.debit_count = 0
        self.offer_proof = False
        self.account = "fixture-original"
        self.name, self.digest = "Fixture Film (2024).mkv", "1" * 40
        self.now = 0


def _no_real_http(*args, **kwargs):
    pytest.fail("Unexpected real HTTP transport")


class _RestartSdk:
    """Charges the unlock once and loses the reply; later listings prove the unlock only when ``offer_proof`` is set."""

    def __init__(self, world):
        self.world = world

    async def account_identity(self, app):
        return self.world.account

    async def request(self, app, path, params):
        world = self.world
        world.calls.append((world.account, path))
        if path == "/api/portal/openapi/unlock":
            assert params == {"share_id": "paid"} and world.debit_count == 0
            world.debit_count += 1
            raise TimeoutError("simulated lost acknowledgement after charge")
        assert path == "/api/portal/openapi/list-shares"
        paid = {"share_id": "paid", "title": "Fixture Film (2024)", "share_kind": "115", "unlock_points": 3}
        if world.offer_proof:
            paid.update(is_unlocked=True, share_url="https://115.com/s/synthetic", password="test")
        else:
            paid["is_unlocked"] = False
        untouched = {"share_id": "untouched", "title": paid["title"], "share_kind": "115", "unlock_points": 1, "is_unlocked": False}
        return {"total": 2, "items": [paid, untouched]}


class _AnyFilmTmdb:
    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        return {"id": tmdb_id, "title": "Fixture Film", "release_date": "2024-01-01"}


@asynccontextmanager
async def _unlock_session(path, drive, world):
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    runtime = app.state.media_workflows
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        runtime.jobs.clock = lambda: world.now
        runtime.search_sites.dian115_bindings["fixture"] = _RestartSdk(world)
        runtime.search.catalog._gateway = _AnyFilmTmdb()
        yield client, runtime


async def _media_request(client, method, route, *, body=None, key=None, status=200):
    response = await client.request(method, "/api/media/" + route, json=body, headers={"Idempotency-Key": key} if key else None)
    assert response.status_code == status, response.text
    return response.json()["data"]


async def _lose_unlock_acknowledgement(client, runtime, world):
    """Run a subscription until the unlock is charged and its reply lost; returns the job, its reconciling view and the unlock's key."""
    binding = (await runtime.library.confirm_binding(None, "principal", credential_ref("fixture-target"))).binding_id
    ref = await runtime.secrets.put({"api_key": "fixture-key"}, purpose="search_credential", owner_ref="search:dian115", created_at_ms=world.now)
    async with runtime.db.transaction() as tx:
        await runtime.config.update_in(
            tx,
            1,
            {
                "search": {
                    "sources": [{"id": "dian115", "enabled": True}],
                    "max_keywords": 1,
                    "dian115": {
                        "sdk_binding_ref": "fixture",
                        "credential_ref": ref,
                        "unlock": {"enabled": True, "max_points_per_run": 10, "max_unlocks_per_run": 3},
                    },
                }
            },
            "test",
            credential_command=True,
        )
    definition = await _media_request(
        client,
        "POST",
        "subscriptions",
        key="create",
        status=201,
        body={"media_type": "movie", "tmdb_id": 42, "title": "Fixture Film", "target": {"binding_id": binding, "root_id": "0"}},
    )
    sub = definition["subscription"]
    receipt = await _media_request(
        client,
        "POST",
        f"subscriptions/{sub['subscription_id']}/run",
        key="run",
        status=202,
        body={"expected_revision": sub["revision"]},
    )
    job_id = receipt["job_id"]
    job_url = f"jobs/{job_id}"
    clock = [world.now]
    await advance_job(runtime.runner, runtime.jobs, job_id, now=clock, states={"reconciling", "failed", "waiting_review"})
    world.now = clock[0]
    pending = await _media_request(client, "GET", job_url)
    assert pending["state"] == "reconciling"
    checkpoint = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='select'", (job_id,))
    assert json.loads(checkpoint[0])["unlock_pending"]
    (receipt,) = await runtime.db.fetchall("SELECT operation_key,state FROM mw_operation_receipts WHERE kind='resource.unlock'")
    operation_key = receipt["operation_key"]
    assert receipt["state"] == "unknown" and world.debit_count == 1 and not world.received
    return job_id, pending, operation_key


async def _assert_changed_account_waits_for_review(client, runtime, world, job_id, after_control, receipt, later, first_call_count, operation_key):
    """A replacement account cannot prove the charge: the run waits for review until the original account proves it and the cancel completes."""
    job_url = f"jobs/{job_id}"
    assert after_control["state"] == "waiting_review" and after_control["error"]["code"] == "SOURCE_ACCOUNT_CHANGED"
    assert receipt["state"] == "unknown" and not later
    cancel_body = {"expected_revision": after_control["revision"]}
    requested = await _media_request(client, "POST", job_url + "/cancel", key="review-cancel", status=202, body=cancel_body)
    assert requested["state"] == "cancel_requested"
    assert await runtime.run_once(world.now)
    review = await _media_request(client, "GET", job_url)
    assert (review["state"], review["effects"]["unknown_operations"]) == ("waiting_review", 1)
    assert review["actions"]["cancel"] and not review["actions"]["resume"]
    assert not await runtime.run_once(world.now)
    assert await _media_request(client, "POST", job_url + "/cancel", key="review-cancel", status=202, body=cancel_body) == requested
    assert not await runtime.run_once(world.now)
    assert world.calls[first_call_count:] == []

    world.account = "fixture-original"
    await _media_request(client, "POST", job_url + "/cancel", key="recheck-cancel", status=202, body={"expected_revision": review["revision"]})
    assert await runtime.run_once(world.now)
    final = await _media_request(client, "GET", job_url)
    assert (final["state"], final["effects"]["unknown_operations"]) == ("cancelled", 0)
    assert world.calls[first_call_count:] == [("fixture-original", "/api/portal/openapi/list-shares")]
    assert (await runtime.db.fetchone("SELECT state FROM mw_operation_receipts WHERE operation_key=?", (operation_key,)))[0] == "confirmed"
    assert world.debit_count == 1 and not world.received
    assert not await runtime.db.fetchall("SELECT 1 FROM mw_jobs WHERE parent_job_id=? AND kind NOT IN ('library.scan','library.analyze')", (job_id,))


async def _deliver_after_reconcile(client, runtime, world, job_url):
    for _ in range(20):
        if not await runtime.run_once(world.now):
            world.now += 5_000
        final = await _media_request(client, "GET", job_url)
        if final["state"] == "succeeded":
            return final
    pytest.fail(f"Reconciled subscription did not deliver: {final}")


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["owned", "unproven", "account_changed", "cancelled"])
async def test_unlock_response_lost_restarts_with_read_only_original_account_proof(tmp_path, monkeypatch, outcome):
    world = _LostUnlock()
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _no_real_http)
    monkeypatch.setattr(Share115Client, "snap", _share_snapshot(world.name, world.digest))
    path = tmp_path / "restart-unlock.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = _ShareFileDrive(world.name, world.digest, world.received)
    world.now = wall_time_ms()

    async with _unlock_session(path, drive, world) as (client, runtime):
        job_id, pending, operation_key = await _lose_unlock_acknowledgement(client, runtime, world)
    job_url = f"jobs/{job_id}"

    first_call_count = len(world.calls)
    world.offer_proof = outcome != "unproven"
    if outcome == "account_changed":
        world.account = "fixture-replacement"
    world.now += 5_000
    async with _unlock_session(path, drive, world) as (client, runtime):
        if outcome == "cancelled":
            await _media_request(
                client,
                "POST",
                job_url + "/cancel",
                key="cancel",
                status=202,
                body={"expected_revision": pending["revision"]},
            )
        assert await runtime.run_once(world.now)
        after_control = await _media_request(client, "GET", job_url)
        (receipt,) = await runtime.db.fetchall("SELECT operation_key,state,receipt_json FROM mw_operation_receipts WHERE kind='resource.unlock'")
        assert receipt["operation_key"] == operation_key and world.debit_count == 1 and not world.received
        later = world.calls[first_call_count:]
        if outcome == "account_changed":
            await _assert_changed_account_waits_for_review(client, runtime, world, job_id, after_control, receipt, later, first_call_count, operation_key)
            return
        assert later == [("fixture-original", "/api/portal/openapi/list-shares")]
        if outcome == "unproven":
            assert after_control["state"] == "reconciling" and receipt["state"] == "unknown"
            return
        assert receipt["state"] == "confirmed" and set(json.loads(receipt["receipt_json"])) == {"secret_ref"}
        if outcome == "cancelled":
            assert after_control["state"] == "cancelled"
            assert not await runtime.db.fetchall("SELECT 1 FROM mw_jobs WHERE parent_job_id=? AND kind NOT IN ('library.scan','library.analyze')", (job_id,))
            return
        assert after_control["state"] == "queued"
        final = await _deliver_after_reconcile(client, runtime, world, job_url)
        assert final["result"]["verified_files"] == 1 and world.received == ["12"]
        assert world.debit_count == 1 and world.calls[first_call_count:] == later
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_operation_receipts WHERE kind='resource.unlock'"))[0] == 1
