import asyncio
from types import SimpleNamespace

import pytest
import pytest_asyncio

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore


class ResponseUrl(str):
    pass


@pytest.mark.asyncio
async def test_life_events_use_the_verified_account_client(drive_env):
    drive, binding, client, library = drive_env
    calls = []

    async def life_list(payload, *, async_):
        calls.append((payload, async_))
        return {"state": True, "data": {"count": 0, "list": []}}

    client.life_list = life_list
    from services.media_workflows.accounts import AccountDrives

    accounts = AccountDrives(library, drive)
    result = await accounts.life_list(binding, {"show_type": 0, "start_time": 1, "end_time": 2})
    assert result["data"]["list"] == []
    assert calls == [({"show_type": 0, "start_time": 1, "end_time": 2}, True)]


@pytest.mark.asyncio
async def test_life_behavior_detail_uses_the_verified_account_client(drive_env):
    drive, binding, client, library = drive_env
    calls = []

    async def life_behavior_detail(payload, *, async_):
        calls.append((payload, async_))
        return {"state": True, "data": {"list": [], "next_page": 0}}

    client.life_behavior_detail = life_behavior_detail
    from services.media_workflows.accounts import AccountDrives

    payload = {"type": "move_file", "date": "2026-12-06", "limit": 32, "offset": 0}
    result = await AccountDrives(library, drive).life_behavior_detail(binding, payload)
    assert result["data"] == {"list": [], "next_page": 0}
    assert calls == [(payload, True)]


@pytest_asyncio.fixture
async def drive_env(tmp_path):
    from integrations.media_workflows.pan115_drive import Pan115Drive
    from services.media_workflows.stores.library import LibraryStore

    async def info(**kwargs):
        return {"state": True, "data": {"user_id": "123"}}

    await apply_migrations(tmp_path / "runtime.db")
    db = await Db.open(tmp_path / "runtime.db")
    store = LibraryStore(db, JobStore(db))
    client = SimpleNamespace(user_my_info=info)
    drive = Pan115Drive(store, cookie_reader=lambda: "fixture-cookie", client_factory=lambda _: client, min_interval_seconds=0)
    binding = await drive.verify_default_binding()
    yield drive, binding.binding_id, client, store
    await drive.close()
    await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("identity", [{"uid": 123}, {"uid": 123, "user_id": "123"}])
async def test_official_uid_reverifies_the_existing_account(drive_env, identity):
    drive, binding_id, client, store = drive_env
    original = await store.binding(binding_id)

    async def account(**kwargs):
        return {"state": True, "data": identity}

    client.user_my_info = account
    verified = await drive.verify_default_binding()
    assert verified.binding_id == binding_id
    assert verified.principal_digest == original.principal_digest
    assert verified.credential_revision == original.credential_revision


@pytest.mark.asyncio
async def test_inconsistent_provider_identity_cannot_verify_a_binding(drive_env):
    drive, binding_id, client, store = drive_env
    original = await store.binding(binding_id)

    async def account(**kwargs):
        return {"state": True, "data": {"uid": 456, "user_id": "123"}}

    client.user_my_info = account
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.verify_default_binding()
    assert exc.value.code == "CREDENTIAL_UNAVAILABLE"
    binding = await store.binding(binding_id)
    assert binding.state == "unavailable" and binding.principal_digest == original.principal_digest


@pytest.mark.asyncio
async def test_sdk_raw_pages_bind_cursor_parent_and_detect_unstable_count(drive_env):
    drive, binding, client, _ = drive_env
    calls = []
    data = [
        {"cid": "100", "pid": 0, "n": "Series", "pc": "pc-dir"},
        {"fid": 101, "cid": "0", "n": "movie.mkv", "s": "111", "sha": "A" * 40, "pc": "pc-file", "te": "100"},
    ]

    async def list_files(payload, *, async_):
        assert async_
        calls.append(payload)
        offset = payload["offset"]
        return {"state": True, "path": [{"cid": 0}], "offset": offset, "count": 2, "data": data[offset : offset + 1]}

    client.fs_files = list_files
    first = await drive.list_page(binding, "0", None, 1)
    assert first.entries[0].is_dir
    assert first.entries[0].file_id == "100"
    assert first.entries[0].parent_id == "0"
    assert first.next_cursor is not None
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.list_page(binding, "100", first.next_cursor, 1)
    assert exc.value.code == "VALIDATION_ERROR"
    second = await drive.list_page(binding, "0", first.next_cursor, 1)
    assert not second.entries[0].is_dir
    assert second.entries[0].pickcode == "pc-file"
    assert second.entries[0].modified_at_ms == 100000
    assert second.next_cursor is None and second.complete
    assert all(call["cur"] == 1 and call["aid"] == 1 and call["cid"] == "0" for call in calls)


