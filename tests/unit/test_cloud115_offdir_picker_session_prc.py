from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.cloud115 import offdir_picker
from tg_bot.features.cloud115.flow_types import Cloud115OffdirContext


@pytest.mark.asyncio
async def test_render_offdir_browser_defaults_corrupt_session_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    item = SimpleNamespace(
        data={
            "urls": ["magnet:?xt=urn:btih:abc"],
            "stack": [{"cid": "oops", "name": "根目录"}],
            "name_map": {},
            "offset": "oops",
            "page": "oops",
        }
    )
    fetch_args: dict[str, object] = {}
    sent: dict[str, object] = {}

    monkeypatch.setattr(offdir_picker.SESSION_MANAGER, "get_item", lambda *args, **kwargs: item)
    monkeypatch.setattr(
        offdir_picker,
        "_persistence_module",
        lambda: SimpleNamespace(current_cloud115_cookie=lambda: "cookie"),
    )
    monkeypatch.setattr(offdir_picker, "_offdir_cb_prefix", lambda: "offdir:")
    monkeypatch.setattr(offdir_picker, "cache_visible_folder_names", lambda meta, folders: None)

    async def _fetch_child_folders(*, cookie: str, current_cid: int, offset: int, page: int):
        fetch_args.update({"cookie": cookie, "current_cid": current_cid, "offset": offset, "page": page})
        return [], 0

    async def _send_message(chat_id: int, text: str, reply_markup=None):
        sent.update({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(offdir_picker, "fetch_child_folders", _fetch_child_folders)
    monkeypatch.setattr(
        offdir_picker,
        "_tg_bot_api_module",
        lambda: SimpleNamespace(tg_send_message=_send_message),
    )

    await offdir_picker._render_offdir_browser(1, 2, edit_message_id=None, token="tok")

    assert fetch_args == {"cookie": "cookie", "current_cid": 0, "offset": 0, "page": 20}
    assert sent["chat_id"] == 1


@pytest.mark.asyncio
async def test_render_offdir_browser_defaults_zero_string_page(monkeypatch: pytest.MonkeyPatch) -> None:
    item = SimpleNamespace(
        data={
            "urls": ["magnet:?xt=urn:btih:abc"],
            "stack": [{"cid": 0, "name": "根目录"}],
            "name_map": {},
            "offset": "0",
            "page": "0",
        }
    )
    fetch_args: dict[str, object] = {}
    sent: dict[str, object] = {}

    monkeypatch.setattr(offdir_picker.SESSION_MANAGER, "get_item", lambda *args, **kwargs: item)
    monkeypatch.setattr(
        offdir_picker,
        "_persistence_module",
        lambda: SimpleNamespace(current_cloud115_cookie=lambda: "cookie"),
    )
    monkeypatch.setattr(offdir_picker, "_offdir_cb_prefix", lambda: "offdir:")
    monkeypatch.setattr(offdir_picker, "cache_visible_folder_names", lambda meta, folders: None)

    async def _fetch_child_folders(*, cookie: str, current_cid: int, offset: int, page: int):
        fetch_args.update({"cookie": cookie, "current_cid": current_cid, "offset": offset, "page": page})
        return [], 0

    async def _send_message(chat_id: int, text: str, reply_markup=None):
        sent.update({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(offdir_picker, "fetch_child_folders", _fetch_child_folders)
    monkeypatch.setattr(
        offdir_picker,
        "_tg_bot_api_module",
        lambda: SimpleNamespace(tg_send_message=_send_message),
    )

    await offdir_picker._render_offdir_browser(1, 2, edit_message_id=None, token="tok")

    assert fetch_args == {"cookie": "cookie", "current_cid": 0, "offset": 0, "page": 20}
    assert "第 1 页" in str(sent["text"])


@pytest.mark.asyncio
async def test_render_offdir_browser_returns_owner_message_id_only_after_confirmed_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    item = SimpleNamespace(
        data={
            "urls": ["magnet:?xt=urn:btih:abc"],
            "stack": [{"cid": 0, "name": "根目录"}],
            "name_map": {},
            "offset": 0,
            "page": 20,
        }
    )

    monkeypatch.setattr(offdir_picker.SESSION_MANAGER, "get_item", lambda *args, **kwargs: item)
    monkeypatch.setattr(
        offdir_picker,
        "_persistence_module",
        lambda: SimpleNamespace(current_cloud115_cookie=lambda: "cookie"),
    )
    monkeypatch.setattr(offdir_picker, "_offdir_cb_prefix", lambda: "offdir:")
    monkeypatch.setattr(offdir_picker, "cache_visible_folder_names", lambda meta, folders: None)

    async def _fetch_child_folders(**_kwargs):
        return [], 0

    async def _confirmed_edit(*_args, **_kwargs):
        return True

    monkeypatch.setattr(offdir_picker, "fetch_child_folders", _fetch_child_folders)
    monkeypatch.setattr(
        offdir_picker,
        "_tg_bot_api_module",
        lambda: SimpleNamespace(tg_edit_message_kb=_confirmed_edit),
    )

    owner_mid = await offdir_picker._render_offdir_browser(1, 2, edit_message_id=66, token="tok")

    assert owner_mid == 66


@pytest.mark.asyncio
async def test_offdir_next_defaults_corrupt_session_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    meta = {"offset": "oops", "page": "oops"}
    answered: dict[str, object] = {}
    rendered: dict[str, object] = {}
    ctx = Cloud115OffdirContext(qid="q", data="", chat_id=1, message_id=2, user_id=3)

    async def _answer_callback(qid: str, text: str):
        answered.update({"qid": qid, "text": text})

    async def _render(chat_id: int, user_id: int, *, edit_message_id: int | None, token: str):
        rendered.update({"chat_id": chat_id, "user_id": user_id, "edit_message_id": edit_message_id, "token": token})

    monkeypatch.setattr(offdir_picker, "_tg_bot_api_module", lambda: SimpleNamespace(tg_answer_callback=_answer_callback))
    monkeypatch.setattr(offdir_picker, "_render_offdir_browser", _render)

    handler_config = offdir_picker._resolve_offdir_handler(ctx, token="tok", parts=["next", "tok"], meta=meta, action="next")
    assert handler_config is not None
    _, handler = handler_config

    await handler()

    assert meta["offset"] == 20
    assert answered == {"qid": "q", "text": "翻页"}
    assert rendered == {"chat_id": 1, "user_id": 3, "edit_message_id": 2, "token": "tok"}


@pytest.mark.asyncio
async def test_offdir_pick_defaults_corrupt_stack_cid(monkeypatch: pytest.MonkeyPatch) -> None:
    meta = {"urls": ["magnet:?xt=urn:btih:abc"], "stack": [{"cid": "oops", "name": "根目录"}]}
    answered: dict[str, object] = {}
    popped: dict[str, object] = {}
    submitted: dict[str, object] = {}
    ctx = Cloud115OffdirContext(qid="q", data="", chat_id=1, message_id=2, user_id=3)

    async def _answer_callback(qid: str, text: str):
        answered.update({"qid": qid, "text": text})

    async def _run_submit_result(
        chat_id: int,
        message_id: int,
        text: str,
        urls: list[str],
        *,
        user_id: int,
        wp_path_id_override: int | None,
    ):
        submitted.update(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "urls": urls,
                "user_id": user_id,
                "wp_path_id_override": wp_path_id_override,
            }
        )

    monkeypatch.setattr(offdir_picker, "_tg_bot_api_module", lambda: SimpleNamespace(tg_answer_callback=_answer_callback))
    monkeypatch.setattr(offdir_picker.SESSION_MANAGER, "pop", lambda scope, token: popped.update({"scope": scope, "token": token}))
    monkeypatch.setattr(offdir_picker, "_run_submit_result", _run_submit_result)

    handler_config = offdir_picker._resolve_offdir_handler(ctx, token="tok", parts=["pick", "tok"], meta=meta, action="pick")
    assert handler_config is not None
    _, handler = handler_config

    await handler()

    assert popped == {"scope": offdir_picker.OFFDIR_SCOPE, "token": "tok"}
    assert answered == {"qid": "q", "text": "已选择目录"}
    assert submitted["wp_path_id_override"] is None


@pytest.mark.asyncio
async def test_offdir_open_rejects_non_numeric_cid(monkeypatch: pytest.MonkeyPatch) -> None:
    meta = {"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}}
    answered: dict[str, object] = {}
    rendered: dict[str, object] = {}
    ctx = Cloud115OffdirContext(qid="q", data="", chat_id=1, message_id=2, user_id=3)

    async def _answer_callback(qid: str, text: str):
        answered.update({"qid": qid, "text": text})

    async def _render(chat_id: int, user_id: int, *, edit_message_id: int | None, token: str):
        rendered.update({"chat_id": chat_id, "user_id": user_id, "edit_message_id": edit_message_id, "token": token})

    monkeypatch.setattr(offdir_picker, "_tg_bot_api_module", lambda: SimpleNamespace(tg_answer_callback=_answer_callback))
    monkeypatch.setattr(offdir_picker, "_render_offdir_browser", _render)

    handler_config = offdir_picker._resolve_offdir_handler(ctx, token="tok", parts=["open", "tok", "oops"], meta=meta, action="open")
    assert handler_config is not None
    _, handler = handler_config

    await handler()

    assert answered == {"qid": "q", "text": "无效目录"}
    assert meta["stack"] == [{"cid": 0, "name": "根目录"}]
    assert rendered == {}
