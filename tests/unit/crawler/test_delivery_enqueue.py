from __future__ import annotations

import asyncio
from typing import Any

from services.crawler.candidate_ranker import DeliveryRanking, RankedCandidate
from services.crawler.delivery_enqueue import enqueue_ranked_delivery
from services.crawler.delivery_target import DeliveryTarget


def candidate(article_id: str, *, magnet: str = "magnet:?xt=urn:btih:abc") -> RankedCandidate:
    return RankedCandidate(
        article_id=article_id,
        magnet=magnet,
        score=86.0,
        title=f"SSIS-001 candidate {article_id}",
        number="SSIS-001",
        source="sht",
        size=2048,
        emby=False,
        status="",
        reasons=["1080p", "subtitle"],
    )


class FakePool:
    def __init__(self, existing: dict[str, Any] | None = None) -> None:
        self.existing = existing
        self.lookups: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchone_optional(self, query: str, *args: Any) -> dict[str, Any] | None:
        self.lookups.append((query, args))
        return self.existing


def run(coro):
    return asyncio.run(coro)


def test_enqueue_writes_best_candidate_article_magnet_and_meta(monkeypatch) -> None:
    calls: dict[str, Any] = {}
    best = candidate("2", magnet="magnet:?xt=urn:btih:222")
    ranking = DeliveryRanking(requested_article_id="1", group_key="n:ssis-001", best=best, candidates=[best, candidate("1")])

    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        return ranking

    async def fake_enqueue(pool, **kwargs):  # noqa: ANN001
        calls["enqueue"] = kwargs
        return True

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)
    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_delivery_for_article", fake_enqueue)

    result = run(enqueue_ranked_delivery(FakePool(), "1", DeliveryTarget(provider="cd2", save_path="/save"), notify_enabled=True))

    assert result.queued is True
    assert result.already is False
    assert result.selected_article_id == "2"
    assert calls["enqueue"]["article_id"] == "2"
    assert calls["enqueue"]["magnet"] == "magnet:?xt=urn:btih:222"
    assert calls["enqueue"]["target"] == DeliveryTarget(provider="cd2", save_path="/save")
    assert calls["enqueue"]["notify_enabled"] is True
    assert calls["enqueue"]["meta"] == {
        "mode": "auto",
        "requested_article_id": "1",
        "selected_article_id": "2",
        "group_key": "n:ssis-001",
        "candidate_max_attempt": 2,
        "candidates": [c.to_meta() for c in ranking.candidates],
    }


def test_existing_failed_best_task_is_retried(monkeypatch) -> None:
    retried: list[str] = []
    enqueued: list[str] = []
    best = candidate("2")
    ranking = DeliveryRanking(requested_article_id="1", group_key="n:ssis-001", best=best, candidates=[best])

    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        return ranking

    async def fake_enqueue(pool, **kwargs):  # noqa: ANN001, ARG001
        enqueued.append(str(kwargs["article_id"]))
        return False

    async def fake_retry(pool, task_id):  # noqa: ANN001
        retried.append(task_id)

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)
    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_delivery_for_article", fake_enqueue)
    monkeypatch.setattr("services.crawler.delivery_enqueue.retry_delivery_task", fake_retry)

    result = run(enqueue_ranked_delivery(FakePool({"id": "task-1", "status": "failed"}), "1", DeliveryTarget(provider="115", directory_cid=None)))

    assert result.queued is True
    assert result.requeued is True
    assert result.already is True
    assert result.task_id == "task-1"
    assert retried == ["task-1"]
    assert enqueued == []


def test_existing_pending_running_submitted_returns_already_queued(monkeypatch) -> None:
    best = candidate("2")
    ranking = DeliveryRanking(requested_article_id="1", group_key="n:ssis-001", best=best, candidates=[best])

    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        return ranking

    async def fake_enqueue(pool, **kwargs):  # noqa: ANN001, ARG001
        return False

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)
    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_delivery_for_article", fake_enqueue)

    for status in ("pending", "running", "submitted"):
        result = run(enqueue_ranked_delivery(FakePool({"id": f"task-{status}", "status": status}), "1", DeliveryTarget(provider="115", directory_cid=None)))
        assert result.queued is True
        assert result.already is True
        assert result.requeued is False
        assert result.status == status


