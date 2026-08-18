from __future__ import annotations

from dataclasses import dataclass, field
from math import log2
from typing import Any

from services.crawler.numbering import group_key_for_article

_IN_FLIGHT_OR_DONE_STATUSES = {"pending", "running", "submitted", "success"}


@dataclass(slots=True)
class RankedCandidate:
    article_id: str
    magnet: str
    score: float
    title: str
    number: str
    source: str
    size: int | None
    emby: bool
    status: str
    reasons: list[str] = field(default_factory=list)

    def to_meta(self) -> dict[str, Any]:
        return {
            "article_id": self.article_id,
            "magnet": self.magnet,
            "score": self.score,
            "title": self.title,
            "number": self.number,
            "source": self.source,
            "size": self.size,
            "emby": self.emby,
            "status": self.status,
            "reasons": list(self.reasons),
        }


@dataclass(slots=True)
class DeliveryRanking:
    requested_article_id: str
    group_key: str
    best: RankedCandidate | None
    candidates: list[RankedCandidate]


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _as_int(value: Any) -> int | None:
    try:
        if value is None or str(value).strip() == "":
            return None
        return int(float(str(value).strip()))
    except (TypeError, ValueError, OverflowError):
        return None


def _score_row(row: dict[str, Any]) -> RankedCandidate:
    title = str(row.get("title") or "")
    section = str(row.get("section") or "")
    text = f"{title} {section}".lower()
    score = 0.0
    reasons: list[str] = []

    if "4k" in text or "2160p" in text:
        score += 35.0
        reasons.append("4k")
    elif "1080p" in text or "fhd" in text:
        score += 24.0
        reasons.append("1080p")
    elif "720p" in text:
        score += 10.0
        reasons.append("720p")

    if any(token in text for token in ("中文字幕", "中字", "字幕", "subtitle")):
        score += 18.0
        reasons.append("subtitle")
    if any(token in text for token in ("无码", "uncensored")):
        score += 8.0
        reasons.append("uncensored")

    size = _as_int(row.get("size"))
    if size and size > 0:
        size_score = min(12.0, log2(max(size, 1)) / 2.0)
        score += size_score
        reasons.append("size")

    emby = _as_bool(row.get("emby"))
    if emby:
        score -= 100.0
        reasons.append("emby")

    status = str(row.get("last_task_status") or "").strip().lower()
    if status in _IN_FLIGHT_OR_DONE_STATUSES:
        score -= 80.0
        reasons.append(f"delivery_status:{status}")

    magnet = str(row.get("magnet") or "").strip()
    if not magnet:
        score -= 200.0
        reasons.append("missing_magnet")

    return RankedCandidate(
        article_id=str(row.get("id") or row.get("article_id") or ""),
        magnet=magnet,
        score=round(score, 3),
        title=title,
        number=str(row.get("number") or ""),
        source=str(row.get("source") or ""),
        size=size,
        emby=emby,
        status=status,
        reasons=reasons,
    )


async def _load_requested(pool: Any, article_id: int | str) -> dict[str, Any] | None:
    return await pool.fetchone_optional(
        """
        SELECT
            a.id::text AS id,
            a.title,
            COALESCE(a.number, '') AS number
        FROM public.article a
        WHERE a.id=$1::bigint
        LIMIT 1
        """,
        int(str(article_id).strip()),
    )


