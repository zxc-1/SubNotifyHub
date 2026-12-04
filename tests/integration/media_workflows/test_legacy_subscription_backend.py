import json
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

from application.usecases.subscription_entrypoints import get_subscription_backend, library_actor, subscription_payload
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import MediaActor
from forward_bridge.legacy_subscription_backend import LegacySubscriptionBackend


def _row(uid, seasons, *, media="tv"):
    return {
        "subscription_info": {"uuid": uid, "name": "Fixture", "type": media, "cron": "0 2 * * *"},
        "params": {"tmdb_id": "42", "selected_seasons": seasons, "preserve": uid, "user_custom_links": []},
    }


def _legacy_read(state, path):
    state.reads.append(path)
    if path == "list":
        if state.on_list:
            state.on_list()
        return {"items": list(state.rows.values()), "total": len(state.rows)}
    if path == "config/defaults":
        return {"cron": "0 2 * * *"}
    if path == "search-tv-shows":
        return [{"id": 42, "name": "Fixture", "poster_path": "/fixture.jpg"}]
    pytest.fail(f"unexpected legacy GET {path}")


def _legacy_write(state, request, method, path):
    """Apply one write; None means the fake reports success with an empty payload or the created UUID."""
    state.writes.append((method, path))
    if (method, path) == ("POST", "create"):
        params = json.loads(request.content)
        state.rows["created-tv"] = {**_row("created-tv", []), "params": params}
        return {"uuid": "created-tv"} if state.return_created_uuid else {}
    if method == "PUT":
        assert path in state.rows
        body = json.loads(request.content)
        state.rows[path].update(body)
    elif method == "DELETE":
        del state.rows[path]
    else:
        assert method == "POST" and path.removesuffix("/execute") in state.rows
        if not state.execute_ok:
            return httpx.Response(200, json={"code": 500, "message": "fixture execution failed"})
    return {}


def _mediahelp(state):
    """A fake MediaHelp subscription API backed by ``state.rows``."""

    def respond(request):
        assert request.url.host == "mediahelp.example.test"
        method, path = request.method, request.url.path.removeprefix("/api/v1/subscription/")
        data = _legacy_read(state, path) if method == "GET" else _legacy_write(state, request, method, path)
        if isinstance(data, httpx.Response):
            return data
        return httpx.Response(200, json={"code": 0, "data": data})

    return respond


@pytest_asyncio.fixture
async def legacy(monkeypatch, tmp_path):
    from forward_bridge import (
        config,
        endpoints,
        mediahelp_subscription_gateway,
        sub_cache,
        sub_ops,
        subscription_coordination,
        subscription_events,
        subscription_receipts,
    )

    settings = SimpleNamespace(MEDIA_SUBSCRIPTION_BACKEND="mediahelp", MEDIAHELP_BASE="https://mediahelp.example.test", ENABLE_SEASON_FILTER=True)
    state = SimpleNamespace(rows={}, writes=[], reads=[], notifications=[], settings=settings, on_list=None, return_created_uuid=True, execute_ok=True)
    monkeypatch.setattr("ports.settings_provider._PROVIDER_SINGLETON", lambda: settings)
    monkeypatch.setattr(config, "_cur_settings", lambda: settings)
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)
    monkeypatch.setattr(sub_cache, "SUB_CACHE", {})
    monkeypatch.setattr(sub_cache, "SUB_CACHE_INSTANCE_KEY", "")
    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(endpoints, "mediahelp_headers", lambda **kwargs: {})

    async def notify(event, data):
        state.notifications.append(event)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_mediahelp(state))) as client:

        async def get_client():
            return client

        async def no_tmdb(*args, **kwargs):
            pytest.fail("unexpected external TMDB lookup")

        monkeypatch.setattr(endpoints, "get_client", get_client)
        monkeypatch.setattr(endpoints, "mh_request", client.request)
        monkeypatch.setattr(mediahelp_subscription_gateway, "fetch_tmdb_by_id", no_tmdb)
        monkeypatch.setattr(subscription_events, "notify_mediahelp", notify)
        monkeypatch.setattr(sub_ops, "notify_mediahelp", notify)
        # Bootstrap registers the compatibility backend at startup; mirror that wiring here.
        monkeypatch.setattr("application.usecases.subscription_entrypoints._legacy_backend", LegacySubscriptionBackend())
        yield state, get_subscription_backend(), library_actor("forward", "fixture")


