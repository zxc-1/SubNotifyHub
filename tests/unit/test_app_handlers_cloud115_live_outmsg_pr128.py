from __future__ import annotations

import asyncio
from types import SimpleNamespace

from tests.unit.test_app_handlers_cloud115_live_storage_pr107 import (
    MODULE_PATH,
    _load_handlers_cloud115_with_fake_modules,
)


def test_handlers_cloud115_timeout_messages_follow_live_outmsg_module(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    edited: list[str] = []

    class _OutMessageV2:
        @staticmethod
        def plain(text: str):
            return SimpleNamespace(text=f"v2::{text}", reply_markup=None)

    async def _raise_timeout(*args, **kwargs):
        raise asyncio.TimeoutError()

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 55

    async def _fake_edit_message(chat_id: int, message_id: int, text: str):
        edited.append(text)

    modules["tg_bot.common.outmsg"].TgOutMessage = _OutMessageV2
    modules["tg_bot.features.cloud115"].handle_cloud115_offline = _raise_timeout
    handlers_module.tg_send_message_ret = _fake_send_message_ret
    handlers_module.tg_edit_message = _fake_edit_message

    asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
        )
    )

    assert edited[-1].startswith("v2::❌ 提交离线任务超时")


def test_handlers_cloud115_source_does_not_keep_static_outmsg_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ..common.outmsg import TgOutMessage" not in source
