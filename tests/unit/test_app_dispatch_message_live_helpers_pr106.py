from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import tg_bot.app.dispatch_message as message_module
import tg_bot.app.message_pending_rule_flow as pending_rule_flow

MODULE_PATH = Path(message_module.__file__)


def test_dispatch_message_helper_wrappers_follow_owner_names(monkeypatch) -> None:
    sent: list[tuple[int, str]] = []
    seen: list[tuple[str, object]] = []

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_module, "normalize_allowed_user_ids", lambda _raw: {77})
    monkeypatch.setattr(message_module, "tg_audit_max_len", lambda: 17)
    monkeypatch.setattr(message_module, "tg_audit_trim", lambda text, max_len: f"trim:{max_len}:{text}")
    monkeypatch.setattr(message_module, "emit_message_audit_logs", lambda **kwargs: seen.append(("audit", kwargs["text"])))
    monkeypatch.setattr(message_module, "enrich_message_text", lambda **kwargs: f"enriched::{kwargs['text']}")
    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)

    allowed = asyncio.run(
        message_module.authorize_message_user(
            chat_id=10,
            user_id=77,
            chat_type="private",
            settings=SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77"),
        )
    )
    denied = asyncio.run(
        message_module.authorize_message_user(
            chat_id=10,
            user_id=88,
            chat_type="private",
            settings=SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77"),
        )
    )

    assert allowed is True
    assert denied is False
    assert sent == [
        (
            10,
            "🚫 未授权，无法使用机器人入站功能。\n"
            "你的 TG user_id：88\n"
            "请在 UI 管理页 -> Telegram Bot -> 填入 TG_BOT_ALLOWED_USER_IDS 并保存。\n"
            "如需启用/禁用入站，可在 UI 切换 TG_BOT_INBOUND_ENABLED。\n"
            "（1 小时内不再重复提示）",
        )
    ]
    assert message_module.tg_audit_max_len() == 17
    assert message_module.tg_audit_trim("hello", 17) == "trim:17:hello"

    sent.clear()
    disabled = asyncio.run(
        message_module.authorize_message_user(
            chat_id=10,
            user_id=77,
            chat_type="private",
            settings=SimpleNamespace(TG_BOT_INBOUND_ENABLED="false", TG_BOT_ALLOWED_USER_IDS="77"),
        )
    )
    assert disabled is False

    payload_calls: list[str] = []
    monkeypatch.setattr(message_module, "authorize_message_user", lambda **_kwargs: _async_return(True))
    monkeypatch.setattr(message_module, "_handle_document_message", lambda **_kwargs: _async_return(False))
    monkeypatch.setattr(message_module, "_handle_pending_rule_input", lambda **_kwargs: _async_return(False))
    monkeypatch.setattr(message_module, "dispatch_message_payload", lambda **kwargs: _async_record(payload_calls, kwargs["text"]))

    asyncio.run(
        message_module.process_message_update(
            update={
                "update_id": 9,
                "message": {
                    "message_id": 3,
                    "chat": {"id": 123, "type": "private"},
                    "from": {"id": 77},
                    "text": "hello",
                },
            },
            ctx=SimpleNamespace(update_id="9", settings=SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77")),
        )
    )

    assert seen == [("audit", "enriched::hello")]
    assert payload_calls == ["enriched::hello"]


def test_unauthorized_private_reply_never_reveals_allowlist(monkeypatch) -> None:
    # 任何陌生人私聊机器人都会收到这条提示，白名单里的 user_id 不能出现在回复里。
    sent: list[tuple[int, str]] = []

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)

    # 同一个 user_id 一小时内只提示一次，两种白名单各用一个陌生人。
    for raw_allowlist, stranger in (("5550001,5550002", 9990003), ("", 9990004)):
        sent.clear()
        denied = asyncio.run(
            message_module.authorize_message_user(
                chat_id=42,
                user_id=stranger,
                chat_type="private",
                settings=SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS=raw_allowlist),
            )
        )

        assert denied is False
        assert len(sent) == 1
        chat_id, reply = sent[0]
        assert chat_id == 42
        assert f"你的 TG user_id：{stranger}" in reply
        assert "TG_BOT_ALLOWED_USER_IDS" in reply
        assert "5550001" not in reply
        assert "5550002" not in reply
        assert "当前允许的用户" not in reply


def test_dispatch_message_source_uses_plain_helper_contract() -> None:
    source = Path(message_module.__file__).read_text(encoding="utf-8")

    assert "dispatch_message_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "parser_module" not in source


def test_pending_rule_flow_source_owns_nested_rule_helpers() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    owner_source = Path(pending_rule_flow.__file__).read_text(encoding="utf-8")

    assert "def _parse_year_range(" not in source
    assert "def _append_list(" not in source
    assert "def _parse_pending_rule_year_range(" not in source
    assert "def _append_pending_rule_list(" not in source
    assert "def parse_pending_rule_year_range(" in owner_source
    assert "def append_pending_rule_list(" in owner_source


def test_pending_rule_flow_parse_year_range_supports_limits() -> None:
    assert pending_rule_flow.parse_pending_rule_year_range("不限") == (None, None)
    assert pending_rule_flow.parse_pending_rule_year_range(">= 2020") == (2020, None)
    assert pending_rule_flow.parse_pending_rule_year_range("<=2024") == (None, 2024)
    assert pending_rule_flow.parse_pending_rule_year_range("2020-2024") == (2020, 2024)
    assert pending_rule_flow.parse_pending_rule_year_range("2021") == (2021, 2021)
    assert pending_rule_flow.parse_pending_rule_year_range("abc") is None


def test_pending_rule_flow_append_list_deduplicates_and_prunes() -> None:
    rules = {"kw_white": ["Drama", " "]}
    pending_rule_flow.append_pending_rule_list(rules, key="kw_white", items=["drama", " Action ", ""])
    assert rules["kw_white"] == ["Drama", "Action"]

    empty_rules = {"kw_white": [" ", ""]}
    pending_rule_flow.append_pending_rule_list(empty_rules, key="kw_white", items=[])
    assert "kw_white" not in empty_rules


async def _async_return(value):
    return value


async def _async_record(bucket: list[str], value: str):
    bucket.append(value)
    return None
