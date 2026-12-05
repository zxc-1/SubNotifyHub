from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.fixture(autouse=True)
def empty_share_mapping(monkeypatch):
    from application.usecases.share_resolver import repo

    monkeypatch.setattr(repo, "init_db", lambda: None)
    monkeypatch.setattr(repo, "get_mapping", lambda _: None)


@pytest.mark.asyncio
async def test_native_manual_share_entry_uses_shared_recognition(monkeypatch):
    from application.usecases import subscription_entrypoints
    from tg_bot.features.share import resolve_no_tmdb

    recognize = AsyncMock(return_value={"ok": True, "tmdb_id": 21, "media_type": "tv", "season": 0})
    old = AsyncMock(return_value={"ok": False, "reason": "old-scanner"})
    monkeypatch.setattr(subscription_entrypoints, "native_selected", lambda: True)
    monkeypatch.setattr(subscription_entrypoints, "get_native_subscription_backend", lambda: SimpleNamespace(recognize_share=recognize))
    monkeypatch.setattr(resolve_no_tmdb, "_resolve_tmdb_module", lambda: SimpleNamespace(_resolve_tmdb_for_share=old))
    result = await resolve_no_tmdb._run_share_resolution(
        chat_id=1, user_id=2, share_url="https://115.com/s/fixture", hint_text="Example", hint_text_raw=None, season_hint=0
    )
    assert result["tmdb_id"] == 21
    assert recognize.call_args.kwargs["season"] == 0
    old.assert_not_awaited()


@pytest.mark.asyncio
async def test_native_ambiguous_result_prepares_existing_confirmation_store(monkeypatch):
    from application.usecases import subscription_entrypoints
    from application.usecases.share_resolver import repo
    from tg_bot.features.share import resolve_no_tmdb

    result = {"ok": False, "reason": "need_pick", "share_code": "fixture", "candidates": [{"tmdb_id": 21, "media_type": "movie", "title": "Example"}]}
    recognize = AsyncMock(return_value=result)
    calls = []
    monkeypatch.setattr(subscription_entrypoints, "native_selected", lambda: True)
    monkeypatch.setattr(subscription_entrypoints, "get_native_subscription_backend", lambda: SimpleNamespace(recognize_share=recognize))
    monkeypatch.setattr(repo, "init_db", lambda: calls.append("init"))
    monkeypatch.setattr(repo, "cleanup_pending", lambda: calls.append("cleanup"))

    def create_pending(**kwargs):
        assert calls == ["init", "cleanup"]
        calls.append(kwargs["candidates"])
        return "token"

    monkeypatch.setattr(repo, "create_pending_choice", create_pending)
    answer = await resolve_no_tmdb._run_share_resolution(
        chat_id=1, user_id=2, share_url="https://115.com/s/fixture", hint_text=None, hint_text_raw=None, season_hint=None
    )
    assert answer["token"] == "token"


@pytest.mark.asyncio
@pytest.mark.parametrize("password", [None, "fresh"])
async def test_native_entry_recovers_cached_password_without_overwriting_url(monkeypatch, password):
    from application.usecases import subscription_entrypoints
    from application.usecases.share_resolver import repo
    from domain.share115.url import parse_share_url
    from tg_bot.features.share import resolve_no_tmdb

    mapping = {"tmdb_id": 21, "media_type": "movie", "strength": "strong", "receive_code": "saved"}
    monkeypatch.setattr(repo, "get_mapping", lambda code: mapping if code == "fixture" else None)
    recognize = AsyncMock(return_value={"ok": True, "tmdb_id": 21})
    monkeypatch.setattr(subscription_entrypoints, "native_selected", lambda: True)
    monkeypatch.setattr(subscription_entrypoints, "get_native_subscription_backend", lambda: SimpleNamespace(recognize_share=recognize))
    url = "https://115.com/s/fixture" + (f"?password={password}" if password else "")
    await resolve_no_tmdb._run_share_resolution(chat_id=1, user_id=2, share_url=url, hint_text=None, hint_text_raw=None, season_hint=None)
    assert parse_share_url(recognize.call_args.args[1]) == ("fixture", password or "saved")
    assert recognize.call_args.kwargs["cached_mapping"] == mapping


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmed", [True, False])
async def test_native_recognition_saves_only_confirmed_mapping_for_next_message(monkeypatch, confirmed):
    from application.usecases import subscription_entrypoints
    from application.usecases.share_resolver import repo
    from tg_bot.features.share import resolve_no_tmdb

    saved = []
    result = {
        "ok": confirmed,
        "from": "auto",
        "reason": None if confirmed else "no_candidates",
        "tmdb_id": 21,
        "media_type": "tv",
        "season": 0,
        "share_code": "fixture",
        "receive_code": "saved",
        "file_sig": "v2:content:hint",
        "title": "Example",
        "year": 2024,
        "picked": {"tmdb_id": 21, "media_type": "tv", "title": "Example", "confidence": 0.97},
    }
    monkeypatch.setattr(repo, "upsert_mapping", lambda **kwargs: saved.append(kwargs))
    monkeypatch.setattr(subscription_entrypoints, "native_selected", lambda: True)
    monkeypatch.setattr(subscription_entrypoints, "get_native_subscription_backend", lambda: SimpleNamespace(recognize_share=AsyncMock(return_value=result)))
    await resolve_no_tmdb._run_share_resolution(
        chat_id=1, user_id=2, share_url="https://115.com/s/fixture?password=saved", hint_text=None, hint_text_raw=None, season_hint=0
    )
    assert len(saved) == int(confirmed)
    if confirmed:
        assert (saved[0]["tmdb_id"], saved[0]["season"], saved[0]["receive_code"]) == (21, 0, "saved")
        assert saved[0]["strength"] == "strong" and saved[0]["file_sig"] == "v2:content:hint"