@pytest.mark.asyncio
async def test_rate_limit_errors_never_become_empty_directory(drive_env):
    drive, binding, client, _ = drive_env

    async def blocked(*args, **kwargs):
        return {"state": False, "errno": 590075, "error": "secret response detail"}

    client.fs_files = blocked
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.list_page(binding, "1", None, 50)
    assert exc.value.code == "PROVIDER_RATE_LIMITED" and exc.value.retryable
    assert "secret" not in str(exc.value)


@pytest.mark.asyncio
async def test_redirected_parent_never_becomes_empty_directory(drive_env):
    drive, binding, client, _ = drive_env

    async def wrong_parent(*args, **kwargs):
        return {"state": True, "path": [{"cid": "0"}], "count": 0, "offset": 0, "data": []}

    client.fs_files = wrong_parent
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.list_page(binding, "1", None, 50)
    assert exc.value.code == "SCAN_INCOMPLETE"


@pytest.mark.asyncio
async def test_stat_playback_uses_caller_ua_and_only_sdk_download_headers(drive_env):
    drive, binding, client, _ = drive_env

    async def stat(file_id, *, async_):
        assert async_ and file_id == "111"
        return {
            "state": True,
            "data": [{"file_id": "111", "category_id": "0", "file_name": "movie.mkv", "file_size": "4", "pick_code": "abcdef12345678901"}],
        }

    async def download(pickcode, *, user_agent, async_):
        assert pickcode == "abcdef12345678901"
        assert async_ and user_agent == "Emby test/1.0"
        result = ResponseUrl("https://cdn.example.test/content?t=1730000000&f=3")
        result.headers = {"User-Agent": user_agent, "Cookie": "download_only=value", "Referer": "https://origin.example.test"}
        return result

    client.fs_file = stat
    client.download_url = download
    target = await drive.resolve_playback(binding, "111", "Emby test/1.0")
    assert target.requires_cookie and target.ua_bound
    assert target.expires_at_ms == 1730000000000
    assert target.headers == {"User-Agent": "Emby test/1.0", "Cookie": "download_only=value"}


@pytest.fixture
def playback_downloads(drive_env):
    drive, binding, client, store = drive_env
    now = [2_000_000_000_000]
    store.jobs.clock = lambda: now[0]
    state = {"pickcode": "abcdefghijklmnopq", "exists": True, "calls": [], "expires_in_ms": 600_000}

    async def stat(file_id, **kwargs):
        if not state["exists"]:
            return {"state": False, "errno": 20018}
        return {
            "state": True,
            "data": [{"file_id": file_id, "category_id": "0", "file_name": "movie.mkv", "file_size": "4000", "pick_code": state["pickcode"]}],
        }

    async def download(pickcode, *, user_agent, **kwargs):
        state["calls"].append((pickcode, user_agent))
        await asyncio.sleep(0)
        return ResponseUrl(f"https://cdn.example.test/content?t={(now[0] + state['expires_in_ms']) // 1000}&f=1&issue={len(state['calls'])}")

    client.fs_file = stat
    client.download_url = download
    return drive, binding, state, now


@pytest.mark.asyncio
async def test_concurrent_playback_and_seeks_reuse_one_provider_url(playback_downloads):
    drive, binding, state, _ = playback_downloads
    targets = await asyncio.gather(*(drive.resolve_playback(binding, "111", "Lavf/59.27.100") for _ in range(4)))
    assert len({target.url for target in targets}) == 1
    assert len(state["calls"]) == 1
    later = await drive.resolve_playback(binding, "111", "Lavf/59.27.100")
    assert later.url == targets[0].url and len(state["calls"]) == 1


@pytest.mark.asyncio
async def test_rechecking_same_account_preserves_active_playback_url(playback_downloads):
    drive, binding, state, _ = playback_downloads
    original = await drive.resolve_playback(binding, "111", "Lavf/59.27.100")
    await drive.verify_default_binding()
    replayed = await drive.resolve_playback(binding, "111", "Lavf/59.27.100")
    assert replayed.url == original.url
    assert len(state["calls"]) == 1


