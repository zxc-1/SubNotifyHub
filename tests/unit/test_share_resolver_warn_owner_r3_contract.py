from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from application.usecases.share_resolver import pre_resolve, pre_resolve_support
from application.usecases.share_resolver.hints import hints_support

ROOT = Path(__file__).resolve().parents[2]
PRE_RESOLVE_PATH = ROOT / "application/usecases/share_resolver/pre_resolve.py"
PRE_RESOLVE_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/pre_resolve_support.py"
HINTS_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/hints/hints_support.py"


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


def _assert_warn_event(
    event: dict[str, Any],
    *,
    expected_key: str,
    expected_site: str,
    expected_reason: str,
    expected_recovered_by: str,
) -> None:
    assert event["key"] == expected_key
    assert event["kwargs"]["site"] == expected_site
    assert event["kwargs"]["reason"] == expected_reason
    degraded = event["kwargs"]["degraded"]
    assert isinstance(degraded, dict)
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_reason
    assert degraded["recovered_by"] == expected_recovered_by
    assert degraded["impact_scope"] == "share_resolver_pre_resolve"
    assert degraded.get("detail", "") == ""
    json.dumps(event["kwargs"], ensure_ascii=False)


@pytest.mark.parametrize(
    ("path", "helper_name"),
    [
        (PRE_RESOLVE_PATH, "_warn_pre_resolve"),
        (PRE_RESOLVE_SUPPORT_PATH, "_warn_pre_resolve_support"),
        (HINTS_SUPPORT_PATH, "_warn_hints_support"),
    ],
)
def test_warn_owner_sources_route_warn_once_through_local_helper(path: Path, helper_name: str) -> None:
    source = path.read_text(encoding="utf-8")

    assert f"def {helper_name}(" in source
    assert source.count("logger.warn_once(") == 1


def test_hints_support_warn_uses_helper_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(hints_support, "logger", recorder)
    monkeypatch.setattr(
        hints_support,
        "_tmdb_lookup_module",
        lambda: SimpleNamespace(tmdb=lambda: (_ for _ in ()).throw(RuntimeError("legacy boom"))),
    )

    matcher = hints_support._get_tmdb_matcher(tmdb_factory=lambda: (_ for _ in ()).throw(ValueError("factory boom")))

    assert isinstance(matcher, hints_support._LocalHintTmdbMatcher)
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="share_resolver.hints_support:tmdb_matcher_fallback",
        expected_site="share_resolver.hints_support._get_tmdb_matcher",
        expected_reason="tmdb_matcher_fallback",
        expected_recovered_by="share_resolver.hints_support.warn_once",
    )


def test_pre_resolve_support_warn_uses_helper_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(pre_resolve_support, "logger", recorder)

    class _BadPattern:
        def search(self, _value: str):
            raise RuntimeError("regex boom")

    class _Matcher:
        def extract_tmdb_id_from_text(self, _value: str):
            return None

    result = pre_resolve_support.extract_explicit_tmdb_id(["tmdb:123"], _BadPattern(), _Matcher())

    assert result == (None, False)
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="share_resolver.pre_resolve_support:explicit_id_search_failed",
        expected_site="share_resolver.pre_resolve_support.extract_explicit_tmdb_id.explicit_search",
        expected_reason="explicit_id_search_failed",
        expected_recovered_by="share_resolver.pre_resolve_support.warn_once",
    )


@pytest.mark.asyncio
async def test_pre_resolve_support_imdb_warn_uses_helper_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(pre_resolve_support, "logger", recorder)

    async def _boom(*_args: Any, **_kwargs: Any) -> list[Any]:
        raise RuntimeError("find boom")

    import application.usecases.share_resolver.gateways as gateways

    monkeypatch.setattr(gateways, "tmdb_find_by_external_id_safe", _boom)

    result = await pre_resolve_support._resolve_from_imdb_id(
        imdb_id="tt1234567",
        q_title="Demo",
        q_year=2024,
        used_season=None,
        prefer_mt="movie",
        strong_tv_evidence=False,
        tmdb_matcher=SimpleNamespace(score_candidate_meta=lambda *_args, **_kwargs: (0.0, 0.0, {})),
        decision_trace=[],
    )

    assert result is None
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="share_resolver.pre_resolve_support:imdb_external_find_failed",
        expected_site="share_resolver.pre_resolve_support._resolve_from_imdb_id.tmdb_find",
        expected_reason="imdb_external_find_failed",
        expected_recovered_by="share_resolver.pre_resolve_support.warn_once",
    )


@pytest.mark.asyncio
async def test_pre_resolve_cache_warns_stay_in_pre_resolve_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(pre_resolve, "logger", recorder)

    result = await pre_resolve._resolve_from_weak_cache(
        cached_weak={"tmdb_id": "bad-tid"},
        q_title="Demo",
        q_year=2024,
        used_season=None,
        prefer_mt="movie",
        cached_fp_tid=None,
        tmdb_matcher=SimpleNamespace(fetch_tmdb_detail=None),
        decision_trace=[],
    )

    assert result is None
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="share_resolver.pre_resolve:cached_weak_tid_parse_failed",
        expected_site="share_resolver.pre_resolve._resolve_from_weak_cache.parse_tmdb_id",
        expected_reason="cached_weak_tid_parse_failed",
        expected_recovered_by="share_resolver.pre_resolve.warn_once",
    )


@pytest.mark.asyncio
async def test_pre_resolve_series_mapping_warn_uses_canonical_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(pre_resolve, "logger", recorder)
    monkeypatch.setattr(pre_resolve, "_build_series_keys", lambda **_kwargs: ["series-key"])

    async def _boom(_series_keys: list[str]) -> tuple[None, None]:
        raise RuntimeError("series mapping boom")

    monkeypatch.setattr(pre_resolve, "_find_best_series_mapping", _boom)

    result = await pre_resolve._resolve_from_series_cache(
        q_title="Demo",
        q_year=2024,
        used_season=1,
        tvish=True,
        vc_reliable=False,
        video_count=8,
        share_title="Demo",
        hint_name="Demo",
        filename="Demo.S01E01.mkv",
        dir_path=["Demo"],
        hints2=["Demo S01E01"],
        cached_fp_tid=None,
        tmdb_matcher=SimpleNamespace(),
        decision_trace=[],
    )

    assert result is None
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="share_resolver.pre_resolve:series_cache_resolve_failed",
        expected_site="share_resolver.pre_resolve._resolve_from_series_cache.find_mapping",
        expected_reason="series_cache_resolve_failed",
        expected_recovered_by="share_resolver.pre_resolve.warn_once",
    )
