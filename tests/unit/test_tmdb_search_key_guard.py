"""TMDB 搜索与 Key：TG /search 缺 Key 直接提示；Key 无效时报错、不缓存；搜索缓存按 Key 指纹隔离，换 Key 后不再命中旧的空结果。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import integrations.tmdb_match.search as tmdb_search
import tg_bot.features.mediahelp.handlers as handlers
from integrations.tmdb_match.search_result import TmdbSearchError

GOOD_KEY = "good-v3-key"
BAD_KEY = "bad-v3-key"
OLD_KEY = "old-v3-key"


class _RecordingCache:
    """Stand-in for the in-process TTL cache; records keys so the test can check no plaintext Key is stored."""

    def __init__(self) -> None:
        self.data: dict[Any, Any] = {}

    def get(self, key: Any) -> Any:
        return self.data.get(key)

    def set(self, key: Any, value: Any, ttl: Any = None) -> None:
        self.data[key] = value

    def clear(self) -> None:
        self.data.clear()


def _settings(api_key: str) -> SimpleNamespace:
    return SimpleNamespace(
        TMDB_API_KEY=api_key,
        TMDB_SEARCH_FETCH_N=20,
        TMDB_SEARCH_MAX_PAGES=1,
        TMDB_LANGUAGE="zh-CN",
        TMDB_ENABLE_DUAL_LANGUAGE_SEARCH=False,
        TMDB_SEARCH_CACHE_TTL=900,
        TMDB_NEGATIVE_CACHE_TTL=180,
    )


def _patch_search(monkeypatch: pytest.MonkeyPatch, state: dict[str, str], respond: Any) -> tuple[list[str], dict[str, Any], _RecordingCache]:
    db: dict[str, Any] = {}
    http_calls: list[str] = []
    memory = _RecordingCache()

    async def _db_get(key: str) -> Any:
        return db.get(key)

    async def _db_set(key: str, value: Any, *_args: Any, **_kwargs: Any) -> None:
        db[key] = value

    async def _client() -> object:
        return object()

    async def _http(_client: Any, _url: str, *, params: dict[str, Any], **_kwargs: Any) -> tuple[int, Any, str]:
        http_calls.append(params["api_key"])
        return respond(params["api_key"])

    monkeypatch.setattr(tmdb_search, "_SEARCH_CACHE", memory)
    monkeypatch.setattr(tmdb_search, "get_settings", lambda: _settings(state["key"]))
    monkeypatch.setattr(tmdb_search, "db_get_json", _db_get)
    monkeypatch.setattr(tmdb_search, "db_set_json", _db_set)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http)
    return http_calls, db, memory


_MATRIX = {"id": 603, "media_type": "movie", "title": "The Matrix", "release_date": "1999-03-31"}
_BAD_KEY_REPLY = "⚠️ TMDB 拒绝了 TMDB_API_KEY（无效或已失效），无法搜索。请到配置页「TMDB」重新填写，点「测试 Key」确认"


@pytest.mark.asyncio
@pytest.mark.parametrize("search", [tmdb_search.search_candidates_movie_via_tmdb, tmdb_search.search_candidates_multi_via_tmdb])
async def test_bad_key_is_reported_and_not_cached(monkeypatch: pytest.MonkeyPatch, search: Any) -> None:
    state = {"key": BAD_KEY}

    def _respond(api_key: str) -> tuple[int, Any, str]:
        if api_key != GOOD_KEY:
            return 401, {"success": False, "status_code": 7}, ""
        return 200, {"results": [_MATRIX]}, ""

    http_calls, db, memory = _patch_search(monkeypatch, state, _respond)

    # Key 无效是失败，不是「没搜到」：报出来，也不当成空结果缓存
    with pytest.raises(TmdbSearchError) as failed:
        await search("The Matrix")
    assert failed.value.reason == "authentication_failed"
    state["key"] = GOOD_KEY
    found = await search("The Matrix")

    assert [c.tmdb_id for c in found] == [603]
    assert http_calls == [BAD_KEY, GOOD_KEY]
    stored_keys = repr(list(memory.data)) + repr(list(db))
    assert BAD_KEY not in stored_keys
    assert GOOD_KEY not in stored_keys


@pytest.mark.asyncio
@pytest.mark.parametrize("search", [tmdb_search.search_candidates_movie_via_tmdb, tmdb_search.search_candidates_multi_via_tmdb])
async def test_empty_result_cache_is_scoped_to_api_key(monkeypatch: pytest.MonkeyPatch, search: Any) -> None:
    state = {"key": OLD_KEY}

    def _respond(api_key: str) -> tuple[int, Any, str]:
        return 200, {"results": [_MATRIX] if api_key == GOOD_KEY else []}, ""

    http_calls, db, memory = _patch_search(monkeypatch, state, _respond)

    assert await search("The Matrix") == []
    state["key"] = GOOD_KEY
    found = await search("The Matrix")

    # 换 Key 后重新请求 TMDB，而不是读出旧 Key 下缓存的空结果。
    assert [c.tmdb_id for c in found] == [603]
    assert http_calls == [OLD_KEY, GOOD_KEY]
    stored_keys = repr(list(memory.data)) + repr(list(db))
    assert OLD_KEY not in stored_keys
    assert GOOD_KEY not in stored_keys


@pytest.mark.asyncio
async def test_tg_search_without_api_key_says_key_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, str]] = []

    async def _send(chat_id: int, text: str, *_args: Any, **_kwargs: Any) -> None:
        sent.append((chat_id, text))

    async def _unexpected_search(*_args: Any, **_kwargs: Any) -> list[Any]:
        raise AssertionError("缺 Key 时不应发起 TMDB 搜索")

    monkeypatch.setattr(handlers, "get_settings", lambda: SimpleNamespace(TMDB_API_KEY="  "), raising=False)
    monkeypatch.setattr(handlers, "tg_send_message", _send)
    monkeypatch.setattr(handlers, "search_candidates_via_tmdb", _unexpected_search)

    await handlers.handle_cmd_search(42, 7, "The Matrix", do_subscribe=False)

    assert sent == [(42, "⚠️ 未配置 TMDB_API_KEY（TMDB v3 API Key），无法搜索")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (TmdbSearchError("authentication_failed", status=401), _BAD_KEY_REPLY),
        (TmdbSearchError("rate_limited", status=429), "⚠️ TMDB 请求太频繁被限流了，请过一会儿再搜"),
        (TmdbSearchError("network_error"), "⚠️ TMDB 暂时搜不了（连不上 TMDB），请稍后再试"),
        (TmdbSearchError("service_unavailable", status=503), "⚠️ TMDB 暂时搜不了（TMDB 服务异常），请稍后再试"),
        (TmdbSearchError("invalid_response", status=200), "⚠️ TMDB 暂时搜不了（TMDB 返回的数据不对），请稍后再试"),
        (TmdbSearchError("missing_api_key"), "⚠️ 未配置 TMDB_API_KEY（TMDB v3 API Key），无法搜索"),
    ],
)
async def test_tg_search_reports_why_tmdb_search_failed(monkeypatch: pytest.MonkeyPatch, error: TmdbSearchError, expected: str) -> None:
    # #332 起搜索失败会抛 TmdbSearchError；/search 要回一句原因，不能一声不吭，也不能说成「没找到」
    sent: list[tuple[int, str]] = []

    async def _send(chat_id: int, text: str, *_args: Any, **_kwargs: Any) -> None:
        sent.append((chat_id, text))

    async def _failing_search(*_args: Any, **_kwargs: Any) -> list[Any]:
        raise error

    monkeypatch.setattr(handlers, "get_settings", lambda: SimpleNamespace(TMDB_API_KEY="configured-v3-key"), raising=False)
    monkeypatch.setattr(handlers, "tg_send_message", _send)
    monkeypatch.setattr(handlers, "search_candidates_via_tmdb", _failing_search)

    await handlers.handle_cmd_search(42, 7, "The Matrix", do_subscribe=True)

    assert sent == [(42, expected)]
