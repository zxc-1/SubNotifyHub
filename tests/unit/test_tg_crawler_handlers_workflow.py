from __future__ import annotations

import tg_bot.features.crawler.handlers as handlers


def test_crawler_panel_workflow_covers_search_deliver_run() -> None:
    result = handlers.build_crawler_panel_trace()

    assert result["route"] == "crawler_panel"
    assert result["steps"] == ["panel", "plans", "recent", "search", "deliver", "config", "callback"]
    assert set(result) == {"route", "steps"}
