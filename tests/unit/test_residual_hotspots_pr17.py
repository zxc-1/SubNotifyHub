from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest


def test_pr17_residual_hotspot_modules_are_importable() -> None:
    from douban_hotlist import (
        parser_hotlist_ops,
        parser_subject_ops,
        resolver_context_ops,
        resolver_subscription_ops,
        resolver_tmdb_ops,
        store_ignore_ops,
        store_seen_auto_ops,
        store_snapshot_ops,
        store_subscription_ops,
    )
    from integrations.share115 import share115_resolve_helpers
    from notifier import worker_context, worker_enqueue_flow, worker_lifecycle, worker_runtime_flow
    from notifier.service import enrich_covers_local_ops, enrich_covers_probe_ops, enrich_covers_remote_ops

    assert parser_subject_ops is not None
    assert parser_hotlist_ops is not None
    assert resolver_context_ops is not None
    assert resolver_tmdb_ops is not None
    assert resolver_subscription_ops is not None
    assert store_subscription_ops is not None
    assert store_ignore_ops is not None
    assert store_seen_auto_ops is not None
    assert store_snapshot_ops is not None
    assert share115_resolve_helpers is not None
    assert worker_context is not None
    assert worker_enqueue_flow is not None
    assert worker_lifecycle is not None
    assert worker_runtime_flow is not None
    assert enrich_covers_local_ops is not None
    assert enrich_covers_remote_ops is not None
    assert enrich_covers_probe_ops is not None


def test_parser_subject_wrappers_delegate_to_subject_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import parser, parser_subject_ops

    called: dict[str, object] = {}

    def fake_extract_imdb_id_from_html(html: str) -> str:
        called["html"] = html
        return "tt1234567"

    monkeypatch.setattr(parser_subject_ops, "extract_imdb_id_from_html", fake_extract_imdb_id_from_html)

    assert parser.extract_imdb_id_from_html("<html>demo</html>") == "tt1234567"
    assert called == {"html": "<html>demo</html>"}


def test_parser_hotlist_wrappers_delegate_to_hotlist_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import parser, parser_hotlist_ops
    from douban_hotlist.models import HotlistResult

    expected = HotlistResult(list_key="hk", list_url="https://example.com/list/hk", list_title="Demo", items=[])
    called: dict[str, object] = {}

    def fake_parse_hotlist_page(list_url: str, html: str) -> HotlistResult:
        called["args"] = (list_url, html)
        return expected

    monkeypatch.setattr(parser_hotlist_ops, "parse_hotlist_page", fake_parse_hotlist_page)

    actual = parser.parse_hotlist_page("https://example.com/list/hk", "<html>demo</html>")

    assert actual is expected
    assert called["args"] == ("https://example.com/list/hk", "<html>demo</html>")


def test_notification_worker_enqueue_wrapper_delegates_to_enqueue_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    from notifier import worker_enqueue_flow
    from notifier.worker import NotificationWorker
    from ports.worker import EnqueueResult, EnqueueStatus

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    called: dict[str, object] = {}
    expected = EnqueueResult.ok_result(status=EnqueueStatus.OK)

    async def fake_enqueue(worker_arg, payload):  # type: ignore[no-untyped-def]
        called["worker"] = worker_arg
        called["payload"] = payload
        return expected

    monkeypatch.setattr(worker_enqueue_flow, "enqueue", fake_enqueue)

    actual = asyncio.run(worker.enqueue({"event": "demo"}))

    assert actual is expected
    assert called == {"worker": worker, "payload": {"event": "demo"}}


def test_notification_worker_run_loop_wrapper_delegates_to_runtime_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    from notifier import worker_runtime_flow
    from notifier.worker import NotificationWorker

    worker = NotificationWorker(handler=lambda payload: None)  # type: ignore[arg-type]
    called: dict[str, object] = {}

    async def fake_run_loop(worker_arg, worker_id: int):  # type: ignore[no-untyped-def]
        called["worker"] = worker_arg
        called["worker_id"] = worker_id

    monkeypatch.setattr(worker_runtime_flow, "run_loop", fake_run_loop)

    asyncio.run(worker._run_loop(9))

    assert called == {"worker": worker, "worker_id": 9}


def test_store_subscription_wrappers_delegate_to_subscription_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import store, store_subscription_ops

    called: dict[str, object] = {}

    def fake_upsert_subscription(**kwargs):  # type: ignore[no-untyped-def]
        called["kwargs"] = kwargs

    monkeypatch.setattr(store_subscription_ops, "upsert_subscription", fake_upsert_subscription)

    store.upsert_subscription(chat_id=42, list_key="hk", list_url="https://example.com/list/hk", mode="full", filters={"kw": "电影"})

    assert called["kwargs"] == {
        "chat_id": 42,
        "list_key": "hk",
        "list_url": "https://example.com/list/hk",
        "mode": "full",
        "filters": {"kw": "电影"},
    }


