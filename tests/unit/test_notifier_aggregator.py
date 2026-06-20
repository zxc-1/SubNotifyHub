from __future__ import annotations

from types import SimpleNamespace

import pytest

from domain.models import NotificationContent
from notifier.notifiers import aggregator
from notifier.notifiers.aggregator import AggregatingNotifier


@pytest.mark.asyncio
async def test_aggregating_notifier_sends_directly_when_flush_task_creation_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[NotificationContent] = []

    class _Base:
        async def send(self, content: NotificationContent) -> None:
            sent.append(content)

    def _fail_create_task(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("task creation rejected")

    monkeypatch.setattr(
        aggregator,
        "get_settings",
        lambda: SimpleNamespace(
            NOTIFIER_AGGREGATE_WINDOW=30.0,
            NOTIFIER_AGGREGATE_MAX_ITEMS=20,
        ),
    )
    monkeypatch.setattr(aggregator, "create_task_logged", _fail_create_task)

    notifier = AggregatingNotifier(_Base())
    content = NotificationContent(
        text="demo",
        media_type="Episode",
        series_name="Demo Series",
        series_id="series-1",
    )

    await notifier.send(content)

    assert sent == [content]
    assert notifier._groups == {}
