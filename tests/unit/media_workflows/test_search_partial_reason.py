"""The code and reason a partially successful search job shows instead of the JOB_PARTIAL_SUCCESS placeholder."""

from types import SimpleNamespace

from domain.media_workflows.search import SearchResult, SourceOutcome
from services.media_workflows.search.results import partial_search_reason


def _source(source_id, status, error_code=None):
    return SourceOutcome(source_id, status, (), 1, 1, False, error_code, None, {})


def _decision(decision, reason_code=None):
    return SimpleNamespace(decision=decision, reason_code=reason_code)


def _frozen(candidates=0):
    return {"counts": {"candidates": candidates}}


def test_an_unfinished_source_comes_first_and_skipped_sources_are_not_counted():
    result = SearchResult(
        (),
        "partial",
        (_source("tg_public", "success"), _source("pansou", "failed", "PANSOU_HTTP_ERROR"), _source("crawler", "skipped", "SOURCE_DISABLED")),
        False,
    )
    assert partial_search_reason(result, _frozen(), [_decision("review", "RESOURCE_ACCESS_REQUIRED")]) == (
        "PANSOU_HTTP_ERROR",
        "2 个来源里有 1 个没有完整返回结果",
    )


def test_candidates_left_for_review_name_the_first_reason():
    result = SearchResult((), "success", (_source("manual", "success"),), False)
    decisions = [_decision("accepted"), _decision("review", "SHARE_PAGINATION_INCOMPLETE"), _decision("unavailable", "MAGNET_EVIDENCE_MISSING")]
    assert partial_search_reason(result, _frozen(), decisions) == ("SHARE_PAGINATION_INCOMPLETE", "2 个资源需要人工确认")
    assert partial_search_reason(result, _frozen(), [_decision("review")]) == ("SEARCH_INCOMPLETE", "1 个资源需要人工确认")


def test_truncation_alone_still_gets_its_own_code():
    sources = (_source("manual", "success"),)
    assert partial_search_reason(SearchResult((), "success", sources, True), _frozen(), [_decision("accepted")]) == (
        "SEARCH_HIT_BUDGET_EXCEEDED",
        "搜到的资源超过上限，只看了前面一部分",
    )
    assert partial_search_reason(SearchResult((), "success", sources, False), _frozen(20), [_decision("accepted")]) == (
        "SEARCH_CANDIDATES_TRUNCATED",
        "候选资源太多，只保留了前 20 个",
    )
