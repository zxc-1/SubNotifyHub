"""How a subscription run's search outcome becomes its job state: one flaky source does not fail a routine round."""

import pytest

from application.usecases.media_workflows.subscription_finalize import _run_summary
from domain.media_workflows.library import EpisodeKey
from services.media_workflows.subscriptions.inventory import InventoryDemand, InventoryView

E1, E2 = EpisodeKey("tv", 99, 1, 1), EpisodeKey("tv", 99, 1, 2)
STRM = {"committed": 0, "required": 0, "changed": 0}


def _search(status, *, selection="complete", truncated=False):
    return {"search_status": status, "selection_status": selection, "truncated": truncated}


def _summary(search, *, verified=frozenset()):
    inventory = InventoryView({episode: {"file_id": f"f{episode.episode}"} for episode in verified}, frozenset(), {})
    demand = InventoryDemand(frozenset({E1, E2}), frozenset(), frozenset({E1, E2}) - verified, "incomplete")
    return _run_summary(inventory, demand, search, STRM, {}, {})


@pytest.mark.parametrize(
    "search",
    [_search("partial"), _search("success", selection="partial"), _search("success", truncated=True)],
    ids=["one-source-failed", "selection-unfinished", "truncated"],
)
def test_an_unfinished_search_that_found_nothing_new_still_completes_the_round_with_a_warning(search):
    summary = _summary(search)
    assert (summary.state, summary.outcome, summary.code) == ("succeeded", "no_update", None)
    assert summary.result["warnings"] == [{"code": "SEARCH_INCOMPLETE"}]


@pytest.mark.parametrize("status", ["failed", "not_configured", "unsupported"])
def test_a_round_whose_every_source_failed_is_reported_as_failed(status):
    summary = _summary(_search(status))
    assert (summary.state, summary.outcome, summary.code) == ("failed", "search_incomplete", "SEARCH_INCOMPLETE")
    assert (_summary(_search(status), verified=frozenset({E1})).state) == "partial_success"


def test_a_complete_search_reports_no_warning():
    summary = _summary(_search("success"))
    assert summary.state == "succeeded" and "warnings" not in summary.result


def _lifecycle(*, upgrading, pause_when_complete=True, continue_ongoing=True):
    from application.usecases.media_workflows.subscription_finalize import _next_lifecycle

    item = {"policy": {"pause_when_complete": pause_when_complete, "continue_ongoing": continue_ongoing}}
    inventory = InventoryView({E1: {"file_id": "f1"}, E2: {"file_id": "f2"}}, frozenset(), {})
    demand = InventoryDemand(frozenset({E1, E2}), frozenset(), frozenset(), "complete")
    return _next_lifecycle(item, {"lifecycle": "active"}, inventory, demand, STRM, scoped=False, upgrading=upgrading)


def test_a_complete_subscription_pauses_unless_upgrades_keep_looking_for_better_versions():
    assert _lifecycle(upgrading=False) == "paused"
    assert _lifecycle(upgrading=False, pause_when_complete=False, continue_ongoing=False) == "paused"
    assert _lifecycle(upgrading=True) == "active"
    assert _lifecycle(upgrading=True, pause_when_complete=False, continue_ongoing=False) == "active"


def test_a_discovery_larger_than_the_result_budget_keeps_its_leading_hits_instead_of_failing_the_round():
    from dataclasses import asdict

    from application.usecases.media_workflows.subscription_pipeline import _fit_discovery
    from domain.media_workflows.library import MediaEvidence
    from domain.media_workflows.search import ResourceHit, SearchResult, SourceOutcome
    from services.media_workflows.stores.subscriptions import json_value

    evidence = MediaEvidence("Show", 2024, (E1,), {}, 1, ())
    hits = tuple(ResourceHit(f"hit-{n}", "share", "ready", "pan115", {"note": "x" * 200}, None, evidence, None, None, ()) for n in range(200))
    rejected = tuple(ResourceHit(f"other-{n}", "share", "ready", "pan115", {"note": "y" * 200}, None, evidence, None, None, ()) for n in range(50))
    # 来源自己的命中里既有并进结果的，也有被过滤掉的
    found = SearchResult(hits, "success", (SourceOutcome("pansou", "success", hits + rejected, 1, 200, False, None, None, {}),), False)
    size = len(json_value(asdict(found)).encode())
    assert _fit_discovery(found, size) is found
    trimmed = _fit_discovery(found, size // 4)
    assert len(json_value(asdict(trimmed)).encode()) <= size // 4
    assert 0 < len(trimmed.hits) < 200 and trimmed.hits == hits[: len(trimmed.hits)]
    assert (trimmed.truncated, trimmed.status) == (True, "partial")
    assert trimmed.outcomes[0].hits == trimmed.hits