async def _load_candidate_rows(pool: Any, requested: dict[str, Any], *, limit: int) -> list[dict[str, Any]]:
    number = str(requested.get("number") or "").strip()
    if number:
        return await pool.fetchall(
            """
            SELECT
                a.id::text AS id,
                a.title,
                COALESCE(a.number, '') AS number,
                a.magnet,
                COALESCE(a.source, '') AS source,
                COALESCE(a.section, '') AS section,
                a.size,
                COALESCE(f.emby, 0) AS emby,
                (
                    SELECT t.status
                    FROM crawler.crawler_delivery_tasks t
                    WHERE t.article_id = a.id
                    ORDER BY COALESCE(t.updated_at, t.created_at) DESC, t.created_at DESC
                    LIMIT 1
                ) AS last_task_status
            FROM public.article a
            LEFT JOIN public.article_flags f ON f.article_id = a.id
            WHERE COALESCE(a.number, '') = $1::text
              AND COALESCE(a.magnet, '') <> ''
            ORDER BY a.id DESC
            """,
            number,
        )

    return await pool.fetchall(
        """
        SELECT
            a.id::text AS id,
            a.title,
            COALESCE(a.number, '') AS number,
            a.magnet,
            COALESCE(a.source, '') AS source,
            COALESCE(a.section, '') AS section,
            a.size,
            COALESCE(f.emby, 0) AS emby,
            (
                SELECT t.status
                FROM crawler.crawler_delivery_tasks t
                WHERE t.article_id = a.id
                ORDER BY COALESCE(t.updated_at, t.created_at) DESC, t.created_at DESC
                LIMIT 1
            ) AS last_task_status
        FROM public.article a
        LEFT JOIN public.article_flags f ON f.article_id = a.id
        WHERE a.id = $1::bigint
          AND COALESCE(a.magnet, '') <> ''
        ORDER BY a.id DESC
        """,
        int(str(requested.get("id")).strip()),
    )


def _choose_best(candidates: list[RankedCandidate]) -> RankedCandidate | None:
    available = [candidate for candidate in candidates if candidate.magnet]
    if not available:
        return None
    non_emby = [candidate for candidate in available if not candidate.emby]
    pool = non_emby or available
    return pool[0] if pool else None


async def rank_candidates_for_delivery(pool: Any, article_id: int | str, limit: int = 12) -> DeliveryRanking:
    requested_id = str(article_id)
    requested = await _load_requested(pool, article_id)
    if not requested:
        return DeliveryRanking(requested_article_id=requested_id, group_key="", best=None, candidates=[])

    group_key = group_key_for_article(number=requested.get("number") or "", title=requested.get("title") or "")
    limit0 = max(1, int(limit or 12))
    rows = await _load_candidate_rows(pool, requested, limit=limit0)
    all_candidates = sorted((_score_row(dict(row)) for row in rows or []), key=lambda candidate: candidate.score, reverse=True)
    best = _choose_best(all_candidates)
    candidates = all_candidates[:limit0]
    if best is not None and all(candidate.article_id != best.article_id for candidate in candidates):
        candidates = [best, *candidates][:limit0]
    return DeliveryRanking(
        requested_article_id=str(requested.get("id") or requested_id),
        group_key=group_key,
        best=best,
        candidates=candidates,
    )


async def load_explicit_candidate(
    pool: Any,
    *,
    requested_article_id: int | str,
    selected_article_id: int | str,
) -> RankedCandidate | None:
    """Load a user-selected candidate constrained to the requested number.

    The query intentionally does not use title similarity or ranking scores to
    establish membership.  A missing number is only allowed to select the
    requested row itself, preventing unrelated articles from being treated as
    candidates.
    """

    requested = await _load_requested(pool, requested_article_id)
    if not requested:
        return None
    try:
        selected_int = int(str(selected_article_id).strip())
    except (TypeError, ValueError, OverflowError):
        return None
    requested_number = str(requested.get("number") or "").strip()
    if not requested_number:
        try:
            if selected_int != int(str(requested.get("id") or requested_article_id).strip()):
                return None
        except (TypeError, ValueError, OverflowError):
            return None
        number_clause = ""
        args: tuple[Any, ...] = (selected_int,)
    else:
        number_clause = "AND COALESCE(a.number, '') = $2::text"
        args = (selected_int, requested_number)
    row = await pool.fetchone_optional(
        f"""
        SELECT
            a.id::text AS id,
            a.title,
            COALESCE(a.number, '') AS number,
            a.magnet,
            COALESCE(a.source, '') AS source,
            COALESCE(a.section, '') AS section,
            a.size,
            COALESCE(f.emby, 0) AS emby,
            (
                SELECT t.status
                FROM crawler.crawler_delivery_tasks t
                WHERE t.article_id = a.id
                ORDER BY COALESCE(t.updated_at, t.created_at) DESC, t.created_at DESC
                LIMIT 1
            ) AS last_task_status
        FROM public.article a
        LEFT JOIN public.article_flags f ON f.article_id = a.id
        WHERE a.id = $1::bigint
          AND COALESCE(a.magnet, '') <> ''
          {number_clause}
        LIMIT 1
        """,
        *args,
    )
    return _score_row(dict(row)) if row else None
