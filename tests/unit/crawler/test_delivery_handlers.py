from __future__ import annotations

from typing import Any

import pytest

from services.crawler.delivery_enqueue import RankedDeliveryResult
from services.crawler.delivery_handlers import _enqueue_delivery
from services.crawler.delivery_target import DeliveryTarget


@pytest.mark.asyncio
async def test_web_delivery_preserves_no_deliverable_candidate_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_enqueue_ranked_delivery(
        _pool: Any,
        article_id: str,
        target: DeliveryTarget,
        notify_enabled: bool | None = None,
        *,
        mode: str = "auto",
        selected_article_id: str | None = None,
    ) -> RankedDeliveryResult:
        return RankedDeliveryResult(
            queued=False,
            requested_article_id=article_id,
            group_key="n:ssis-001",
            error_code="NO_DELIVERABLE_CANDIDATE",
            error_message="no_deliverable_candidate",
        )

    def resp_err(code: str, message: str, **kwargs: Any) -> dict[str, Any]:
        return {"ok": False, "error": {"code": code, "message": message}, "meta": kwargs.get("meta") or {}}

    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_ranked_delivery", fake_enqueue_ranked_delivery)

    error, queue_state = await _enqueue_delivery(
        pool=object(),
        row={"id": "1"},
        target=DeliveryTarget(provider="115", directory_cid=None),
        notify_enabled=None,
        cfg_global_deliver_notify=True,
        resp_err=resp_err,
    )

    assert queue_state == {}
    assert error is not None
    assert error["error"]["code"] == "NO_DELIVERABLE_CANDIDATE"
    assert error["error"]["message"] == "no_deliverable_candidate"


@pytest.mark.asyncio
async def test_web_delivery_preserves_invalid_candidate_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_enqueue_ranked_delivery(
        _pool: Any,
        article_id: str,
        target: DeliveryTarget,
        notify_enabled: bool | None = None,
        *,
        mode: str,
        selected_article_id: str | None,
    ) -> RankedDeliveryResult:
        return RankedDeliveryResult(
            queued=False,
            mode=mode,
            requested_article_id=article_id,
            selected_article_id=str(selected_article_id or ""),
            error_code="INVALID_CANDIDATE",
            error_message="candidate_not_in_same_number_or_missing_magnet",
        )

    def resp_err(code: str, message: str, **kwargs: Any) -> dict[str, Any]:
        return {"ok": False, "error": {"code": code, "message": message}, "meta": kwargs.get("meta") or {}}

    monkeypatch.setattr("services.crawler.delivery_enqueue.enqueue_ranked_delivery", fake_enqueue_ranked_delivery)
    error, queue_state = await _enqueue_delivery(
        pool=object(),
        row={"id": "1"},
        target=DeliveryTarget(provider="115", directory_cid=None),
        mode="explicit",
        selected_article_id="999",
        notify_enabled=None,
        cfg_global_deliver_notify=True,
        resp_err=resp_err,
    )

    assert queue_state == {}
    assert error is not None
    assert error["error"] == {
        "code": "INVALID_CANDIDATE",
        "message": "candidate_not_in_same_number_or_missing_magnet",
    }