@pytest.mark.asyncio
async def test_failed_forced_identity_check_discards_playback_cache(playback_downloads, drive_env):
    drive, binding, state, _ = playback_downloads
    client = drive_env[2]
    original = await drive.resolve_playback(binding, "111", "Emby")
    previous = client.user_my_info

    async def unauthorized(**kwargs):
        return {"state": False, "errno": 99}

    client.user_my_info = unauthorized
    with pytest.raises(MediaWorkflowError):
        await drive.verify_default_binding()
    client.user_my_info = previous
    await drive.verify_default_binding()
    assert (await drive.resolve_playback(binding, "111", "Emby")).url != original.url
    assert len(state["calls"]) == 2


@pytest.mark.asyncio
async def test_playback_cache_separates_ua_file_identity_and_credential_revision(playback_downloads):
    drive, binding, state, _ = playback_downloads
    original = await drive.resolve_playback(binding, "111", "Emby")
    await drive.resolve_playback(binding, "111", "Other player")
    await drive.resolve_playback(binding, "222", "Emby")
    assert (await drive.resolve_playback(binding, "111", "Emby")).url == original.url
    state["pickcode"] = "differentpickcode"
    changed = await drive.resolve_playback(binding, "111", "Emby")
    assert changed.url != original.url
    drive._read_cookie = lambda: "rotated-fixture-cookie"
    rotated = await drive.resolve_playback(binding, "111", "Emby")
    assert rotated.url != changed.url and len(state["calls"]) == 5
    await drive.close()
    assert (await drive.resolve_playback(binding, "111", "Emby")).url != rotated.url


@pytest.mark.asyncio
@pytest.mark.parametrize(("expires_in_ms", "advance_ms"), [(600_000, 300_000), (40_000, 25_000)])
async def test_playback_cache_refreshes_at_ttl_or_before_provider_expiry(playback_downloads, expires_in_ms, advance_ms):
    drive, binding, state, now = playback_downloads
    state["expires_in_ms"] = expires_in_ms
    original = await drive.resolve_playback(binding, "111", "Emby")
    now[0] += advance_ms - 1
    assert (await drive.resolve_playback(binding, "111", "Emby")).url == original.url
    now[0] += 1
    assert (await drive.resolve_playback(binding, "111", "Emby")).url != original.url
    assert len(state["calls"]) == 2


@pytest.mark.asyncio
async def test_cached_playback_still_verifies_remote_file_and_account(playback_downloads):
    drive, binding, state, _ = playback_downloads
    await drive.resolve_playback(binding, "111", "Emby")
    state["exists"] = False
    with pytest.raises(MediaWorkflowError):
        await drive.resolve_playback(binding, "111", "Emby")
    state["exists"] = True
    drive._read_cookie = lambda: ""
    with pytest.raises(MediaWorkflowError) as error:
        await drive.resolve_playback(binding, "111", "Emby")
    assert error.value.code == "CREDENTIAL_UNAVAILABLE"
    assert len(state["calls"]) == 1


@pytest.mark.asyncio
async def test_free_space_requires_exact_bytes(drive_env):
    drive, binding, client, _ = drive_env

    async def exact(**kwargs):
        return {"state": True, "data": {"all_remain": {"size": "0", "size_format": "0B"}}}

    async def unknown(**kwargs):
        return {"state": True, "data": {"all_remain": {"size_format": "1 GB"}}}

    client.fs_index_info = exact
    assert await drive.free_space_bytes(binding) == 0
    client.fs_index_info = unknown
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.free_space_bytes(binding)
    assert exc.value.code == "TARGET_SPACE_UNKNOWN"


@pytest.mark.asyncio
async def test_staging_cleanup_requires_confirmed_creation_and_empty_observation(drive_env):
    drive, binding, client, store = drive_env
    deleted = []

    async def stat(file_id, **kwargs):
        return {"state": True, "data": [{"category_id": file_id, "parent_id": "0", "category_name": "staging"}]}

    async def list_files(payload, **kwargs):
        return {"state": True, "path": [{"cid": "300"}], "count": 0, "offset": 0, "data": []}

    async def delete(file_id, **kwargs):
        deleted.append(file_id)
        return {"state": True}

    client.fs_file = stat
    client.fs_files = list_files
    client.fs_delete = delete
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.remove_empty_dir(binding, "300", "unknown-staging")
    assert exc.value.code == "STAGING_OWNERSHIP_UNPROVEN"
    assert deleted == []

    from domain.media_workflows.models import CommandContext, JobCommand

    job = await store.jobs.create(
        JobCommand("library.scan", "0", "cleanup", {}, 1, "library:default", CommandContext("system:test", "system", "req", "trace", "native:test"))
    )
    claim = await store.jobs.claim("fixture", store.jobs.clock(), 10000)
    await store.jobs.checkpoint(claim, "mkdir", {"state": "running"})
    await store.db.execute(
        """
        INSERT INTO mw_operation_receipts (operation_key,job_id,step_key,kind,binding_id,state,request_digest,intent_json,receipt_json,updated_at_ms)
        VALUES ('staging-key',?,'mkdir','staging.mkdir',?,'confirmed','digest','{"parent_id":"0"}','{"file_id":"300","parent_id":"0"}',1)
        """,
        (job.job_id, binding),
    )
    await drive.remove_empty_dir(binding, "300", "staging-key")
    assert deleted == [{"fid": "300", "pid": "0"}]


