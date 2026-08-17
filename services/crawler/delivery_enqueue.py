from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

from crawler.queue.enqueue import enqueue_delivery_for_article, retry_delivery_task
from services.crawler.candidate_ranker import DeliveryRanking, RankedCandidate, load_explicit_candidate, rank_candidates_for_delivery
from services.crawler.candidate_selection import CandidateSelectionError, choose_delivery_candidate
from services.crawler.delivery_target import DeliveryTarget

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
    mode: str = ""
    target: dict[str, Any] | None = None
    group_key: str = ""
    error_code: str = ""
    error_message: str = ""

    def to_response(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None and value != ""}


def _enqueue_failed(
    article_id: int | str,
    *,
    mode: str,
    target: DeliveryTarget,
    exc: BaseException | None = None,
) -> RankedDeliveryResult:
    return RankedDeliveryResult(
        queued=False,
        already=False,
        requested_article_id=str(article_id),
        mode=mode,
        target=target.to_payload(),
        error_code="ENQUEUE_FAILED",
        error_message="deliver_enqueue_failed",
        status=type(exc).__name__ if exc is not None else "",
    )


def _selection_error(
    article_id: int | str,
    ranking: DeliveryRanking,
    *,
    mode: str,
    target: DeliveryTarget,
    exc: CandidateSelectionError,
) -> RankedDeliveryResult:
    return RankedDeliveryResult(
        queued=False,
        already=False,
        requested_article_id=str(ranking.requested_article_id or article_id),
        mode=mode,
        target=target.to_payload(),
        group_key=ranking.group_key,
        error_code=exc.code,
        error_message=exc.message,
    )


def _delivery_meta(
    ranking: DeliveryRanking,
    *,
    mode: Literal["auto", "explicit"],
    selected: RankedCandidate,
) -> dict[str, Any]:
    candidates = [selected] if mode == "explicit" else ranking.candidates
    return {
        "mode": mode,
        "requested_article_id": str(ranking.requested_article_id),
        "selected_article_id": str(selected.article_id),
        "group_key": ranking.group_key,
        "candidate_max_attempt": 2,
        "candidates": [candidate.to_meta() for candidate in candidates],
    }


async def _load_existing_task(pool: Any, *, article_id: str, target: DeliveryTarget) -> dict[str, Any] | None:
    normalized_article_id = int(str(article_id).strip())
    existing = await pool.fetchone_optional(
        """
        SELECT id, status
        FROM crawler.crawler_delivery_tasks
        WHERE article_id=$1 AND deliver_to=$2 AND target_key=$3
        ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC
        LIMIT 1
        """,
        normalized_article_id,
        target.provider,
        target.target_key,
    )
    if existing is not None:
        return existing

    # Older rows predate the frozen target contract.  A default 115 target has
    # no CID to compare, so it may safely retry the most recent legacy 115 row;
    # an explicit CID never falls through to an ambiguous legacy path.
    if target.provider == "115" and target.directory_cid is None:
        return await pool.fetchone_optional(
            """
            SELECT id, status
            FROM crawler.crawler_delivery_tasks
            WHERE article_id=$1
              AND deliver_to='115'
              AND (target_key IS NULL OR target_key='' OR target_key LIKE 'legacy:115:%')
            ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC
            LIMIT 1
            """,
            normalized_article_id,
        )

    if target.provider == "cd2" and target.save_path:
        return await pool.fetchone_optional(
            """
            SELECT id, status
            FROM crawler.crawler_delivery_tasks
            WHERE article_id=$1
              AND deliver_to='cd2'
              AND save_path=$2
              AND (target_key IS NULL OR target_key='' OR target_key='legacy:cd2:' || $2)
            ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC
            LIMIT 1
            """,
            normalized_article_id,
            target.save_path,
        )
    return None


async def enqueue_ranked_delivery(
    pool: Any,
    article_id: int | str,
    target: DeliveryTarget,
    notify_enabled: bool | None = None,
    *,
    mode: Literal["auto", "explicit"] = "auto",
    selected_article_id: str | None = None,
) -> RankedDeliveryResult:
    try:
        ranking = await rank_candidates_for_delivery(pool, article_id, limit=12)
        explicit_candidate = None
        if mode == "explicit" and str(selected_article_id or "").strip():
            explicit_candidate = await load_explicit_candidate(
                pool,
                requested_article_id=article_id,
                selected_article_id=str(selected_article_id),
            )
        try:
            selected = choose_delivery_candidate(
                ranking,
                mode=mode,
                selected_article_id=selected_article_id,
                explicit_candidate=explicit_candidate,
            )
        except CandidateSelectionError as exc:
            return _selection_error(article_id, ranking, mode=mode, target=target, exc=exc)

        selected_id = str(selected.article_id)
        meta = _delivery_meta(ranking, mode=mode, selected=selected)
        result_context = {
            "mode": mode,
            "target": target.to_payload(),
            "requested_article_id": str(ranking.requested_article_id),
            "selected_article_id": selected_id,
            "group_key": ranking.group_key,
        }
        existing = await _load_existing_task(pool, article_id=selected_id, target=target)
        if existing is None:
            inserted = await enqueue_delivery_for_article(
                pool,
                article_id=selected_id,
                target=target,
                magnet=selected.magnet,
                meta=meta,
                notify_enabled=notify_enabled,
            )
            if inserted:
                return RankedDeliveryResult(
                    queued=True,
                    already=False,
                    **result_context,
                )
            existing = await _load_existing_task(pool, article_id=selected_id, target=target)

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
                **result_context,
            )
        if status in _ACTIVE_STATUSES:
            return RankedDeliveryResult(
                queued=True,
                already=True,
                task_id=task_id,
                status=status,
                **result_context,
            )
        if status == "success":
            return RankedDeliveryResult(
                queued=False,
                already=True,
                task_id=task_id,
                status=status,
                **result_context,
            )
        return RankedDeliveryResult(
            queued=False,
            already=True,
            task_id=task_id,
            status=status or "duplicate",
            **result_context,
        )
    except (RuntimeError, ValueError, TypeError, OSError) as exc:
        return _enqueue_failed(article_id, mode=mode, target=target, exc=exc)
