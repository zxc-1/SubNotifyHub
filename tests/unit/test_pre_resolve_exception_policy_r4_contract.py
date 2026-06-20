from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from application.usecases.share_resolver import pre_resolve


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append(
            {
                "msg": msg,
                "args": args,
                "key": key,
                "kwargs": kwargs,
            }
        )


class _BadInt:
    def __int__(self) -> int:
        raise RuntimeError("int implementation bug")


def _series_kwargs(tmdb_matcher: Any | None = None) -> dict[str, Any]:
    return {
        "q_title": "Demo",
        "q_year": 2024,
        "used_season": 1,
        "tvish": True,
        "vc_reliable": False,
        "video_count": 8,
        "share_title": "Demo",
        "hint_name": "Demo",
        "filename": "Demo.S01E01.mkv",
        "dir_path": ["Demo"],
        "hints2": ["Demo S01E01"],
        "cached_fp_tid": None,
        "tmdb_matcher": tmdb_matcher or SimpleNamespace(),
        "decision_trace": [],
    }


@pytest.mark.asyncio
async def test_weak_cache_bad_scalar_tid_degrades_with_owner_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(pre_resolve, "logger", recorder)

    result = await pre_resolve._resolve_from_weak_cache(
        cached_weak={"tmdb_id": "not-an-int"},
        q_title="Demo",
        q_year=2024,
        used_season=None,
        prefer_mt="movie",
        cached_fp_tid=None,
        tmdb_matcher=SimpleNamespace(fetch_tmdb_detail=None),
        decision_trace=[],
    )

    assert result is None
    assert recorder.events[0]["key"] == "share_resolver.pre_resolve:cached_weak_tid_parse_failed"
    assert recorder.events[0]["kwargs"]["reason"] == "cached_weak_tid_parse_failed"


@pytest.mark.asyncio
async def test_weak_cache_unexpected_tid_conversion_bug_fails_fast() -> None:
    with pytest.raises(RuntimeError, match="int implementation bug"):
        await pre_resolve._resolve_from_weak_cache(
            cached_weak={"tmdb_id": _BadInt()},
            q_title="Demo",
            q_year=2024,
            used_season=None,
            prefer_mt="movie",
            cached_fp_tid=None,
            tmdb_matcher=SimpleNamespace(fetch_tmdb_detail=None),
            decision_trace=[],
        )


@pytest.mark.asyncio
async def test_weak_cache_external_detail_failure_degrades_with_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(pre_resolve, "logger", recorder)

    async def _fetch_tmdb_detail(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("tmdb unavailable")

    result = await pre_resolve._resolve_from_weak_cache(
        cached_weak={"tmdb_id": 123, "media_type": "movie"},
        q_title="Demo",
        q_year=2024,
        used_season=None,
        prefer_mt="movie",
        cached_fp_tid=None,
        tmdb_matcher=SimpleNamespace(fetch_tmdb_detail=_fetch_tmdb_detail),
        decision_trace=[],
    )

    assert result is None
    assert recorder.events[0]["key"] == "share_resolver.pre_resolve:cached_weak_detail_failed"
    assert recorder.events[0]["kwargs"]["reason"] == "cached_weak_detail_failed"
    assert recorder.events[0]["kwargs"]["exc_info"] is True


@pytest.mark.asyncio
async def test_weak_cache_external_detail_bad_numeric_fields_do_not_abort() -> None:
    async def _fetch_tmdb_detail(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "title": "Demo",
            "media_type": "movie",
            "year": 2024,
            "rating": "not-a-rating",
            "vote_count": "not-a-count",
        }

    def _score_candidate(*_args: Any, **_kwargs: Any) -> float:
        return 0.9

    result = await pre_resolve._resolve_from_weak_cache(
        cached_weak={"tmdb_id": 123, "media_type": "movie"},
        q_title="Demo",
        q_year=2024,
        used_season=None,
        prefer_mt="movie",
        cached_fp_tid=None,
        tmdb_matcher=SimpleNamespace(
            fetch_tmdb_detail=_fetch_tmdb_detail,
            score_candidate=_score_candidate,
        ),
        decision_trace=[],
    )

    assert result is not None
    assert result["picked"]["tmdb_id"] == 123
    assert result["picked"]["score"] == 0.9


@pytest.mark.asyncio
async def test_series_cache_external_detail_failure_degrades_with_specific_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(pre_resolve, "logger", recorder)
    monkeypatch.setattr(pre_resolve, "_build_series_keys", lambda **_kwargs: ["sk"])

    async def _find_best_series_mapping(_series_keys: list[str]) -> tuple[dict[str, Any], str]:
        return {"tmdb_id": 123}, "sk"

    async def _fetch_series_cache_candidate(*_args: Any, **_kwargs: Any) -> tuple[int | None, dict[str, Any] | None]:
        raise RuntimeError("tmdb detail down")

    monkeypatch.setattr(pre_resolve, "_find_best_series_mapping", _find_best_series_mapping)
    monkeypatch.setattr(pre_resolve, "_fetch_series_cache_candidate", _fetch_series_cache_candidate)

    result = await pre_resolve._resolve_from_series_cache(**_series_kwargs())

    assert result is None
    assert recorder.events[0]["key"] == "share_resolver.pre_resolve:series_cache_detail_failed"
    assert recorder.events[0]["kwargs"]["reason"] == "series_cache_detail_failed"
    assert recorder.events[0]["kwargs"]["exc_info"] is True


@pytest.mark.asyncio
async def test_series_cache_key_builder_bug_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    def _build_series_keys(**_kwargs: Any) -> list[str]:
        raise RuntimeError("series key implementation bug")

    monkeypatch.setattr(pre_resolve, "_build_series_keys", _build_series_keys)

    with pytest.raises(RuntimeError, match="series key implementation bug"):
        await pre_resolve._resolve_from_series_cache(**_series_kwargs())


@pytest.mark.asyncio
async def test_series_cache_matcher_bug_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pre_resolve, "_build_series_keys", lambda **_kwargs: ["sk"])

    async def _find_best_series_mapping(_series_keys: list[str]) -> tuple[dict[str, Any], str]:
        return {"tmdb_id": 123}, "sk"

    async def _fetch_series_cache_candidate(*_args: Any, **_kwargs: Any) -> tuple[int, dict[str, Any]]:
        return 123, {"tmdb_id": 123, "title": "Demo", "media_type": "tv", "year": 2024, "detail": {}}

    def _series_cache_match_ok(**_kwargs: Any) -> tuple[bool, float, float]:
        raise RuntimeError("score implementation bug")

    monkeypatch.setattr(pre_resolve, "_find_best_series_mapping", _find_best_series_mapping)
    monkeypatch.setattr(pre_resolve, "_fetch_series_cache_candidate", _fetch_series_cache_candidate)
    monkeypatch.setattr(pre_resolve, "_series_cache_match_ok", _series_cache_match_ok)

    with pytest.raises(RuntimeError, match="score implementation bug"):
        await pre_resolve._resolve_from_series_cache(**_series_kwargs())
