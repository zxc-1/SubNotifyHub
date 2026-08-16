"""Strict mode-aware candidate selection for crawler delivery."""

from __future__ import annotations

from typing import Literal

from .candidate_ranker import DeliveryRanking, RankedCandidate


class CandidateSelectionError(ValueError):
    """Stable validation error returned to the delivery handler."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def choose_delivery_candidate(
    ranking: DeliveryRanking,
    *,
    mode: Literal["auto", "explicit"],
    selected_article_id: str | None,
    explicit_candidate: RankedCandidate | None = None,
) -> RankedCandidate:
    """Choose exactly one candidate without implicit cross-mode fallback."""

    if mode == "auto":
        if ranking.best is None or not ranking.best.magnet:
            raise CandidateSelectionError("NO_DELIVERABLE_CANDIDATE", "no_deliverable_candidate")
        return ranking.best
    if mode != "explicit":
        raise CandidateSelectionError("INVALID_MODE", "unknown_delivery_mode")
    selected = str(selected_article_id or "").strip()
    if not selected:
        raise CandidateSelectionError("INVALID_CANDIDATE", "selected_article_id_required")
    if explicit_candidate is None:
        raise CandidateSelectionError("INVALID_CANDIDATE", "candidate_not_in_same_number_or_missing_magnet")
    if str(explicit_candidate.article_id).strip() != selected or not str(explicit_candidate.magnet or "").strip():
        raise CandidateSelectionError("INVALID_CANDIDATE", "candidate_not_in_same_number_or_missing_magnet")
    return explicit_candidate
