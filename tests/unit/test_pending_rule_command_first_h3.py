from __future__ import annotations

import asyncio
from types import SimpleNamespace

from tg_bot.app import message_pending_rule_flow as flow


def _make_deps(*, pending, sent, deleted, modules_loaded=None):
    def _load_pending(*, chat_id, user_id):
        return pending

    def _delete_best_effort(*, chat_id, user_id):
        deleted.append((chat_id, user_id))

    async def _send(chat_id, text):
        sent.append((chat_id, text))

    def _modules():
        if modules_loaded is not None:
            modules_loaded.append(True)
        # (normalize_keywords, read_auto_rules, get_subscription, patch_subscription_filters, canonical_list_url)
        return (
            lambda s: [s],
            lambda f: {},
            lambda **k: {"filters": {}},
            lambda **k: None,
            lambda lk: f"url:{lk}",
        )

    async def _render(**kwargs):
        return None

    return flow.PendingRuleFlowDeps(
        load_pending_rule_input=_load_pending,
        delete_pending_rule_input_best_effort=_delete_best_effort,
        pending_rule_modules=_modules,
        tg_send_message=_send,
        hotlist_ui_pages=SimpleNamespace(owner_chat_id=lambda c: c, render_rules_panel_in_message=_render),
        warn=lambda *a, **k: None,
    )


def test_command_is_not_consumed_by_pending_rule_flow() -> None:
    """H3: 存在 pending 时，用户发送 /命令 必须交回命令分发，不被当作规则关键词吞掉。"""
    sent: list = []
    deleted: list = []
    pending = {"list_key": "lk", "field": "kw_white", "message_id": 1, "panel_token": "t"}
    deps = _make_deps(pending=pending, sent=sent, deleted=deleted)

    handled = asyncio.run(
        flow.handle_pending_rule_input(
            text="/hotlist_del foo",
            chat_id=100,
            user_id=7,
            chat_type="private",
            deps=deps,
        )
    )

    # Not handled => dispatcher will route the command normally.
    assert handled is False
    # Must not have applied/written any rule, must not send "已更新规则".
    assert sent == []
    assert deleted == []


def test_plain_text_still_consumed_when_pending_exists() -> None:
    """普通文本仍应被 pending 流程消费（回归保护，不因 H3 误伤正常路径）。"""
    sent: list = []
    deleted: list = []
    # cancel word short-circuits without loading modules, keeping the test light.
    pending = {"list_key": "lk", "field": "kw_white", "message_id": 1, "panel_token": "t"}
    deps = _make_deps(pending=pending, sent=sent, deleted=deleted)

    handled = asyncio.run(
        flow.handle_pending_rule_input(
            text="取消",
            chat_id=100,
            user_id=7,
            chat_type="private",
            deps=deps,
        )
    )

    assert handled is True
    assert deleted == [(100, 7)]
    assert any("已取消输入" in t for _c, t in sent)