def test_existing_success_returns_already_not_queued(monkeypatch) -> None:
    best = candidate("2")
    ranking = DeliveryRanking(requested_article_id="1", group_key="n:ssis-001", best=best, candidates=[best])

    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        return ranking

    async def fake_enqueue(pool, **kwargs):  # noqa: ANN001, ARG001
        return False

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)
    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_delivery_for_article", fake_enqueue)

    result = run(enqueue_ranked_delivery(FakePool({"id": "task-ok", "status": "success"}), "1", DeliveryTarget(provider="115", directory_cid=None)))

    assert result.queued is False
    assert result.already is True
    assert result.status == "success"
    assert result.task_id == "task-ok"


def test_ranker_lookup_or_enqueue_exception_maps_to_enqueue_failed(monkeypatch) -> None:
    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        raise RuntimeError("db down")

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)

    result = run(enqueue_ranked_delivery(FakePool(), "1", DeliveryTarget(provider="115", directory_cid=None)))

    assert result.queued is False
    assert result.already is False
    assert result.error_code == "ENQUEUE_FAILED"
    assert result.error_message == "deliver_enqueue_failed"


def test_no_deliverable_candidate_returns_specific_error_without_enqueue(monkeypatch) -> None:
    enqueue_called = False
    ranking = DeliveryRanking(requested_article_id="1", group_key="n:ssis-001", best=None, candidates=[])

    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        return ranking

    async def fake_enqueue(pool, **kwargs):  # noqa: ANN001, ARG001
        nonlocal enqueue_called
        enqueue_called = True
        return True

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)
    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_delivery_for_article", fake_enqueue)

    result = run(enqueue_ranked_delivery(FakePool(), "1", DeliveryTarget(provider="115", directory_cid=None)))

    assert enqueue_called is False
    assert result.queued is False
    assert result.error_code == "NO_DELIVERABLE_CANDIDATE"
    assert result.error_message == "no_deliverable_candidate"


def test_explicit_delivery_uses_selected_candidate_instead_of_ranking_best(monkeypatch) -> None:
    calls: dict[str, Any] = {}
    best = candidate("2", magnet="magnet:?xt=urn:btih:222")
    selected = candidate("3", magnet="magnet:?xt=urn:btih:333")
    ranking = DeliveryRanking(requested_article_id="1", group_key="n:ssis-001", best=best, candidates=[best])

    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        return ranking

    async def fake_load(pool, *, requested_article_id, selected_article_id):  # noqa: ANN001, ARG001
        calls["loaded"] = (str(requested_article_id), str(selected_article_id))
        return selected

    async def fake_enqueue(pool, **kwargs):  # noqa: ANN001
        calls["enqueue"] = kwargs
        return True

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)
    monkeypatch.setattr("services.crawler.delivery_enqueue.load_explicit_candidate", fake_load)
    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_delivery_for_article", fake_enqueue)

    result = run(
        enqueue_ranked_delivery(
            FakePool(),
            "1",
            DeliveryTarget(provider="115", directory_cid=None),
            mode="explicit",
            selected_article_id="3",
        )
    )

    assert result.queued is True
    assert result.mode == "explicit"
    assert result.selected_article_id == "3"
    assert calls["loaded"] == ("1", "3")
    assert calls["enqueue"]["article_id"] == "3"
    assert calls["enqueue"]["magnet"] == "magnet:?xt=urn:btih:333"
    assert calls["enqueue"]["meta"]["mode"] == "explicit"
    assert [row["article_id"] for row in calls["enqueue"]["meta"]["candidates"]] == ["3"]


def test_explicit_delivery_rejects_unknown_candidate_without_enqueue(monkeypatch) -> None:
    enqueue_called = False
    best = candidate("2")
    ranking = DeliveryRanking(requested_article_id="1", group_key="n:ssis-001", best=best, candidates=[best])

    async def fake_rank(pool, article_id, limit=12):  # noqa: ANN001, ARG001
        return ranking

    async def fake_load(pool, *, requested_article_id, selected_article_id):  # noqa: ANN001, ARG001
        return None

    async def fake_enqueue(pool, **kwargs):  # noqa: ANN001, ARG001
        nonlocal enqueue_called
        enqueue_called = True
        return True

    monkeypatch.setattr("services.crawler.delivery_enqueue.rank_candidates_for_delivery", fake_rank)
    monkeypatch.setattr("services.crawler.delivery_enqueue.load_explicit_candidate", fake_load)
    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_delivery_for_article", fake_enqueue)

    result = run(
        enqueue_ranked_delivery(
            FakePool(),
            "1",
            DeliveryTarget(provider="115", directory_cid=None),
            mode="explicit",
            selected_article_id="999",
        )
    )

    assert enqueue_called is False
    assert result.error_code == "INVALID_CANDIDATE"
