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


@pytest.mark.asyncio
async def test_process_discover_candidate_records_observability_warning_when_discovered_stage_upsert_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cand = Candidate(
        external_id="1001",
        detail_url="https://example.com/t/1001",
        meta={"title": "高清无码 中文字幕", "fetch_url": "https://example.com/fetch/1001"},
    )
    context = SimpleNamespace(
        job=SimpleNamespace(source="sehuatang", params={}),
        plugin=SimpleNamespace(),
        plugin_ctx={},
        ctx={},
        pool=object(),
    )
    state = candidate_stage.DiscoverJobState()
    upsert_calls: list[str] = []

    async def _upsert_candidate_stage(*_args: object, **kwargs: object) -> None:
        upsert_calls.append(str(kwargs.get("status") or ""))
        if kwargs.get("status") == "discovered":
            raise RuntimeError("discovered upsert boom")
        return None

    monkeypatch.setattr(candidate_stage, "_upsert_candidate_stage", _upsert_candidate_stage)
    monkeypatch.setattr(candidate_stage, "_candidate_needs_detail", lambda _record: True)

    queued = await candidate_stage._process_discover_candidate(context, state, cand)

    assert queued is True
    assert upsert_calls == ["discovered", "detail_queued"]
    assert state.observability_warnings == [
        {
            "site": "crawler/run_job:upsert_discovered",
            "reason": "upsert_discovered_failed",
            "error": "discovered upsert boom",
            "external_id": "1001",
            "status": "discovered",
        }
    ]


@pytest.mark.asyncio
async def test_persist_discovered_candidates_advances_heartbeat_even_when_candidates_need_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cand_1 = Candidate(external_id="1001", detail_url="https://example.com/t/1001", meta={"title": "A", "fetch_url": "https://example.com/fetch/1001"})
    cand_2 = Candidate(external_id="1002", detail_url="https://example.com/t/1002", meta={"title": "B", "fetch_url": "https://example.com/fetch/1002"})
    context = SimpleNamespace(
        job=SimpleNamespace(source="sehuatang", params={}),
        plugin=SimpleNamespace(),
        plugin_ctx={},
        ctx={},
        pool=object(),
    )
    state = candidate_stage.DiscoverJobState(candidates=[cand_1, cand_2])
    heartbeat_calls: list[tuple[int, int]] = []

    async def _heartbeat(_context: object, *, progress_done: int, progress_total: int, site: str) -> None:
        del site
        heartbeat_calls.append((progress_done, progress_total))

    async def _noop_upsert(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(candidate_stage, "_mark_discover_heartbeat", _heartbeat)
    monkeypatch.setattr(candidate_stage, "_upsert_candidate_stage", _noop_upsert)
    monkeypatch.setattr(candidate_stage, "_candidate_needs_detail", lambda _record: True)
    monkeypatch.setattr(
        candidate_stage, "_materialize_candidate", lambda *_args, **_kwargs: pytest.fail("materialize should not run when candidate needs detail")
    )

    await candidate_stage.persist_discovered_candidates(context, state)

    assert heartbeat_calls == [(0, 2), (1, 2), (2, 2)]
