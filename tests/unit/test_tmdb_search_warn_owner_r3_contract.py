from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import integrations.tmdb_match.search as tmdb_search

ROOT = Path(__file__).resolve().parents[2]
SEARCH_PATH = ROOT / "integrations/tmdb_match/search.py"


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.detail_calls = 0
        self.raise_detail_at: int | None = None

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append(
            {
                "msg": msg,
                "args": args,
                "key": key,
                "kwargs": kwargs,
            }
        )

    def detail(self, *_args, **_kwargs) -> None:
        self.detail_calls += 1
        if self.raise_detail_at == self.detail_calls:
            raise RuntimeError("detail failed")


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("tmdb_match.search.")
    return f"{owner}:{reason}"


def _owner_key(site: str, reason: str) -> str:
    return f"tmdb_match.search:{_owner_reason(site, reason)}"


def _settings(**overrides: Any) -> SimpleNamespace:
    data = {
        "TMDB_API_KEY": "token",
        "TMDB_SEARCH_FETCH_N": 20,
        "TMDB_SEARCH_MAX_PAGES": 1,
        "TMDB_LANGUAGE": "zh-CN",
        "TMDB_ENABLE_DUAL_LANGUAGE_SEARCH": False,
        "TMDB_SEARCH_CACHE_TTL": 900,
        "TMDB_NEGATIVE_CACHE_TTL": 180,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _assert_warn_event(
    event: dict[str, Any],
    *,
    expected_key: str,
    expected_site: str,
    expected_reason: str,
) -> None:
    expected_owner_reason = _owner_reason(expected_site, expected_reason)
    assert event["key"] == expected_key
    assert event["kwargs"]["site"] == expected_site
    assert event["kwargs"]["reason"] == expected_owner_reason
    degraded = event["kwargs"]["degraded"]
    assert isinstance(degraded, dict)
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_owner_reason
    assert degraded["recovered_by"] == "tmdb_match.search.warn_once"
    assert degraded["impact_scope"] == "tmdb_match_search"
    assert degraded.get("detail", "") == ""
    json.dumps(event["kwargs"], ensure_ascii=False)


def test_tmdb_search_warn_sources_route_warn_once_through_owner_helper() -> None:
    source = SEARCH_PATH.read_text(encoding="utf-8")

    assert "def _warn_tmdb_search(" in source
    assert "def _ignored_warning(" not in source
    assert source.count("biz.warn_once(") == 1
    assert 'key="ignored:_build_params"' not in source
    assert "def _build_typed_search_params(" in source
    assert "def _build_multi_search_params(" in source


def test_warn_owner_key_and_reason_include_site_to_avoid_runtime_dedup_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(tmdb_search, "biz", recorder)

    tmdb_search._warn_tmdb_search(
        "⚠️ typed cache read failed：已忽略并继续。建议：检查缓存。",
        site="tmdb_match.search._search_candidates_typed_via_tmdb.read_db_cache",
        reason="db_cache_read_failed",
    )
    tmdb_search._warn_tmdb_search(
        "⚠️ multi cache read failed：已忽略并继续。建议：检查缓存。",
        site="tmdb_match.search.search_candidates_multi_via_tmdb.read_db_cache",
        reason="db_cache_read_failed",
    )

    assert [event["key"] for event in recorder.events] == [
        _owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.read_db_cache", "db_cache_read_failed"),
        _owner_key("tmdb_match.search.search_candidates_multi_via_tmdb.read_db_cache", "db_cache_read_failed"),
    ]
    assert len({event["key"] for event in recorder.events}) == 2
    assert len({event["kwargs"]["reason"] for event in recorder.events}) == 2


def test_warn_helper_enables_exc_info_when_exc_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(tmdb_search, "biz", recorder)

    tmdb_search._warn_tmdb_search(
        "⚠️ TMDB helper failed。建议：检查 traceback。",
        site="tmdb_match.search._search_candidates_typed_via_tmdb.read_db_cache",
        reason="db_cache_read_failed",
        exc=RuntimeError("db failed"),
    )

    assert recorder.events[0]["kwargs"]["exc_info"] is True


def test_year_hint_parse_warn_uses_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(tmdb_search, "biz", recorder)

    assert tmdb_search._should_pass_year_hint("Demo Movie", "bad-year") is False

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tmdb_match.search._should_pass_year_hint.parse_year", "year_hint_parse_failed"),
        expected_site="tmdb_match.search._should_pass_year_hint.parse_year",
        expected_reason="year_hint_parse_failed",
    )


