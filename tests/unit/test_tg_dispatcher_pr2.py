from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest


def test_process_update_inner_delegates_callback_path(monkeypatch) -> None:
    from tg_bot.app import dispatcher as dispatcher_mod

    seen: list[tuple[str, object]] = []

    async def _fake_callback(**kwargs):
        seen.append(("callback", kwargs.get("update")))

    async def _fake_message(**kwargs):
        seen.append(("message", kwargs.get("update")))

    monkeypatch.setattr(dispatcher_mod, "process_callback_update", _fake_callback)
    monkeypatch.setattr(dispatcher_mod, "process_message_update", _fake_message)

    update = {"update_id": 1, "callback_query": {"id": "cb1", "message": {"chat": {"id": 123}}}}
    asyncio.run(dispatcher_mod._process_update_inner(update=update, _log_pfx="", update_id="1", trace_id="trace-1"))

    assert seen == [("callback", update)]


def test_process_update_inner_delegates_message_path(monkeypatch) -> None:
    from tg_bot.app import dispatcher as dispatcher_mod

    seen: list[tuple[str, object]] = []

    async def _fake_callback(**kwargs):
        seen.append(("callback", kwargs.get("update")))

    async def _fake_message(**kwargs):
        seen.append(("message", kwargs.get("update")))

    monkeypatch.setattr(dispatcher_mod, "process_callback_update", _fake_callback)
    monkeypatch.setattr(dispatcher_mod, "process_message_update", _fake_message)

    update = {"update_id": 2, "message": {"message_id": 10, "chat": {"id": 123}, "from": {"id": 456}, "text": "/help"}}
    asyncio.run(dispatcher_mod._process_update_inner(update=update, _log_pfx="", update_id="2", trace_id="trace-2"))

    assert seen == [("message", update)]


def test_build_update_context_ignores_malformed_chat_and_user_ids() -> None:
    from tg_bot.app import dispatcher as dispatcher_mod

    ctx = dispatcher_mod._build_update_context(
        update={
            "update_id": 3,
            "message": {
                "message_id": 10,
                "chat": {"id": "oops", "type": "private"},
                "from": {"id": object()},
                "text": "/help",
            },
        },
        update_id="3",
    )

    assert ctx.chat_id is None
    assert ctx.user_id is None
    assert ctx.chat_type == "private"


def test_normalize_message_or_edited_message_only_accepts_command_edits() -> None:
    from tg_bot.app.dispatch_message import normalize_message_or_edited_message

    normal = {"message": {"message_id": 1, "text": "hello"}}
    assert normalize_message_or_edited_message(normal) == normal["message"]

    edited_plain = {"edited_message": {"message_id": 2, "text": "hello"}}
    assert normalize_message_or_edited_message(edited_plain) is None

    edited_cmd = {"edited_message": {"message_id": 3, "text": "/help"}}
    assert normalize_message_or_edited_message(edited_cmd) == edited_cmd["edited_message"]


def test_enrich_message_text_merges_text_links_before_button_urls() -> None:
    from tg_bot.app.dispatch_text_enrichment import enrich_message_text

    msg = {
        "text": "看这里",
        "entities": [
            {"type": "text_link", "url": "https://entity.example/1"},
            {"type": "bold"},
            {"type": "text_link", "url": "https://entity.example/2"},
        ],
        "reply_markup": {
            "inline_keyboard": [
                [{"text": "A", "url": "https://button.example/a"}],
                [{"text": "B", "url": "https://button.example/b"}],
            ]
        },
    }

    enriched = enrich_message_text(msg=msg, text="看这里")
    assert enriched == "看这里 https://entity.example/1 https://entity.example/2 https://button.example/a https://button.example/b"


def test_resolve_callback_route_returns_matched_route_name() -> None:
    from tg_bot.app.dispatch_callback import resolve_callback_route
    from tg_bot.common.callback_router import prefix_route

    async def _noop(_cb, **_kwargs):
        return None

    routes = [
        prefix_route("job:", _noop, name="job"),
        prefix_route("dbl:", _noop, name="hotlist"),
    ]

    matched = resolve_callback_route(data="dbl:sub:1", routes=routes)
    assert matched == "hotlist"
    assert resolve_callback_route(data="unknown:1", routes=routes) is None


