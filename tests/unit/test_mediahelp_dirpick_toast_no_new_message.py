from __future__ import annotations

import asyncio

import tg_bot.features.mediahelp.handlers as handlers


def _patch_common(monkeypatch, *, mode: str = "ask") -> dict[str, list]:
    calls: dict[str, list] = {"send": [], "edit_menu": [], "answer": []}

    async def _fake_send(chat_id, text, *, reply_markup=None):
        calls["send"].append((chat_id, text, reply_markup))
        return 999

    async def _fake_answer(cbid, text, *args, **kwargs):
        calls["answer"].append((cbid, text))

    async def _fake_send_lixian_menu(chat_id, user_id, *, edit_message_id=None):
        calls["edit_menu"].append((chat_id, user_id, edit_message_id))

    def _fake_toggle(user_id):
        return mode

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(handlers, "_send_lixian_menu", _fake_send_lixian_menu)
    monkeypatch.setattr(handlers, "toggle_lixian_dir_pick_mode", _fake_toggle)
    return calls


def test_dirpick_toggle_uses_toast_not_new_message(monkeypatch) -> None:
    calls = _patch_common(monkeypatch, mode="ask")

    ctx = handlers._MenuCallbackContext(
        data="tgm:act:dirpick",
        cbid="cb1",
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        message_id=555,
        kind="act",
        act="dirpick",
        arg="",
    )
    asyncio.run(handlers._handle_dirpick_action(ctx))

    # Menu is edited in place (0 new messages), status goes to a toast.
    assert calls["send"] == []
    assert calls["edit_menu"] == [(1001, 2002, 555)]
    assert calls["answer"], "expected a toast answer with the toggle status"
    assert "开启" in calls["answer"][-1][1] or "关闭" in calls["answer"][-1][1]