@pytest.mark.asyncio
async def test_explicit_delete_uses_existing_parent_and_refuses_root(drive_env):
    drive, binding, client, _ = drive_env
    deleted = []

    async def stat(file_id, **kwargs):
        return {"state": True, "data": [{"category_id": file_id, "parent_id": "200", "category_name": "selected"}]}

    async def delete(payload, **kwargs):
        deleted.append(payload)
        return {"state": True}

    async def nonempty(payload, **kwargs):
        return {"state": True, "path": [{"cid": "300"}], "count": 1, "offset": 0, "data": []}

    async def empty(payload, **kwargs):
        return {"state": True, "path": [{"cid": "300"}], "count": 0, "offset": 0, "data": []}

    client.fs_file, client.fs_delete = stat, delete
    with pytest.raises(MediaWorkflowError, match="文件或目录 ID"):
        await drive.delete(binding, "0", "root")
    assert not deleted
    client.fs_files = nonempty
    with pytest.raises(MediaWorkflowError):
        await drive.delete(binding, "300", "selected-with-uncertain-children")
    assert not deleted
    client.fs_files = empty
    await drive.delete(binding, "300", "selected")
    assert deleted == [{"fid": "300", "pid": "200"}]


@pytest.mark.asyncio
async def test_write_timeout_is_unknown_and_never_replayed(drive_env):
    drive, binding, client, _ = drive_env
    calls = []

    async def copy(file_id, pid, **kwargs):
        calls.append((file_id, pid))
        raise TimeoutError

    client.fs_copy = copy
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.copy(binding, "123", "0", "copy-op")
    assert exc.value.code == "OPERATION_OUTCOME_UNKNOWN" and not exc.value.retryable
    assert calls == [("123", "0")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ({"state": False, "message": "提取码不正确。"}, "SHARE_ACCESS_REJECTED"),
        ({"state": "0", "errno": 1234567, "msg": "Invalid receive_code"}, "SHARE_ACCESS_REJECTED"),
        ({"state": 0, "error": "Wrong extraction code."}, "SHARE_ACCESS_REJECTED"),
        ({"error": "访问码错误"}, "OPERATION_OUTCOME_UNKNOWN"),
        ({"state": False, "error": "checking receive_code timed out"}, "OPERATION_OUTCOME_UNKNOWN"),
        ({"state": False, "error": "未确认访问码错误"}, "OPERATION_OUTCOME_UNKNOWN"),
        ({"state": False, "errno": 990009, "error": "访问码错误"}, "OPERATION_OUTCOME_UNKNOWN"),
        ({"state": False, "errno": 99, "error": "访问码错误"}, "CREDENTIAL_UNAVAILABLE"),
        ({"state": False, "errno": 91005, "error": "访问码错误"}, "TARGET_SPACE_LOW"),
    ],
)
async def test_receive_classifies_explicit_access_code_rejection(drive_env, response, expected):
    drive, binding, client, _ = drive_env

    async def stat(file_id, **kwargs):
        return {"state": True, "data": [{"cid": file_id, "pid": "0", "n": "staging"}]}

    async def rejected(payload, **kwargs):
        return {**response, "detail": "fixture-upstream-diagnostic"}

    client.fs_file = stat
    client.share_receive = rejected
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.receive_share_file(binding, "fixture-share-id", "fixture-passcode", "77", "300")
    assert exc.value.code == expected
    assert "fixture-" not in str(exc.value)


@pytest.mark.asyncio
async def test_other_writes_do_not_classify_share_access_errors(drive_env):
    drive, binding, client, _ = drive_env

    async def rejected(*args, **kwargs):
        return {"state": False, "error": "分享访问码错误"}

    client.fs_copy = rejected
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.copy(binding, "123", "0", "copy-op")
    assert exc.value.code == "OPERATION_OUTCOME_UNKNOWN"


