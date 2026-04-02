from __future__ import annotations

from typing import Any

import pytest

from douban_hotlist.flow_types import HotlistItem, HotlistPollContext, HotlistPollState, HotlistResult
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.features.hotlist import commands
from tg_bot.features.hotlist import ui_router_flow as flow


def _callback(data: str, *, user_id: int = 7) -> dict[str, Any]:
    return {
        "id": "cb-1",
        "data": data,
        "from": {"id": user_id},
        "message": {"message_id": 11, "chat": {"id": 42}},
    }


def test_parse_hotlist_callback_defaults_invalid_view_to_main() -> None:
    ctx = flow.parse_hotlist_callback(_callback(f"{CBPrefix.HOTLIST}open:tok:list:v=weird"))

    assert ctx is not None
    assert ctx.view == "main"
    assert ctx.action.name == "open"


@pytest.mark.asyncio
async def test_handle_hotlist_callback_rejects_expired_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple[str, str]] = []

    async def fake_answer(cb_id: str, text: str) -> None:
        answers.append((cb_id, text))

    monkeypatch.setattr(flow, "get_payload", lambda token: None)
    monkeypatch.setattr(flow, "tg_answer_callback", fake_answer)

    await flow.handle_hotlist_callback(_callback(f"{CBPrefix.HOTLIST}open:tok:list"))

    assert answers == [("cb-1", "已过期，请重新发送榜单链接")]


@pytest.mark.asyncio
async def test_handle_hotlist_callback_rejects_unauthorized_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[str] = []

    async def fake_answer(cb_id: str, text: str) -> None:
        del cb_id
        answers.append(text)

    monkeypatch.setattr(flow, "get_payload", lambda token: {"chat_id": 42, "user_id": 99, "kind": "menu"})
    monkeypatch.setattr(flow, "tg_answer_callback", fake_answer)

    await flow.handle_hotlist_callback(_callback(f"{CBPrefix.HOTLIST}open:tok:list"))

    assert answers == ["无权限"]


