from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from crawler.utils.anti_bot import looks_like_challenge


@dataclass(slots=True)
class AccessAssessment:
    success: bool
    blocker: str
    signals: list[str]
    challenge_seen: bool


def assess_challenge_html(html: str) -> AccessAssessment:
    text = str(html or "")
    challenged = bool(looks_like_challenge(text))
    if challenged:
        return AccessAssessment(success=False, blocker="challenge", signals=["challenge"], challenge_seen=True)
    if not text.strip():
        return AccessAssessment(success=False, blocker="empty", signals=["empty"], challenge_seen=False)
    return AccessAssessment(success=True, blocker="ok", signals=[], challenge_seen=False)


def normalize_page_assessment(assessment: Any) -> AccessAssessment:
    if assessment is None:
        return AccessAssessment(success=False, blocker="empty", signals=["empty"], challenge_seen=False)
    success = bool(getattr(assessment, "success", False))
    blocker = str(getattr(assessment, "blocker", "") or "")
    signals_raw = getattr(assessment, "signals", [])
    signals = [str(x) for x in (signals_raw or []) if str(x)]
    challenge_seen = blocker == "challenge" or ("challenge" in signals)
    if not blocker:
        blocker = "ok" if success else "unknown"
    return AccessAssessment(
        success=success,
        blocker=blocker,
        signals=signals,
        challenge_seen=challenge_seen,
    )


__all__ = [
    "AccessAssessment",
    "assess_challenge_html",
    "normalize_page_assessment",
]