@pytest.mark.parametrize(
    ("data", "cb_meta", "matched_route", "expected"),
    [
        ("tgm:go:lixian", {"cb_prefix": "tgm:"}, None, "打开离线下载"),
        ("tgm:go:unknown:extra", {"cb_prefix": "tgm:"}, None, "菜单操作"),
        ("tgp:anything", {"cb_prefix": "tgp:"}, None, "选择项"),
        ("acc:bind", {"cb_prefix": "acc:"}, None, "账号操作"),
        ("115dir:1", {"cb_prefix": "115dir:"}, None, "选择 115 目录"),
        ("115qrs:1", {"cb_prefix": "115qrs:"}, None, "115 扫码登录"),
        ("115dup:1", {"cb_prefix": "115dup:"}, None, "115 去重操作"),
        ("dbl:sub:1", {"cb_prefix": "dbl:"}, None, "热榜订阅操作"),
        ("unknown:1", {"cb_prefix": "unknown:"}, "offline_submit", "离线下载操作"),
        ("unknown:1", {"cb_prefix": "unknown:"}, "share_link_bind", "分享链接操作"),
        ("unknown:1", {"cb_prefix": "unknown:"}, "account_settings", "账号操作"),
        ("unknown:1", {"cb_prefix": "unknown:"}, "config_panel", "设置操作"),
        ("unknown:1", {"cb_prefix": "unknown:"}, "dir_choose_once", "选择目录"),
        ("unknown:1", {"cb_prefix": "unknown:"}, None, "按钮操作"),
    ],
)
def test_tg_semantic_action_from_callback_keeps_existing_labels(
    data: str,
    cb_meta: dict[str, str],
    matched_route: str | None,
    expected: str,
) -> None:
    from tg_bot.app.dispatcher import _tg_semantic_action_from_callback

    assert (
        _tg_semantic_action_from_callback(
            data=data,
            cb_meta=cb_meta,
            matched_route=matched_route,
        )
        == expected
    )


def test_process_callback_update_gracefully_answers_inline_callback_without_message(monkeypatch) -> None:
    import ports.tg_bot_api as tg_api_mod
    from tg_bot.app.dispatch_callback import process_callback_update
    from tg_bot.common.context import UpdateContext

    answered: list[tuple[str, str]] = []

    async def _fake_answer(callback_query_id: str, text: str) -> None:
        answered.append((callback_query_id, text))

    monkeypatch.setattr(tg_api_mod, "tg_answer_callback", _fake_answer)

    update = {"update_id": 10, "callback_query": {"id": "cb-inline", "inline_message_id": "inline-1"}}
    asyncio.run(
        process_callback_update(
            update=update,
            ctx=UpdateContext(update_id="10", settings=SimpleNamespace()),
            get_cb_routes=lambda: [],
        )
    )

    assert answered == [("cb-inline", "暂不支持 inline 回调")]


def test_process_callback_update_answers_unauthorized_callback(monkeypatch) -> None:
    import ports.tg_bot_api as tg_api_mod
    import tg_bot.app.dispatch_callback as callback_mod
    from tg_bot.common.context import UpdateContext

    answered: list[tuple[str, str]] = []

    async def _fake_answer(callback_query_id: str, text: str) -> None:
        answered.append((callback_query_id, text))

    monkeypatch.setattr(tg_api_mod, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callback_mod, "authorize_callback_user", lambda **_kwargs: (False, set()))

    update = {
        "update_id": 11,
        "callback_query": {
            "id": "cb-unauth",
            "data": "job:1",
            "message": {"message_id": 2, "chat": {"id": 321, "type": "private"}},
            "from": {"id": 123},
        },
    }
    asyncio.run(
        callback_mod.process_callback_update(
            update=update,
            ctx=UpdateContext(update_id="11", settings=SimpleNamespace()),
            get_cb_routes=lambda: [],
        )
    )

    assert answered == [("cb-unauth", "未授权或入站已关闭")]


