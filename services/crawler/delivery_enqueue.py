from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from crawler.queue.enqueue import enqueue_delivery_for_article, retry_delivery_task
from services.crawler.candidate_ranker import DeliveryRanking, rank_candidates_for_delivery

_ACTIVE_STATUSES = {"pending", "running", "submitted"}


@dataclass(slots=True)
class RankedDeliveryResult:
    queued: bool
    already: bool = False
    requeued: bool = False
    task_id: str = ""
    status: str = ""
    requested_article_id: str = ""
    selected_article_id: str = ""
    group_key: str = ""
    error_code: str = ""
    error_message: str = ""

    def to_response(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value not in {"", None}}


def _enqueue_failed(article_id: int | str, exc: BaseException | None = None) -> RankedDeliveryResult:
    return RankedDeliveryResult(
        queued=False,
        already=False,
        requested_article_id=str(article_id),
        error_code="ENQUEUE_FAILED",
        error_message="deliver_enqueue_failed",
        status=type(exc).__name__ if exc is not None else "",
    )


def _no_deliverable_candidate(article_id: int | str, ranking: DeliveryRanking) -> RankedDeliveryResult:
    return RankedDeliveryResult(
        queued=False,
        already=False,
        requested_article_id=str(ranking.requested_article_id or article_id),
        group_key=ranking.group_key,
        error_code="NO_DELIVERABLE_CANDIDATE",
        error_message="no_deliverable_candidate",
    )


def _delivery_meta(ranking: DeliveryRanking) -> dict[str, Any]:
    best_id = str(ranking.best.article_id if ranking.best else "")
    return {
        "requested_article_id": str(ranking.requested_article_id),
        "selected_article_id": best_id,
        "group_key": ranking.group_key,
        "candidate_max_attempt": 2,
        "candidates": [candidate.to_meta() for candidate in ranking.candidates],
    }


async def _load_existing_task(pool: Any, *, article_id: str, deliver_to: str, save_path: str) -> dict[str, Any] | None:
    return await pool.fetchone_optional(
        """
        SELECT id, status
        FROM crawler.crawler_delivery_tasks
        WHERE article_id=$1 AND deliver_to=$2 AND save_path=$3
        ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC
        LIMIT 1
        """,
        int(str(article_id).strip()),
        deliver_to,
        save_path,
    )


async def enqueue_ranked_delivery(
    pool: Any,
    article_id: int | str,
    deliver_to: str,
    save_path: str,
    notify_enabled: bool | None = None,
) -> RankedDeliveryResult:
    try:
        ranking = await rank_candidates_for_delivery(pool, article_id, limit=12)
        best = ranking.best
        if best is None or not best.magnet:
            return _no_deliverable_candidate(article_id, ranking)

        selected_id = str(best.article_id)
        meta = _delivery_meta(ranking)
        inserted = await enqueue_delivery_for_article(
            pool,
            article_id=selected_id,
            deliver_to=deliver_to,
            magnet=best.magnet,
            save_path=save_path,
            meta=meta,
            notify_enabled=notify_enabled,
        )
        if inserted:
            return RankedDeliveryResult(
                queued=True,
                already=False,
                requested_article_id=str(ranking.requested_article_id),
                selected_article_id=selected_id,
                group_key=ranking.group_key,
            )

        existing = await _load_existing_task(pool, article_id=selected_id, deliver_to=deliver_to, save_path=save_path)
        status = str((existing or {}).get("status") or "").strip().lower()
        task_id = str((existing or {}).get("id") or "")
        if status == "failed" and task_id:
            await retry_delivery_task(pool, task_id)
            return RankedDeliveryResult(
                queued=True,
                already=True,
                requeued=True,
                task_id=task_id,
                status=status,
                requested_article_id=str(ranking.requested_article_id),
                selected_article_id=selected_id,
                group_key=ranking.group_key,
            )
        if status in _ACTIVE_STATUSES:
            return RankedDeliveryResult(
                queued=True,
                already=True,
                task_id=task_id,
                status=status,
                requested_article_id=str(ranking.requested_article_id),
                selected_article_id=selected_id,
                group_key=ranking.group_key,
            )
        if status == "success":
            return RankedDeliveryResult(
                queued=False,
                already=True,
                task_id=task_id,
                status=status,
                requested_article_id=str(ranking.requested_article_id),
                selected_article_id=selected_id,
                group_key=ranking.group_key,
            )
        return RankedDeliveryResult(
            queued=False,
            already=True,
            task_id=task_id,
            status=status or "duplicate",
            requested_article_id=str(ranking.requested_article_id),
            selected_article_id=selected_id,
            group_key=ranking.group_key,
        )
    except (RuntimeError, ValueError, TypeError, OSError) as exc:
        return _enqueue_failed(article_id, exc)