@pytest.mark.asyncio
async def test_handle_hotlist_callback_toggles_receipt_message(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[str] = []
    edits: list[tuple[str, dict[str, Any] | None]] = []

    async def fake_answer(cb_id: str, text: str) -> None:
        del cb_id
        answers.append(text)

    async def fake_edit(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        del chat_id, message_id
        edits.append((text, reply_markup))

    monkeypatch.setattr(
        flow,
        "get_payload",
        lambda token: {"chat_id": 42, "user_id": 7, "kind": "hotlist_sub_receipt"},
    )
    monkeypatch.setattr(flow, "_render_hotlist_sub_receipt_text", lambda payload, expanded, token: ("receipt", {"inline_keyboard": [[{"text": "x"}]]}))
    monkeypatch.setattr(flow, "tg_answer_callback", fake_answer)
    monkeypatch.setattr(flow, "tg_edit_message_kb", fake_edit)

    await flow.handle_hotlist_callback(_callback(f"{CBPrefix.HOTLIST}exp:tok"))

    assert answers == ["…"]
    assert edits == [("receipt", {"inline_keyboard": [[{"text": "x"}]]})]


@pytest.mark.asyncio
async def test_handle_hotlist_callback_routes_rules_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[str] = []
    calls: list[dict[str, Any]] = []

    async def fake_answer(cb_id: str, text: str) -> None:
        del cb_id
        answers.append(text)

    async def fake_show(**kwargs):  # type: ignore[no-untyped-def]
        calls.append(kwargs)

    monkeypatch.setattr(flow, "get_payload", lambda token: {"chat_id": 42, "user_id": 7, "kind": "root", "chat_type": "private"})
    monkeypatch.setattr(flow, "tg_answer_callback", fake_answer)
    monkeypatch.setattr(flow, "show_hotlist_rules_hint", fake_show)

    await flow.handle_hotlist_callback(_callback(f"{CBPrefix.HOTLIST}rulesmenu:tok"))

    assert answers == ["…"]
    assert calls == [{"chat_id": 42, "user_id": 7, "chat_type": "private", "message_id": 11}]


@pytest.mark.asyncio
async def test_handle_cmd_hotlist_rule_updates_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    patched: list[dict[str, Any]] = []

    async def fake_send(chat_id: int, text: str) -> None:
        del chat_id
        sent.append(text)

    monkeypatch.setattr(commands, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(commands, "get_subscription", lambda chat_id, list_key: {"filters": {"kw_black": ["综艺"]}})
    monkeypatch.setattr(
        commands,
        "patch_subscription_filters",
        lambda chat_id, list_key, patch: patched.append({"chat_id": chat_id, "list_key": list_key, "patch": patch}),
    )
    monkeypatch.setattr(commands, "tg_send_message", fake_send)

    await commands.handle_cmd_hotlist_rule(42, 7, "private", "/hotlist_rule hk min_rating=8 media=movie")

    assert patched[0]["patch"]["auto_rules"]["min_rating"] == 8.0
    assert patched[0]["patch"]["auto_rules"]["media"] == "movie"
    assert sent and sent[0].startswith("✅ 已更新规则：hk")


@pytest.mark.asyncio
async def test_handle_cmd_hotlist_rule_clear_resets_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    patched: list[dict[str, Any]] = []

    async def fake_send(chat_id: int, text: str) -> None:
        del chat_id
        sent.append(text)

    monkeypatch.setattr(commands, "_owner_chat_id", lambda chat_id: chat_id)
    monkeypatch.setattr(commands, "get_subscription", lambda chat_id, list_key: {"filters": {"kw_black": ["综艺"]}})
    monkeypatch.setattr(
        commands,
        "patch_subscription_filters",
        lambda chat_id, list_key, patch: patched.append({"chat_id": chat_id, "list_key": list_key, "patch": patch}),
    )
    monkeypatch.setattr(commands, "tg_send_message", fake_send)

    await commands.handle_cmd_hotlist_rule(42, 7, "private", "/hotlist_rule hk clear")

    assert patched == [{"chat_id": 42, "list_key": "hk", "patch": {"auto_rules": {}}}]
    assert sent == ["🧹 已清空规则：hk"]


def test_hotlist_exact_name_modules_are_importable() -> None:
    from douban_hotlist import parser_extract, poll_auto_create, poll_fetch, poll_prepare, rules_eval

    assert poll_prepare is not None
    assert poll_fetch is not None
    assert poll_auto_create is not None
    assert rules_eval is not None
    assert parser_extract is not None


def test_build_poll_context_delegates_to_poll_prepare(monkeypatch: pytest.MonkeyPatch) -> None:
    import douban_hotlist.poll_prepare as poll_prepare
    from douban_hotlist import poller_flow

    expected = HotlistPollContext(list_key="hk", list_url="https://example.com/list/hk")
    called: dict[str, Any] = {}

    def fake_build_poll_context(*, list_key: str, list_url: str, task_registry: Any = None) -> HotlistPollContext:
        called["args"] = {"list_key": list_key, "list_url": list_url, "task_registry": task_registry}
        return expected

    monkeypatch.setattr(poll_prepare, "build_poll_context", fake_build_poll_context)

    actual = poller_flow._build_poll_context(list_key="hk", list_url="https://example.com/list/hk", task_registry="registry")

    assert actual is expected
    assert called["args"] == {"list_key": "hk", "list_url": "https://example.com/list/hk", "task_registry": "registry"}


@pytest.mark.asyncio
async def test_fetch_and_parse_page_delegates_to_poll_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    import douban_hotlist.poll_fetch as poll_fetch
    from douban_hotlist import poller_flow

    expected = HotlistResult(list_key="hk", list_url="https://example.com/list/hk", list_title="Hotlist", items=[])
    called: dict[str, Any] = {}

    async def fake_fetch_and_parse_page(*, list_key: str, list_url: str, count: int = 20) -> HotlistResult:
        called["args"] = {"list_key": list_key, "list_url": list_url, "count": count}
        return expected

    monkeypatch.setattr(poll_fetch, "fetch_and_parse_page", fake_fetch_and_parse_page)

    actual = await poller_flow.fetch_and_parse_page(list_key="hk", list_url="https://example.com/list/hk", count=9)

    assert actual is expected
    assert called["args"] == {"list_key": "hk", "list_url": "https://example.com/list/hk", "count": 9}


@pytest.mark.asyncio
async def test_execute_auto_subscriptions_delegates_to_poll_auto_create(monkeypatch: pytest.MonkeyPatch) -> None:
    import douban_hotlist.poll_auto_create as poll_auto_create
    from douban_hotlist import poller_flow

    called: dict[str, Any] = {}
    ctx = HotlistPollContext(list_key="hk", list_url="https://example.com/list/hk")
    state = HotlistPollState(auto_need_keys={"sid:movie"})

    async def fake_execute_auto_subscriptions(
        ctx_arg: HotlistPollContext,
        state_arg: HotlistPollState,
        *,
        settings: Any,
    ) -> tuple[int, int]:
        called["args"] = {"ctx": ctx_arg, "state": state_arg, "settings": settings}
        return 3, 1

    monkeypatch.setattr(poll_auto_create, "execute_auto_subscriptions", fake_execute_auto_subscriptions)

    actual = await poller_flow._execute_auto_subscriptions(ctx, state, settings="settings")

    assert actual == (3, 1)
    assert called["args"] == {"ctx": ctx, "state": state, "settings": "settings"}


def test_parse_hotlist_page_delegates_to_parser_extract(monkeypatch: pytest.MonkeyPatch) -> None:
    import douban_hotlist.parser_extract as parser_extract
    from douban_hotlist import parser

    expected_item = HotlistItem(subject_id="100", title="Movie", url="https://movie.douban.com/subject/100/", rank=1)
    called: dict[str, Any] = {}

    def fake_extract_page_items(html: str) -> tuple[list[HotlistItem], str]:
        called["html"] = html
        return [expected_item], "My List"

    monkeypatch.setattr(parser_extract, "extract_page_items", fake_extract_page_items)

    result = parser.parse_hotlist_page("https://movie.douban.com/subject_collection/hk/", "<html>demo</html>")

    assert result.list_title == "My List"
    assert result.items == [expected_item]
    assert called["html"] == "<html>demo</html>"


def test_parse_hotlist_api_items_delegates_to_parser_extract(monkeypatch: pytest.MonkeyPatch) -> None:
    import douban_hotlist.parser_extract as parser_extract
    from douban_hotlist import parser

    called: dict[str, Any] = {}

    def fake_iter_api_raw_items(data: Any) -> list[dict[str, Any]]:
        called["data"] = data
        return [{"subject": {"id": "100", "title": "Movie", "url": "https://movie.douban.com/subject/100/"}}]

    monkeypatch.setattr(parser_extract, "iter_api_raw_items", fake_iter_api_raw_items)

    result = parser.parse_hotlist_api_items(
        list_key="hk",
        list_url="https://movie.douban.com/subject_collection/hk/",
        data={"subject_collection_items": []},
        start=0,
    )

    assert [item.subject_id for item in result.items] == ["100"]
    assert called["data"] == {"subject_collection_items": []}
