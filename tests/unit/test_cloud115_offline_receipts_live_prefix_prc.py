from __future__ import annotations

from types import ModuleType, SimpleNamespace

from tg_bot.features.cloud115 import offline_receipts
from tg_bot.features.cloud115.flow_types import Cloud115OfflineCommand, Cloud115OfflineState
from tg_bot.features.cloud115.offline_submit_dedup import DedupResult


def test_offline_receipts_dedup_prompt_keyboard_uses_live_dup_prefix(monkeypatch) -> None:
    prefixes = ModuleType("tg_bot.callbacks.prefixes")
    prefixes.CBPrefix = SimpleNamespace(C115_DUP="live-dup:")
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.callbacks.prefixes", prefixes)
    monkeypatch.setattr(offline_receipts, "_offline_title_and_brief", lambda _url: ("Demo", "brief"))
    monkeypatch.setattr(offline_receipts, "_render_magnet_receipt_card", lambda **_kwargs: "card")

    def _copy_link_kb(_url: str, _chat_id: int, _user_id: int, *, extra_rows=None):
        return {"inline_keyboard": list(extra_rows or []) + [[{"text": "copy", "callback_data": "copy:key"}]]}

    monkeypatch.setattr(offline_receipts, "_copy_link_kb", _copy_link_kb)

    command = Cloud115OfflineCommand(chat_id=1, user_id=2, urls=["magnet:?xt=urn:btih:OLD"])
    state = Cloud115OfflineState(label="默认目录")
    state.dedup_result = DedupResult(
        filtered=[],
        skipped=[],
        events=[{"url": command.urls[0], "pre": "prompt", "cnt": 3, "key": "k", "token": "tok"}],
        prompt_infos=[],
        prompt_msgs=[],
    )

    [message] = offline_receipts.build_offline_receipts(command, state)

    first_row = message.reply_markup["inline_keyboard"][0]
    assert first_row[0]["callback_data"] == "live-dup:skip:tok"
    assert first_row[1]["callback_data"] == "live-dup:force:tok"
