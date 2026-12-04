from __future__ import annotations

import pytest

from tg_bot.features.hotlist import commands


@pytest.mark.asyncio
async def test_hotlist_add_accepts_arg_text_without_command_name(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    upserts: list[dict[str, object]] = []

    async def fake_send(chat_id: int, text: str) -> None:
        del chat_id
        sent.append(text)

    monkeypatch.setattr(commands, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(commands, "get_subscription", lambda chat_id, list_key: None)
    monkeypatch.setattr(
        commands,
        "create_subscription",
        lambda chat_id, list_key, list_url, mode, **kwargs: upserts.append(
            {"chat_id": chat_id, "list_key": list_key, "list_url": list_url, "mode": mode, **kwargs}
        )
        or True,
    )
    monkeypatch.setattr(commands, "tg_send_message", fake_send)

    await commands.handle_cmd_hotlist_add(42, 7, "private", "https://movie.douban.com/subject_collection/movie_hot_gaia")

    assert upserts == [
        {
            "chat_id": 42,
            "list_key": "movie_hot_gaia",
            "list_url": "https://m.douban.com/subject_collection/movie_hot_gaia/",
            "mode": "incremental",
            "system_filters": {
                "sub_policy": "new_only",
                "page_size": 20,
                "baseline_pages": 1,
                "backfill_cursor": 0,
                "baseline_ready": False,
                "baseline_attempts": 0,
            },
        }
    ]
    assert sent == ["✅ 已订阅：movie_hot_gaia"]


@pytest.mark.asyncio
async def test_hotlist_rule_accepts_arg_text_without_command_name(monkeypatch: pytest.MonkeyPatch) -> None:
    patched: list[dict[str, object]] = []
    sent: list[str] = []

    async def fake_send(chat_id: int, text: str) -> None:
        del chat_id
        sent.append(text)

    monkeypatch.setattr(commands, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(commands, "get_subscription", lambda chat_id, list_key: {"filters": {}})
    monkeypatch.setattr(
        commands,
        "patch_subscription_filters",
        lambda chat_id, list_key, patch, **cas: patched.append({"chat_id": chat_id, "list_key": list_key, "patch": patch, **cas}),
    )
    monkeypatch.setattr(commands, "tg_send_message", fake_send)

    await commands.handle_cmd_hotlist_rule(42, 7, "private", "movie_hot_gaia min_rating=8 media=movie")

    assert patched[0]["chat_id"] == 42
    assert patched[0]["list_key"] == "movie_hot_gaia"
    assert patched[0]["patch"]["auto_rules"]["min_rating"] == 8.0
    assert patched[0]["patch"]["auto_rules"]["media"] == "movie"
    assert sent and sent[0].startswith("✅ 已更新规则：movie_hot_gaia")