def test_store_ignore_wrappers_delegate_to_ignore_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import store, store_ignore_ops

    called: dict[str, object] = {}
    expected = {"42::hk": 3}

    def fake_count_ignores_bulk(*, pairs):  # type: ignore[no-untyped-def]
        called["pairs"] = list(pairs)
        return expected

    monkeypatch.setattr(store_ignore_ops, "count_ignores_bulk", fake_count_ignores_bulk)

    actual = store.count_ignores_bulk(pairs=[(42, "hk")])

    assert actual is expected
    assert called == {"pairs": [(42, "hk")]}


def test_store_seen_auto_wrappers_delegate_to_seen_auto_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import store, store_seen_auto_ops

    called: dict[str, object] = {}

    def fake_add_seen_many(**kwargs):  # type: ignore[no-untyped-def]
        called["kwargs"] = kwargs
        return 2

    monkeypatch.setattr(store_seen_auto_ops, "add_seen_many", fake_add_seen_many)

    actual = store.add_seen_many(chat_id=7, list_key="hk", subject_ids=["100", "200"], source="poll")

    assert actual == 2
    assert called["kwargs"] == {
        "chat_id": 7,
        "list_key": "hk",
        "subject_ids": ["100", "200"],
        "source": "poll",
    }


def test_store_snapshot_wrappers_delegate_to_snapshot_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import store, store_snapshot_ops

    called: dict[str, object] = {}
    expected = {"list_key": "hk", "items": []}

    def fake_get_snapshot(list_key: str) -> dict[str, object]:
        called["list_key"] = list_key
        return expected

    monkeypatch.setattr(store_snapshot_ops, "get_snapshot", fake_get_snapshot)

    actual = store.get_snapshot("hk")

    assert actual is expected
    assert called == {"list_key": "hk"}


@pytest.mark.asyncio
async def test_resolver_context_wrapper_delegates_to_context_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import resolver, resolver_context_ops

    called: dict[str, object] = {}
    expected = {"imdb_id": "tt1234567", "year": 2024, "media_type_hint": "tv", "tags": ["剧情"]}

    async def fake_resolve_subject_meta(subject_id: str) -> dict[str, object]:
        called["subject_id"] = subject_id
        return expected

    monkeypatch.setattr(resolver_context_ops, "resolve_subject_meta", fake_resolve_subject_meta)

    actual = await resolver.resolve_subject_meta("100")

    assert actual is expected
    assert called == {"subject_id": "100"}


@pytest.mark.asyncio
async def test_resolver_tmdb_wrapper_delegates_to_tmdb_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import resolver, resolver_tmdb_ops

    called: dict[str, object] = {}
    expected = {"tmdb_id": 99, "media_type": "movie", "name": "Demo"}

    async def fake_resolve_tmdb_by_title(title: str, *, year=None, prefer_media_type: str = "") -> dict[str, object]:
        called["args"] = {"title": title, "year": year, "prefer_media_type": prefer_media_type}
        return expected

    monkeypatch.setattr(resolver_tmdb_ops, "resolve_tmdb_by_title", fake_resolve_tmdb_by_title)

    actual = await resolver.resolve_tmdb_by_title("Movie", year=2024, prefer_media_type="movie")

    assert actual is expected
    assert called == {"args": {"title": "Movie", "year": 2024, "prefer_media_type": "movie"}}


@pytest.mark.asyncio
async def test_resolver_subscription_wrapper_delegates_to_subscription_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from douban_hotlist import resolver, resolver_subscription_ops

    called: dict[str, object] = {}

    async def fake_ensure_auto_subscription(**kwargs):  # type: ignore[no-untyped-def]
        called["kwargs"] = kwargs
        return True, "ok"

    monkeypatch.setattr(resolver_subscription_ops, "ensure_auto_subscription", fake_ensure_auto_subscription)

    actual = await resolver.ensure_auto_subscription(
        tmdb_id=77,
        media_type="tv",
        name="Demo",
        year=2024,
        season=2,
        source_tag="hotlist",
        source_label="榜单",
        source_value="hk",
    )

    assert actual == (True, "ok")
    assert called["kwargs"] == {
        "tmdb_id": 77,
        "media_type": "tv",
        "name": "Demo",
        "year": 2024,
        "season": 2,
        "source_tag": "hotlist",
        "source_label": "榜单",
        "source_value": "hk",
    }