def test_process_callback_update_answers_malformed_callback_ids(monkeypatch) -> None:
    import ports.tg_bot_api as tg_api_mod
    import tg_bot.app.dispatch_callback as callback_mod
    from tg_bot.common.context import UpdateContext

    answered: list[tuple[str, str]] = []
    seen_auth: list[dict[str, object]] = []

    async def _fake_answer(callback_query_id: str, text: str) -> None:
        answered.append((callback_query_id, text))

    def _fake_authorize(**kwargs):  # type: ignore[no-untyped-def]
        seen_auth.append(dict(kwargs))
        return False, set()

    monkeypatch.setattr(tg_api_mod, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callback_mod, "authorize_callback_user", _fake_authorize)

    update = {
        "update_id": 12,
        "callback_query": {
            "id": "cb-bad-ids",
            "data": "job:1",
            "message": {"message_id": 2, "chat": {"id": "oops", "type": "private"}},
            "from": {"id": object()},
        },
    }
    asyncio.run(
        callback_mod.process_callback_update(
            update=update,
            ctx=UpdateContext(update_id="12", settings=SimpleNamespace()),
            get_cb_routes=lambda: [],
        )
    )

    assert answered == [("cb-bad-ids", "未授权或入站已关闭")]
    assert seen_auth == [{"user_id": 0, "chat_type": "private", "chat_id": 0}]


def test_process_callback_update_answers_unknown_callback_for_authorized_user(monkeypatch) -> None:
    import ports.tg_bot_api as tg_api_mod
    import tg_bot.app.dispatch_callback as callback_mod
    from tg_bot.common.context import UpdateContext

    answered: list[tuple[str, str]] = []

    async def _fake_answer(callback_query_id: str, text: str) -> None:
        answered.append((callback_query_id, text))

    monkeypatch.setattr(tg_api_mod, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callback_mod, "authorize_callback_user", lambda **_kwargs: (True, {123}))

    update = {
        "update_id": 20,
        "callback_query": {
            "id": "qid-unknown",
            "data": "unknown:xxx",
            "from": {"id": 123},
            "message": {"chat": {"id": 456, "type": "private"}},
        },
    }
    asyncio.run(
        callback_mod.process_callback_update(
            update=update,
            ctx=UpdateContext(update_id="20", settings=SimpleNamespace()),
            get_cb_routes=lambda: [],
        )
    )

    assert answered == [("qid-unknown", "未知操作")]


def test_process_message_update_replies_with_unauthorized_tip(monkeypatch) -> None:
    import tg_bot.app.dispatch_message as message_mod
    from tg_bot.common.context import UpdateContext

    sent: list[tuple[int, str]] = []

    async def _fake_send(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_mod, "tg_send_message", _fake_send)

    update = {
        "update_id": 12,
        "message": {
            "message_id": 3,
            "chat": {"id": 789, "type": "private"},
            "from": {"id": 123},
            "text": "hello",
        },
    }
    settings = SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="999")

    asyncio.run(message_mod.process_message_update(update=update, ctx=UpdateContext(update_id="12", settings=settings)))

    assert sent
    assert sent[0][0] == 789
    assert "🚫 未授权" in sent[0][1]


def test_process_message_update_ignores_malformed_chat_and_user_ids(monkeypatch) -> None:
    import tg_bot.app.dispatch_message as message_mod
    from tg_bot.common.context import UpdateContext

    calls: list[str] = []

    async def _fake_authorize(**_kwargs) -> bool:
        calls.append("auth")
        return True

    async def _fake_dispatch(**_kwargs) -> None:
        calls.append("dispatch")

    monkeypatch.setattr(message_mod, "authorize_message_user", _fake_authorize)
    monkeypatch.setattr(message_mod, "dispatch_message_payload", _fake_dispatch)

    asyncio.run(
        message_mod.process_message_update(
            update={
                "message": {
                    "message_id": 3,
                    "chat": {"id": "oops", "type": "private"},
                    "from": {"id": object()},
                    "text": "/help",
                }
            },
            ctx=UpdateContext(update_id="13", settings=SimpleNamespace()),
        )
    )

    assert calls == []