@pytest.mark.asyncio
async def test_typed_search_warns_use_config_and_cache_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(tmdb_search, "biz", recorder)
    monkeypatch.setattr(
        tmdb_search,
        "get_settings",
        lambda: _settings(TMDB_SEARCH_MAX_PAGES="bad-max-pages"),
    )

    async def _db_boom(_key: str) -> Any:
        raise ValueError("db read failed")

    async def _http_result(*_args: Any, **_kwargs: Any) -> tuple[int, Any, str]:
        return 500, {}, ""

    async def _client() -> object:
        return object()

    async def _db_write_ok(*_args: Any, **_kwargs: Any) -> None:
        return None

    tmdb_search._SEARCH_CACHE.clear()
    monkeypatch.setattr(tmdb_search, "db_get_json", _db_boom)
    monkeypatch.setattr(tmdb_search, "db_set_json", _db_write_ok)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http_result)

    with pytest.raises(tmdb_search.TmdbSearchError, match="service_unavailable"):
        await tmdb_search.search_candidates_movie_via_tmdb("Demo", max_candidates="bad-limit")

    assert [event["key"] for event in recorder.events] == [
        _owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.parse_max_candidates", "max_candidates_parse_failed"),
        _owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.read_max_pages_config", "max_pages_config_parse_failed"),
        _owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.read_db_cache", "db_cache_read_failed"),
    ]
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.parse_max_candidates", "max_candidates_parse_failed"),
        expected_site="tmdb_match.search._search_candidates_typed_via_tmdb.parse_max_candidates",
        expected_reason="max_candidates_parse_failed",
    )
    _assert_warn_event(
        recorder.events[1],
        expected_key=_owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.read_max_pages_config", "max_pages_config_parse_failed"),
        expected_site="tmdb_match.search._search_candidates_typed_via_tmdb.read_max_pages_config",
        expected_reason="max_pages_config_parse_failed",
    )
    _assert_warn_event(
        recorder.events[2],
        expected_key=_owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.read_db_cache", "db_cache_read_failed"),
        expected_site="tmdb_match.search._search_candidates_typed_via_tmdb.read_db_cache",
        expected_reason="db_cache_read_failed",
    )


@pytest.mark.asyncio
async def test_typed_build_params_warn_uses_params_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(tmdb_search, "biz", recorder)
    monkeypatch.setattr(tmdb_search, "get_settings", lambda: _settings())

    async def _db_none(_key: str) -> None:
        return None

    async def _http_unexpected(*_args: Any, **_kwargs: Any) -> tuple[int, Any, str]:
        raise AssertionError("build params failure should skip http request")

    async def _client() -> object:
        return object()

    def _build_params_boom(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ValueError("params failed")

    tmdb_search._SEARCH_CACHE.clear()
    monkeypatch.setattr(tmdb_search, "db_get_json", _db_none)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http_unexpected)
    monkeypatch.setattr(tmdb_search, "_build_typed_search_params", _build_params_boom)

    with pytest.raises(tmdb_search.TmdbSearchError, match="invalid_parameters"):
        await tmdb_search.search_candidates_movie_via_tmdb("Demo")

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tmdb_match.search._search_candidates_typed_via_tmdb.build_params", "build_params_failed"),
        expected_site="tmdb_match.search._search_candidates_typed_via_tmdb.build_params",
        expected_reason="build_params_failed",
    )


@pytest.mark.asyncio
async def test_typed_search_cache_key_includes_max_pages_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tmdb_search,
        "get_settings",
        lambda: _settings(TMDB_SEARCH_FETCH_N=40, TMDB_SEARCH_MAX_PAGES=1),
    )
    tmdb_search._SEARCH_CACHE.clear()

    async def _db_none(_key: str) -> None:
        return None

    written_keys: list[str] = []

    async def _db_write_capture(key: str, *_args: Any, **_kwargs: Any) -> None:
        written_keys.append(key)

    pages: list[int] = []

    async def _http_result(*_args: Any, **kwargs: Any) -> tuple[int, Any, str]:
        page = int(kwargs["params"]["page"])
        pages.append(page)
        if page == 1:
            return 200, {"results": [{"id": 100, "title": "Paged Demo", "release_date": "2024-01-01"}]}, ""
        if page == 2:
            return 200, {"results": [{"id": 200, "title": "Paged Demo 2", "release_date": "2024-01-02"}]}, ""
        return 200, {"results": []}, ""

    async def _client() -> object:
        return object()

    monkeypatch.setattr(tmdb_search, "db_get_json", _db_none)
    monkeypatch.setattr(tmdb_search, "db_set_json", _db_write_capture)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http_result)

    first = await tmdb_search.search_candidates_movie_via_tmdb("Paged Demo", max_pages_override=1)
    second = await tmdb_search.search_candidates_movie_via_tmdb("Paged Demo", max_pages_override=2)

    assert [candidate.tmdb_id for candidate in first] == [100]
    assert [candidate.tmdb_id for candidate in second] == [100, 200]
    assert pages == [1, 1, 2]
    assert len(set(written_keys)) == 2