def test_enrich_covers_local_wrapper_delegates_to_local_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from notifier.service import enrich_covers, enrich_covers_local_ops

    local = SimpleNamespace(path="/tmp/demo.mkv", media_type="movie")
    called: dict[str, object] = {}

    def fake_resolve_local_poster_path(local_arg, *, media_type: str, emit_trace: bool):  # type: ignore[no-untyped-def]
        called["args"] = {"local": local_arg, "media_type": media_type, "emit_trace": emit_trace}
        return "/tmp/poster.jpg"

    monkeypatch.setattr(enrich_covers_local_ops, "resolve_local_poster_path", fake_resolve_local_poster_path)

    actual = enrich_covers._resolve_local_poster_path(local, media_type="movie", emit_trace=True)  # type: ignore[attr-defined]

    assert actual == "/tmp/poster.jpg"
    assert called["args"] == {"local": local, "media_type": "movie", "emit_trace": True}


def test_enrich_covers_remote_wrapper_delegates_to_remote_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from notifier.service import enrich_covers, enrich_covers_remote_ops

    local = SimpleNamespace(emby_primary_url="https://img.example/poster.jpg", emby_image_url=None)
    called: dict[str, object] = {}

    def fake_resolve_remote_poster_url(local_arg, tmdb_arg, nfo_arg, *, is_adult: bool, emit_trace: bool):  # type: ignore[no-untyped-def]
        called["args"] = {
            "local": local_arg,
            "tmdb": tmdb_arg,
            "nfo": nfo_arg,
            "is_adult": is_adult,
            "emit_trace": emit_trace,
        }
        return "https://img.example/poster.jpg"

    monkeypatch.setattr(enrich_covers_remote_ops, "resolve_remote_poster_url", fake_resolve_remote_poster_url)

    actual = enrich_covers._resolve_remote_poster_url(local, None, None, is_adult=False, emit_trace=True)  # type: ignore[attr-defined]

    assert actual == "https://img.example/poster.jpg"
    assert called["args"] == {"local": local, "tmdb": None, "nfo": None, "is_adult": False, "emit_trace": True}


@pytest.mark.asyncio
async def test_enrich_covers_probe_wrapper_delegates_to_probe_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    from domain.models import EmbyItem, LocalMeta
    from notifier.service import enrich_covers, enrich_covers_probe_ops

    called: dict[str, object] = {}
    expected_local = LocalMeta(title="Demo", media_type="movie")

    async def fake_ensure_covers_with_optional_refetch(*args, **kwargs):  # type: ignore[no-untyped-def]
        called["args"] = args
        called["kwargs"] = kwargs
        return ("/tmp/poster.jpg", None, None, "https://img.example/fanart.jpg", expected_local)

    monkeypatch.setattr(enrich_covers_probe_ops, "ensure_covers_with_optional_refetch", fake_ensure_covers_with_optional_refetch)

    item = EmbyItem(Id="1", Name="Demo", Type="Movie")
    local = LocalMeta(title="Demo", media_type="movie")

    actual = await enrich_covers._ensure_covers_with_optional_refetch(  # type: ignore[attr-defined]
        item_id="1",
        item_raw={"Id": "1"},
        item=item,
        local_meta=local,
        tmdb_meta=None,
        nfo_meta=None,
        is_adult=False,
        library_name=None,
    )

    assert actual == ("/tmp/poster.jpg", None, None, "https://img.example/fanart.jpg", expected_local)
    assert called["kwargs"] == {
        "item_id": "1",
        "item_raw": {"Id": "1"},
        "item": item,
        "local_meta": local,
        "tmdb_meta": None,
        "nfo_meta": None,
        "is_adult": False,
        "library_name": None,
    }


def test_share115_resolve_helper_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations.share115 import share115_resolve, share115_resolve_helpers

    called: dict[str, object] = {}
    expected = (("code", "rc", 2, 5), "share115_resolve:code:rc:2:5")

    def fake_resolve_cache_keys(**kwargs):  # type: ignore[no-untyped-def]
        called["kwargs"] = kwargs
        return expected

    monkeypatch.setattr(share115_resolve_helpers, "_resolve_cache_keys", fake_resolve_cache_keys)

    actual = share115_resolve._resolve_cache_keys(share_code="code", receive_code="rc", max_depth=2, max_dir_scans=5)

    assert actual is expected
    assert called["kwargs"] == {
        "share_code": "code",
        "receive_code": "rc",
        "max_depth": 2,
        "max_dir_scans": 5,
    }
