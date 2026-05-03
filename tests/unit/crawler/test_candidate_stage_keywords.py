from __future__ import annotations

from types import SimpleNamespace

import pytest

from crawler.models.types import Candidate
from crawler.pipeline import candidate_stage


def test_candidate_matches_keywords_allows_empty_keywords() -> None:
    record = {"title": "高清无码 中文字幕"}

    assert candidate_stage._candidate_matches_keywords(record, []) is True


def test_candidate_matches_keywords_accepts_any_match() -> None:
    record = {"title": "高清无码 中文字幕"}

    assert candidate_stage._candidate_matches_keywords(record, ["中字", "无码"]) is True


def test_candidate_matches_keywords_rejects_when_all_miss() -> None:
    record = {"title": "高清无码 中文字幕"}

    assert candidate_stage._candidate_matches_keywords(record, ["欧美", "流出"]) is False


@pytest.mark.asyncio
async def test_process_discover_candidate_skips_unmatched_keyword_without_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cand = Candidate(
        external_id="1001",
        detail_url="https://example.com/t/1001",
        meta={"title": "高清无码 中文字幕"},
    )
    context = SimpleNamespace(
        job=SimpleNamespace(source="sehuatang", params={"keywords": ["欧美"]}),
        plugin=SimpleNamespace(),
        plugin_ctx={},
        ctx={},
        pool=object(),
    )
    state = candidate_stage.DiscoverJobState()

    async def _noop_async(*_args: object, **_kwargs: object) -> None:
        return None

    async def _should_not_run_async(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("materialize should not run when candidate title misses plan keywords")

    monkeypatch.setattr(candidate_stage, "_upsert_candidate_stage", _noop_async)
    monkeypatch.setattr(candidate_stage, "_candidate_needs_detail", lambda _record: False)
    monkeypatch.setattr(candidate_stage, "_materialize_candidate", _should_not_run_async)

    queued = await candidate_stage._process_discover_candidate(context, state, cand)

    assert queued is False
    assert state.saved == 0
    assert state.errors == 0