@pytest.mark.asyncio
async def test_multi_search_warns_use_result_and_cache_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(tmdb_search, "biz", recorder)
    monkeypatch.setattr(tmdb_search, "get_settings", lambda: _settings())
    tmdb_search._SEARCH_CACHE.clear()

    async def _db_none(_key: str) -> None:
        return None

    async def _db_write_boom(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("db write failed")

    calls = {"value": 0}

    async def _http_result(*_args: Any, **_kwargs: Any) -> tuple[int, Any, str]:
        calls["value"] += 1
        if calls["value"] == 1:
            return 200, {"results": [{"id": 100, "media_type": "movie", "title": "Demo", "release_date": "2024-01-01"}]}, ""
        return 200, {"results": []}, ""

    async def _client() -> object:
        return object()

    monkeypatch.setattr(tmdb_search, "db_get_json", _db_none)
    monkeypatch.setattr(tmdb_search, "db_set_json", _db_write_boom)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http_result)

    await tmdb_search.search_candidates_multi_via_tmdb("Demo")

    assert [event["key"] for event in recorder.events] == [
        _owner_key("tmdb_match.search.search_candidates_multi_via_tmdb.write_db_cache", "db_cache_write_failed"),
    ]
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tmdb_match.search.search_candidates_multi_via_tmdb.write_db_cache", "db_cache_write_failed"),
        expected_site="tmdb_match.search.search_candidates_multi_via_tmdb.write_db_cache",
        expected_reason="db_cache_write_failed",
    )


@pytest.mark.asyncio
async def test_multi_search_cache_key_includes_max_pages_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tmdb_search,
        "get_settings",
        lambda: _settings(TMDB_SEARCH_FETCH_N=40, TMDB_SEARCH_MAX_PAGES=1),
    )
    tmdb_search._SEARCH_CACHE.clear()

    async def _db_none(_key: str) -> None:
        return None

    written_keys: list[str] = []

    async def _db_write_capture(key: str, *_args: Any, **_kwargs: Any) -> None:
        written_keys.append(key)

    pages: list[int] = []

    async def _http_result(*_args: Any, **kwargs: Any) -> tuple[int, Any, str]:
        page = int(kwargs["params"]["page"])
        pages.append(page)
        if page == 1:
            return 200, {"results": [{"id": 100, "media_type": "movie", "title": "Paged Demo", "release_date": "2024-01-01"}]}, ""
        if page == 2:
            return 200, {"results": [{"id": 200, "media_type": "tv", "name": "Paged Demo 2", "first_air_date": "2024-01-02"}]}, ""
        return 200, {"results": []}, ""

    async def _client() -> object:
        return object()

    monkeypatch.setattr(tmdb_search, "db_get_json", _db_none)
    monkeypatch.setattr(tmdb_search, "db_set_json", _db_write_capture)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http_result)

    first = await tmdb_search.search_candidates_multi_via_tmdb("Paged Demo", max_pages_override=1)
    second = await tmdb_search.search_candidates_multi_via_tmdb("Paged Demo", max_pages_override=2)

    assert [(candidate.tmdb_id, candidate.media_type) for candidate in first] == [(100, "movie")]
    assert [(candidate.tmdb_id, candidate.media_type) for candidate in second] == [(100, "movie"), (200, "tv")]
    assert pages == [1, 1, 2]
    assert len(set(written_keys)) == 2


@pytest.mark.asyncio
async def test_multi_build_params_warn_uses_params_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(tmdb_search, "biz", recorder)
    monkeypatch.setattr(tmdb_search, "get_settings", lambda: _settings())

    async def _db_none(_key: str) -> None:
        return None

    async def _http_unexpected(*_args: Any, **_kwargs: Any) -> tuple[int, Any, str]:
        raise AssertionError("build params failure should skip http request")

    async def _client() -> object:
        return object()

    def _build_params_boom(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ValueError("params failed")

    tmdb_search._SEARCH_CACHE.clear()
    monkeypatch.setattr(tmdb_search, "db_get_json", _db_none)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http_unexpected)
    monkeypatch.setattr(tmdb_search, "_build_multi_search_params", _build_params_boom)

    with pytest.raises(tmdb_search.TmdbSearchError, match="invalid_parameters"):
        await tmdb_search.search_candidates_multi_via_tmdb("Demo")

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tmdb_match.search.search_candidates_multi_via_tmdb.build_params", "build_params_failed"),
        expected_site="tmdb_match.search.search_candidates_multi_via_tmdb.build_params",
        expected_reason="build_params_failed",
    )


@pytest.mark.asyncio
async def test_multi_detail_log_fallback_uses_search_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    recorder.raise_detail_at = 3
    monkeypatch.setattr(tmdb_search, "biz", recorder)
    monkeypatch.setattr(tmdb_search, "get_settings", lambda: _settings())
    tmdb_search._SEARCH_CACHE.clear()

    async def _db_none(_key: str) -> None:
        return None

    async def _http_result(*_args: Any, **_kwargs: Any) -> tuple[int, Any, str]:
        return 200, {"results": []}, ""

    async def _client() -> object:
        return object()

    async def _db_write_ok(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(tmdb_search, "db_get_json", _db_none)
    monkeypatch.setattr(tmdb_search, "db_set_json", _db_write_ok)
    monkeypatch.setattr(tmdb_search, "get_http_client", _client)
    monkeypatch.setattr(tmdb_search, "http_get_json_with_retry", _http_result)

    await tmdb_search.search_candidates_multi_via_tmdb("Demo")

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tmdb_match.search.search_candidates_multi_via_tmdb.emit_detail_log", "detail_log_failed"),
        expected_site="tmdb_match.search.search_candidates_multi_via_tmdb.emit_detail_log",
        expected_reason="detail_log_failed",
    )