@pytest.mark.asyncio
async def test_legacy_ensure_reports_created_reused_and_extended_uuid_with_s00(legacy):
    state, backend, actor = legacy
    body = subscription_payload(42, "Fixture", "tv", 0)
    created = await backend.ensure(actor, body, "create")
    assert (created["subscription_id"], created["created"], created["changed"], created["job_receipt"]) == ("created-tv", True, True, None)
    assert created["backend_instance_id"] == backend.backend_instance_id
    assert state.rows["created-tv"]["params"]["selected_seasons"] == [0]
    unchanged = await backend.ensure(actor, body, "same-season")
    assert (unchanged["subscription_id"], unchanged["created"], unchanged["changed"]) == ("created-tv", False, False)
    updated = await backend.ensure(actor, subscription_payload(42, "Fixture", "tv", 1), "next-season")
    assert (updated["subscription_id"], updated["created"], updated["changed"]) == ("created-tv", False, True)
    assert state.rows["created-tv"]["params"]["selected_seasons"] == [0, 1]
    assert state.writes == [("POST", "create"), ("PUT", "created-tv"), ("POST", "created-tv/execute")]
    assert state.notifications == ["mediahelp_sub_created", "mediahelp_sub_already", "mediahelp_sub_updated_seasons", "mediahelp_sub_updated_seasons"]


@pytest.mark.asyncio
async def test_legacy_nested_uuid_list_get_and_targeted_commands(legacy):
    state, backend, actor = legacy
    state.rows.update(first=_row("first", [1]), second=_row("second", [0]), film=_row("film", [], media="movie"))
    page = await backend.list(actor, media_type="tv", limit=1)
    assert [item["subscription_id"] for item in page["items"]] == ["first"]
    assert page["total"] == 2 and page["next_cursor"]
    page = await backend.list(actor, media_type="tv", limit=1, cursor=page["next_cursor"])
    assert [item["subscription_id"] for item in page["items"]] == ["second"] and page["next_cursor"] is None
    item = await backend.get(actor, "second")
    assert (item["tmdb_id"], item["media_type"], item["title"], item["selection"]["seasons"]) == (42, "tv", "Fixture", [0])
    existing = await backend.ensure(actor, subscription_payload(42, "Fixture", "tv", 0), "ensure-special")
    assert existing["subscription_id"] == "second" and not existing["changed"]
    changed = await backend.update_selection(actor, "second", item["revision"], {"mode": "explicit", "seasons": [0, 3]}, "update")
    assert changed["changed"] and state.rows["second"]["params"]["selected_seasons"] == [0, 3]
    assert state.rows["second"]["params"]["preserve"] == "second" and state.rows["second"]["cron"] == "0 2 * * *"
    assert state.rows["first"]["params"]["selected_seasons"] == [1]
    await backend.run(actor, "second", item["revision"], "run")
    await backend.archive(actor, "second", item["revision"], "archive")
    assert set(state.rows) == {"first", "film"}
    assert state.writes == [("PUT", "second"), ("POST", "second/execute"), ("DELETE", "second")]


@pytest.mark.asyncio
async def test_legacy_source_append_uses_exact_uuid_and_reuses_115_link(legacy):
    state, backend, actor = legacy
    state.rows.update(first=_row("first", [1]), second=_row("second", [0]))
    url = "https://115.com/s/abc123"
    receipt = await backend.add_source(actor, "second", 0, url, "xy12", "source")
    assert receipt["subscription_id"] == "second" and receipt["changed"]
    assert state.rows["second"]["params"]["user_custom_links"] == [url + "?password=xy12"]
    repeated = await backend.add_source(actor, "second", 0, url, "xy12", "again")
    assert not repeated["changed"]
    assert not state.rows["first"]["params"]["user_custom_links"]
    assert state.writes == [("PUT", "second"), ("POST", "second/execute"), ("POST", "second/execute")]


@pytest.mark.asyncio
async def test_legacy_unknown_uuid_and_missing_scope_never_mutate_remote(legacy):
    state, backend, actor = legacy
    state.rows["first"] = _row("first", [1])
    unscoped = MediaActor("tg:elsewhere", False, frozenset())
    for action, args in (
        ("get", ("local-only",)),
        ("run", ("local-only", 0, "r")),
        ("update_selection", ("local-only", 0, {}, "u")),
        ("archive", ("local-only", 0, "a")),
        ("add_source", ("local-only", 0, "https://115.com/s/abc", None, "s")),
    ):
        with pytest.raises(MediaWorkflowError) as exc:
            await getattr(backend, action)(actor, *args)
        assert exc.value.code == "NOT_FOUND"
    state.reads.clear()
    for action, args in (
        ("ensure", (subscription_payload(42, "Fixture", "tv", 1), "create")),
        ("list", ()),
        ("get", ("first",)),
        ("run", ("first", 0, "r")),
        ("update_selection", ("first", 0, {}, "u")),
        ("pause", ("first", 0, "p")),
        ("archive", ("first", 0, "a")),
        ("add_source", ("first", 0, "https://115.com/s/abc", None, "s")),
        ("defaults", ()),
    ):
        with pytest.raises(MediaWorkflowError) as exc:
            await getattr(backend, action)(unscoped, *args)
        assert exc.value.code == "NOT_FOUND"
    with pytest.raises(MediaWorkflowError) as exc:
        await backend.pause(actor, "first", 0, "pause")
    assert exc.value.code == "ACTION_NOT_SUPPORTED"
    assert state.writes == [] and state.reads == []


