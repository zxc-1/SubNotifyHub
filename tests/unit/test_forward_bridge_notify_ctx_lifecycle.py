from __future__ import annotations

from typing import Any

import pytest

from forward_bridge import subscriptions_tasks
from forward_bridge.models import ForwardSubscribePayload
from forward_bridge.notify_ctx import get_notify_ctx, reset_notify_ctx, set_notify_ctx


def _payload() -> ForwardSubscribePayload:
    return ForwardSubscribePayload(
        tmdbid="101",
        name="Demo Show",
        type="tv",
        year="2024",
        season=2,
        source_tag="测试来源",
        source_label="用例",
        source_value="notify-ctx",
    )


@pytest.mark.asyncio
async def test_create_mediahelp_sub_task_resets_notify_ctx_after_success(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _Workflow:
        async def ensure_subscription(self, payload: ForwardSubscribePayload) -> tuple[bool, str]:
            captured.update(get_notify_ctx())
            return True, "ok"

    monkeypatch.setattr(subscriptions_tasks, "build_default_subscription_workflow", lambda: _Workflow())

    assert get_notify_ctx() == {}
    ok, detail = await subscriptions_tasks._create_mediahelp_sub_task_impl(_payload())

    assert (ok, detail) == (True, "ok")
    assert captured == {
        "year": "2024",
        "source_tag": "测试来源",
        "source_label": "用例",
        "source_value": "notify-ctx",
        "media_type": "tv",
    }
    assert get_notify_ctx() == {}


@pytest.mark.asyncio
async def test_create_mediahelp_sub_task_resets_notify_ctx_after_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Workflow:
        async def ensure_subscription(self, payload: ForwardSubscribePayload) -> tuple[bool, str]:
            raise RuntimeError("workflow failed")

    monkeypatch.setattr(subscriptions_tasks, "build_default_subscription_workflow", lambda: _Workflow())
    outer_token = set_notify_ctx({"source_tag": "outer"})
    try:
        with pytest.raises(RuntimeError, match="workflow failed"):
            await subscriptions_tasks._create_mediahelp_sub_task_impl(_payload())
        assert get_notify_ctx() == {"source_tag": "outer"}
    finally:
        reset_notify_ctx(outer_token)


def test_reset_notify_ctx_ignores_reused_token_runtime_error() -> None:
    token = set_notify_ctx({"source_tag": "one-shot"})
    reset_notify_ctx(token)

    reset_notify_ctx(token)

    assert get_notify_ctx() == {}