@pytest.mark.asyncio
async def test_locked_sdk_contract_runtime_fake_transport(tmp_path):
    import httpx

    from integrations.media_workflows.pan115_drive import Pan115Drive, _SdkClient
    from services.media_workflows.stores.library import LibraryStore

    calls = []

    async def response(request):
        calls.append((request.method, request.url.host, request.url.path, dict(request.url.params), request.content))
        assert "UID=123_A1_1" in request.headers["Cookie"]
        if request.url.params.get("ac") == "get_user_aq":
            return httpx.Response(200, json={"state": True, "data": {"user_id": 123}})
        if request.url.path == "/files":
            return httpx.Response(200, json={"state": True, "path": [{"cid": 0}], "offset": 0, "count": 0, "data": []})
        if request.url.path == "/android/files/batch_rename":
            return httpx.Response(200, json={"state": True})
        if request.url.path == "/files/get_info":
            return httpx.Response(200, json={"state": True, "data": [{"category_id": "100", "parent_id": "0", "category_name": "test"}]})
        pytest.fail(f"unexpected SDK fixture request {request.url.path}")

    transport = httpx.MockTransport(response)

    def make_sdk(cookie):
        return _SdkClient(cookie, transport=transport)

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    drive = Pan115Drive(
        LibraryStore(db, JobStore(db)), cookie_reader=lambda: "UID=123_A1_1; CID=test; SEID=test", client_factory=make_sdk, min_interval_seconds=0
    )
    try:
        binding = await drive.verify_default_binding()
        assert (await drive.list_page(binding.binding_id, "0", None, 10)).complete
        assert (await drive.rename(binding.binding_id, "100", "test", "rename-op")).name == "test"
        assert calls[1][3]["cid"] == "0"
        assert calls[1][3]["record_open_time"] == "0"
        assert calls[2][3]["ac"] == "get_user_aq"
        assert calls[3][0] == "POST"
        assert calls[3][4] == b"files_new_name%5B100%5D=test"
        assert calls[4][3]["file_id"] == "100"
    finally:
        await drive.close()
        await db.close()


@pytest.mark.asyncio
async def test_share_playback_uses_the_installed_sdks_response_and_checks_file_id(drive_env):
    from p115client import P115Client

    drive, binding, client, _ = drive_env
    observed = {"fid": "120", "fn": "film.mkv", "fs": 24, "url": {"url": "https://files.115.com/movie?f=1"}}

    async def transport(payload, *, app, async_, headers):
        assert async_ and headers["User-Agent"] == "fixture-player"
        assert payload == {"file_id": "120", "share_code": "demo", "receive_code": "stub"}
        return {"state": True, "data": observed}

    client.share_download_url_app = transport
    client.share_download_url = P115Client.share_download_url.__get__(client)
    credential = {"share_code": "demo", "receive_code": "stub"}
    target = await drive.resolve_share_playback(binding, credential, "120", "fixture-player")
    assert target.ua_bound and target.url == observed["url"]["url"]
    observed["fid"] = "121"
    with pytest.raises(MediaWorkflowError) as mismatch:
        await drive.resolve_share_playback(binding, credential, "120", "fixture-player")
    assert mismatch.value.code == "PLAYBACK_UNAVAILABLE"


@pytest.mark.asyncio
async def test_cookie_expiry_invalidates_a_previously_verified_client(drive_env):
    drive, binding, client, store = drive_env

    async def expired(*args, **kwargs):
        return {"state": False, "errno": 99}

    client.fs_files = expired
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.list_page(binding, "0", None, 50)
    assert exc.value.code == "CREDENTIAL_UNAVAILABLE"
    assert (await store.binding(binding)).state == "unavailable"


@pytest.mark.asyncio
async def test_route_not_found_cannot_prove_a_cloud_file_is_missing(drive_env):
    import httpx

    drive, binding, client, _ = drive_env

    async def broken_endpoint(*args, **kwargs):
        request = httpx.Request("GET", "https://webapi.115.com/files/get_info")
        httpx.Response(404, request=request).raise_for_status()

    client.fs_file = broken_endpoint
    with pytest.raises(MediaWorkflowError) as exc:
        await drive.stat(binding, "444")
    assert exc.value.code == "UPSTREAM_ERROR"
    assert exc.value.retryable
