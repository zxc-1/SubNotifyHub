from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.crawler import handlers


def test_enabled_targets_from_cfg_parses_string_false() -> None:
    cfg = SimpleNamespace(deliver_115_enabled="false", deliver_cd2_enabled="0")

    assert handlers._enabled_targets_from_cfg(cfg) == (False, False)


@pytest.mark.asyncio
async def test_enqueue_delivery_parses_string_false_notify_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config
    import services.crawler.delivery_enqueue as delivery_enqueue
    from services.crawler.delivery_enqueue import RankedDeliveryResult

    captured: dict[str, object] = {}

    async def _enqueue_ranked_delivery(_pool, article_id, deliver_to, save_path, notify_enabled=None):
        captured["article_id"] = article_id
        captured["deliver_to"] = deliver_to
        captured["save_path"] = save_path
        captured["notify_enabled"] = notify_enabled
        return RankedDeliveryResult(queued=True, requested_article_id=str(article_id), selected_article_id=str(article_id))

    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_cd2_enabled=False,
            deliver_115_save_path="/downloads",
            deliver_notify_enabled="false",
        ),
    )
    monkeypatch.setattr(delivery_enqueue, "enqueue_ranked_delivery", _enqueue_ranked_delivery)

    ok, _message = await handlers._enqueue_delivery(
        object(),
        item={"article_id": "1", "magnet": "magnet:?xt=urn:btih:abc"},
        deliver_to="115",
    )

    assert ok is True
    assert captured["notify_enabled"] is False


@pytest.mark.asyncio
async def test_enqueue_delivery_reports_no_deliverable_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config
    import services.crawler.delivery_enqueue as delivery_enqueue
    from services.crawler.delivery_enqueue import RankedDeliveryResult

    async def _enqueue_ranked_delivery(_pool, article_id, deliver_to, save_path, notify_enabled=None):  # noqa: ANN001, ARG001
        return RankedDeliveryResult(
            queued=False,
            requested_article_id=str(article_id),
            error_code="NO_DELIVERABLE_CANDIDATE",
            error_message="no_deliverable_candidate",
        )

    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_cd2_enabled=False,
            deliver_115_save_path="/downloads",
            deliver_notify_enabled=True,
        ),
    )
    monkeypatch.setattr(delivery_enqueue, "enqueue_ranked_delivery", _enqueue_ranked_delivery)

    ok, message = await handlers._enqueue_delivery(
        object(),
        item={"article_id": "1"},
        deliver_to="115",
    )

    assert ok is False
    assert message == "该条目及同番号候选均没有可投递磁力链接"