@pytest.mark.asyncio
async def test_legacy_list_prefers_nested_uuid_over_a_shared_top_level_record_id(legacy):
    state, backend, actor = legacy
    state.rows.update(first=_row("first", [1]), second=_row("second", [0]))
    for row in state.rows.values():
        row["id"] = "42"
    state.rows["second"]["params"]["uuid"] = state.rows["second"]["subscription_info"].pop("uuid")
    second = await backend.get(actor, "second")
    assert second["selection"]["seasons"] == [0]
    with pytest.raises(MediaWorkflowError) as missing:
        await backend.run(actor, "42", 0, "wrong-id")
    assert missing.value.code == "NOT_FOUND" and not state.writes


@pytest.mark.asyncio
async def test_legacy_revalidates_uuid_under_the_guard_before_mutating(legacy):
    state, backend, actor = legacy
    state.rows["old"] = _row("old", [0])

    def replace_on_second_read():
        if state.reads.count("list") == 2:
            del state.rows["old"]
            state.rows["different"] = _row("different", [0])

    state.on_list = replace_on_second_read
    with pytest.raises(MediaWorkflowError) as exc:
        await backend.archive(actor, "old", 0, "archive")
    assert exc.value.code == "NOT_FOUND" and not state.writes


@pytest.mark.asyncio
async def test_legacy_adapter_kept_across_backend_switch_does_not_dispatch(legacy):
    state, backend, actor = legacy
    state.settings.MEDIA_SUBSCRIPTION_BACKEND = "native"
    with pytest.raises(MediaWorkflowError) as exc:
        await backend.run(actor, "native-local", 0, "run")
    assert exc.value.code == "MEDIAHELP_UNAVAILABLE"
    assert not state.reads and not state.writes


@pytest.mark.asyncio
async def test_legacy_backend_switch_during_remote_lookup_stops_create(legacy):
    state, backend, actor = legacy
    state.on_list = lambda: setattr(state.settings, "MEDIA_SUBSCRIPTION_BACKEND", "native")
    with pytest.raises(MediaWorkflowError) as exc:
        await backend.ensure(actor, subscription_payload(42, "Fixture", "tv", 0), "switch")
    assert exc.value.code == "MEDIAHELP_UNAVAILABLE" and not state.writes


@pytest.mark.asyncio
async def test_legacy_create_without_uuid_does_not_claim_one_of_two_remote_definitions(legacy):
    state, backend, actor = legacy
    state.return_created_uuid = False

    def concurrent_create():
        if "created-tv" in state.rows:
            state.rows["other-tv"] = _row("other-tv", [0])

    state.on_list = concurrent_create
    body = subscription_payload(42, "Fixture", "tv", 0)
    for key in ("create", "retry"):
        with pytest.raises(MediaWorkflowError) as exc:
            await backend.ensure(actor, body, key)
        assert exc.value.code == "MEDIAHELP_UNAVAILABLE"
    assert state.writes == [("POST", "create")]


@pytest.mark.asyncio
async def test_legacy_conflicting_explicit_uuids_prevent_a_remote_mutation(legacy):
    state, backend, actor = legacy
    state.rows["listed"] = {**_row("listed", [1]), "uuid": "different"}
    with pytest.raises(MediaWorkflowError) as exc:
        await backend.archive(actor, "listed", 0, "archive")
    assert exc.value.code == "MEDIAHELP_UNAVAILABLE" and not state.writes


@pytest.mark.asyncio
async def test_legacy_source_saved_survives_an_unconfirmed_execute(legacy):
    state, backend, actor = legacy
    state.rows["listed"] = _row("listed", [0])
    state.execute_ok = False
    assert await backend.defaults(actor) == {"cron": "0 2 * * *"}
    receipt = await backend.add_source(actor, "listed", 0, "https://115.com/s/fixture", None, "add")
    assert receipt == {"subscription_id": "listed", "changed": True, "execution": "unconfirmed"}
    assert state.rows["listed"]["params"]["user_custom_links"] == ["https://115.com/s/fixture"]
