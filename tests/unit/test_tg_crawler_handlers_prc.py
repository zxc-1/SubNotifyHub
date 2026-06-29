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
    import crawler.queue.enqueue as delivery_enqueue

    captured: dict[str, object] = {}

    async def _enqueue_delivery_for_article(_pool, **kwargs):
        captured.update(kwargs)
        return True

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
    monkeypatch.setattr(delivery_enqueue, "enqueue_delivery_for_article", _enqueue_delivery_for_article)

    ok, _message = await handlers._enqueue_delivery(
        object(),
        item={"article_id": "a1", "magnet": "magnet:?xt=urn:btih:abc"},
        deliver_to="115",
    )

    assert ok is True
    assert captured["notify_enabled"] is False
