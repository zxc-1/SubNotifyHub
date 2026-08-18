from __future__ import annotations

import asyncio
from typing import Any

import pytest

from services.crawler.candidate_ranker import DeliveryRanking, RankedCandidate, load_explicit_candidate
from services.crawler.candidate_selection import CandidateSelectionError, choose_delivery_candidate


def candidate(article_id: str, *, number: str = "SSIS-001", magnet: str = "magnet:?xt=urn:btih:x") -> RankedCandidate:
    return RankedCandidate(
        article_id=article_id,
        magnet=magnet,
        score=float(article_id) if article_id.isdigit() else 1.0,
        title=f"{number} candidate {article_id}",
        number=number,
        source="sht",
        size=1024,
        emby=False,
        status="",
        reasons=[],
    )


class ExplicitCandidatePool:
    def __init__(self, candidate_number: str = "SSIS-001") -> None:
        self.calls = 0
        self.candidate_number = candidate_number
        self.arguments: list[tuple[Any, ...]] = []

    async def fetchone_optional(self, _query: str, *args: object) -> dict[str, object] | None:
        self.calls += 1
        self.arguments.append(args)
        if self.calls == 1:
            return {"id": "1", "title": "SSIS-001 requested", "number": "SSIS-001"}
        selected_id = str(args[0])
        expected_number = str(args[1]) if len(args) > 1 else ""
        if expected_number and self.candidate_number != expected_number:
            return None
        return {
            "id": selected_id,
            "number": self.candidate_number,
            "magnet": f"magnet:{selected_id}",
            "title": f"{self.candidate_number} {selected_id}",
            "source": "sht",
            "section": "高清",
            "size": 1024,
            "emby": 0,
            "last_task_status": "",
        }


def test_explicit_chooser_never_uses_ranking_best_as_fallback() -> None:
    ranking = DeliveryRanking("1", "n:ssis-001", candidate("2"), [candidate("2")])
    with pytest.raises(CandidateSelectionError) as exc_info:
        choose_delivery_candidate(ranking, mode="explicit", selected_article_id="99")
    assert exc_info.value.code == "INVALID_CANDIDATE"


def test_explicit_chooser_accepts_validated_candidate_outside_display_limit() -> None:
    ranking = DeliveryRanking("1", "n:ssis-001", candidate("2"), [candidate("2")])
    selected = choose_delivery_candidate(
        ranking,
        mode="explicit",
        selected_article_id="99",
        explicit_candidate=candidate("99"),
    )
    assert selected.article_id == "99"


def test_auto_chooser_uses_best() -> None:
    best = candidate("2")
    ranking = DeliveryRanking("1", "n:ssis-001", best, [best])
    assert choose_delivery_candidate(ranking, mode="auto", selected_article_id=None) is best


def test_auto_chooser_rejects_missing_best() -> None:
    with pytest.raises(CandidateSelectionError) as exc_info:
        choose_delivery_candidate(DeliveryRanking("1", "", None, []), mode="auto", selected_article_id=None)
    assert exc_info.value.code == "NO_DELIVERABLE_CANDIDATE"


def test_unknown_mode_has_stable_error() -> None:
    ranking = DeliveryRanking("1", "n:ssis-001", candidate("2"), [candidate("2")])
    with pytest.raises(CandidateSelectionError) as exc_info:
        choose_delivery_candidate(ranking, mode="bad", selected_article_id=None)  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_MODE"


def test_load_explicit_candidate_requires_same_number() -> None:
    pool = ExplicitCandidatePool()
    selected = asyncio.run(load_explicit_candidate(pool, requested_article_id="1", selected_article_id="99"))
    assert selected is not None
    assert selected.article_id == "99"
    assert selected.magnet == "magnet:99"
    assert pool.arguments == [(1,), (99, "SSIS-001")]


def test_load_explicit_candidate_rejects_foreign_number() -> None:
    pool = ExplicitCandidatePool(candidate_number="ABP-001")
    selected = asyncio.run(load_explicit_candidate(pool, requested_article_id="1", selected_article_id="99"))
    assert selected is None
