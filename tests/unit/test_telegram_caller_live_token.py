"""签到、115 健康检查的 TG 通知按当前 Token 发。

以前启动时用当时的 Token 建 caller；启动时没填 Token 就是 None，之后在配置页填了也不发，
改了 Token 也还用旧的，都要重启才生效。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

pytestmark = pytest.mark.asyncio


def _record_tg_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    from integrations import telegram_client

    calls: list[dict[str, Any]] = []

    async def _fake_tg_call_json(method: str, **kwargs: Any) -> dict[str, Any]:
        calls.append({"method": method, **kwargs})
        return {"ok": True}

    monkeypatch.setattr(telegram_client, "tg_call_json", _fake_tg_call_json)
    return calls


async def test_caller_reads_token_on_every_call(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations.telegram_client import TelegramBotCaller

    calls = _record_tg_calls(monkeypatch)
    token = {"value": "token-1"}
    caller = TelegramBotCaller(token_provider=lambda: token["value"])

    await caller.call_json("sendMessage", params={"chat_id": 1, "text": "a"})
    token["value"] = "token-2"
    await caller.call_json("sendMessage", params={"chat_id": 1, "text": "b"})

    assert [c["token"] for c in calls] == ["token-1", "token-2"]


async def test_caller_without_token_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations.telegram_client import TelegramBotCaller

    calls = _record_tg_calls(monkeypatch)
    caller = TelegramBotCaller(token_provider=lambda: "  ")

    # 还没配 Token：和以前不建 caller 一样什么都不发，也不每次报「缺少 token」
    assert await caller.call_json("sendMessage", params={"chat_id": 1, "text": "a"}) is None
    assert calls == []


async def test_fixed_token_caller_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    from integrations.telegram_client import TelegramBotCaller

    calls = _record_tg_calls(monkeypatch)
    caller = TelegramBotCaller(token=" token-1 ")

    await caller.call_json("sendMessage", params={"chat_id": 1, "text": "a"})

    assert caller._token == "token-1"
    assert [c["token"] for c in calls] == ["token-1"]


async def test_health_caller_is_built_without_token_and_sends_once_token_is_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    from bootstrap import lifecycle_hooks
    from settings import runtime

    current = SimpleNamespace(TG_BOT_TOKEN="")
    monkeypatch.setattr(runtime, "get_settings", lambda: current)
    calls = _record_tg_calls(monkeypatch)

    caller = lifecycle_hooks._build_tg_health_caller()

    assert caller is not None
    assert await caller.call_json("sendMessage", params={"chat_id": 1, "text": "a"}) is None
    # 在配置页填上 Token 之后，不重启也能发
    current.TG_BOT_TOKEN = "token-2"
    await caller.call_json("sendMessage", params={"chat_id": 1, "text": "b"})
    assert [c["token"] for c in calls] == ["token-2"]
