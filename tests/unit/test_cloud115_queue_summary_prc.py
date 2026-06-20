from __future__ import annotations

from tg_bot.features.cloud115.queue import _summarize_tasks


def test_summarize_tasks_tolerates_malformed_task_items() -> None:
    text = _summarize_tasks(
        [
            {"status": "done"},
            "unexpected-item",
            {"state": "running"},
        ]
    )

    assert "总数：3" in text
    assert "done×1" in text
    assert "running×1" in text
    assert "unknown×1" in text