@pytest.mark.asyncio
async def test_confirmation_uses_selected_candidates_season_over_other_work(monkeypatch):
    from tg_bot.features.share import callbacks

    monkeypatch.setattr(callbacks, "_deps", lambda: SimpleNamespace(delete_pending_choice=lambda _: None))
    monkeypatch.setattr(callbacks, "_ensure_commit_progress", AsyncMock(return_value=SimpleNamespace()))
    ctx = SimpleNamespace(chat_id=1, message_id=2, user_id=3, token="token")
    item = {"season": 2, "candidates": [{"tmdb_id": 21, "media_type": "tv", "title": "Twin", "season": 0}]}
    commit = await callbacks.prepare_commit_context(ctx, 0, item)
    assert commit.season == 0
    assert commit.item_snapshot["evidence_media_type"] == "tv"


@pytest.mark.asyncio
@pytest.mark.parametrize("signature", ["v2:complete:hint", "v2:changed:hint", None])
async def test_native_confirmation_requires_same_complete_scan(monkeypatch, signature):
    from application.usecases import subscription_entrypoints
    from tg_bot.features.share import callback_commit_stages as stages

    recognize = AsyncMock(return_value={"file_sig": signature, "reason": "need_pick" if signature else "share_scan_incomplete"})
    monkeypatch.setattr(stages, "native_selected", lambda _: True)
    monkeypatch.setattr(subscription_entrypoints, "get_native_subscription_backend", lambda: SimpleNamespace(recognize_share=recognize))
    old_scan = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(stages, "scan_share_best_candidate", old_scan)
    ctx = SimpleNamespace(
        pm=SimpleNamespace(step=AsyncMock(), done_fail=AsyncMock()),
        item_snapshot={"file_sig": "v2:complete:hint"},
        user_id=2,
        share_url="https://115.com/s/fixture",
        share_code="fixture",
        receive_code="",
        job_id="test",
        share_code_hash="fixture",
    )
    state = SimpleNamespace(settings=SimpleNamespace(), stage_ms={})
    deps = SimpleNamespace(compute_share_file_sig=lambda **_: "v2:shallow:hint")
    accepted = await stages.scan_share_and_compute_signature(ctx, state, deps=deps, sig_eq=lambda a, b: a == b)
    assert accepted is (signature == "v2:complete:hint")
    old_scan.assert_not_awaited()
    recognize.assert_awaited_once()
    assert bool(ctx.pm.done_fail.call_count) is (signature != "v2:complete:hint")


@pytest.mark.asyncio
async def test_native_keyword_confirmation_reaches_subscription_without_share_scan(monkeypatch):
    from application.usecases import subscription_entrypoints
    from services.media_workflows.library.share_analysis import _credential
    from tg_bot.features.share import callback_commit_stages as stages
    from tg_bot.features.share.callback_flow import run_share_pick_commit_pipeline

    async def recognize(actor, url):
        _credential(url, None)

    scanner = AsyncMock(side_effect=recognize)
    monkeypatch.setattr(stages, "native_selected", lambda _: True)
    monkeypatch.setattr(subscription_entrypoints, "get_native_subscription_backend", lambda: SimpleNamespace(recognize_share=scanner))
    ctx = SimpleNamespace(
        pm=SimpleNamespace(step=AsyncMock()),
        share_url="quick_sub:Twin",
        user_id=2,
        share_code="",
        item_snapshot={},
    )
    state = SimpleNamespace(settings=SimpleNamespace(), stage_ms={})
    calls = []

    async def scan(ctx, state):
        return await stages.scan_share_and_compute_signature(ctx, state, deps=SimpleNamespace(), sig_eq=lambda a, b: a == b)

    async def fetch(ctx, state):
        calls.append("tmdb")

    async def persist(ctx, state):
        calls.append("mapping")

    async def subscribe(ctx, state):
        calls.append("subscription")

    await run_share_pick_commit_pipeline(
        ctx,
        state,
        scan_share_and_compute_signature=scan,
        fetch_tmdb_detail_stage=fetch,
        persist_mapping_stage=persist,
        subscribe_and_finalize_stage=subscribe,
    )
    assert calls == ["tmdb", "mapping", "subscription"]
    scanner.assert_not_awaited()
