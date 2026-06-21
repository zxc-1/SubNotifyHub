from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.cloud115 import dir_browser
from tg_bot.features.cloud115.flow_types import Cloud115DirCallbackContext


@pytest.mark.asyncio
async def test_render_dir_browser_defaults_corrupt_session_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    item = SimpleNamespace(
        data={
            "stack": [{"cid": "oops", "name": "根目录"}],
            "name_map": {},
            "offset": "oops",
            "page": "oops",
        }
    )
    fetch_args: dict[str, object] = {}
    edited: dict[str, object] = {}

    monkeypatch.setattr(dir_browser.SESSION_MANAGER, "get_item", lambda *args, **kwargs: item)
    monkeypatch.setattr(
        dir_browser,
        "_persistence_module",
        lambda: SimpleNamespace(current_cloud115_cookie=lambda: "cookie", _current_dir_label=lambda: "默认目录"),
    )
    monkeypatch.setattr(dir_browser, "_dir_cb_prefix", lambda: "dir:")
    monkeypatch.setattr(dir_browser, "cache_visible_folder_names", lambda meta, folders: None)

    async def _fetch_child_folders(*, cookie: str, current_cid: int, offset: int, page: int):
        fetch_args.update({"cookie": cookie, "current_cid": current_cid, "offset": offset, "page": page})
        return [], 0

    async def _edit_message_kb(chat_id: int, message_id: int, text: str, reply_markup=None):
        edited.update({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(dir_browser, "fetch_child_folders", _fetch_child_folders)
    monkeypatch.setattr(
        dir_browser,
        "_tg_bot_api_module",
        lambda: SimpleNamespace(tg_edit_message_kb=_edit_message_kb),
    )

    await dir_browser._render_dir_browser(1, 2, 3, "tok")

    assert fetch_args == {"cookie": "cookie", "current_cid": 0, "offset": 0, "page": 20}
    assert edited["chat_id"] == 1


@pytest.mark.asyncio
async def test_render_dir_browser_defaults_zero_string_page(monkeypatch: pytest.MonkeyPatch) -> None:
    item = SimpleNamespace(
        data={
            "stack": [{"cid": 0, "name": "根目录"}],
            "name_map": {},
            "offset": "0",
            "page": "0",
        }
    )
    fetch_args: dict[str, object] = {}
    edited: dict[str, object] = {}

    monkeypatch.setattr(dir_browser.SESSION_MANAGER, "get_item", lambda *args, **kwargs: item)
    monkeypatch.setattr(
        dir_browser,
        "_persistence_module",
        lambda: SimpleNamespace(current_cloud115_cookie=lambda: "cookie", _current_dir_label=lambda: "默认目录"),
    )
    monkeypatch.setattr(dir_browser, "_dir_cb_prefix", lambda: "dir:")
    monkeypatch.setattr(dir_browser, "cache_visible_folder_names", lambda meta, folders: None)

    async def _fetch_child_folders(*, cookie: str, current_cid: int, offset: int, page: int):
        fetch_args.update({"cookie": cookie, "current_cid": current_cid, "offset": offset, "page": page})
        return [], 0

    async def _edit_message_kb(chat_id: int, message_id: int, text: str, reply_markup=None):
        edited.update({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(dir_browser, "fetch_child_folders", _fetch_child_folders)
    monkeypatch.setattr(
        dir_browser,
        "_tg_bot_api_module",
        lambda: SimpleNamespace(tg_edit_message_kb=_edit_message_kb),
    )

    await dir_browser._render_dir_browser(1, 2, 3, "tok")

    assert fetch_args == {"cookie": "cookie", "current_cid": 0, "offset": 0, "page": 20}
    assert "第 1 页" in str(edited["text"])


@pytest.mark.asyncio
async def test_handle_dir_page_defaults_corrupt_session_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    meta = {"offset": "oops", "page": "oops"}
    rendered: dict[str, object] = {}
    ctx = Cloud115DirCallbackContext(qid="q", data="", chat_id=1, message_id=2, user_id=3)

    async def _render(chat_id: int, user_id: int, message_id: int, token: str):
        rendered.update({"chat_id": chat_id, "user_id": user_id, "message_id": message_id, "token": token})

    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render)

    await dir_browser._handle_dir_page(ctx, "tok", meta, "next")

    assert meta["offset"] == 20
    assert rendered == {"chat_id": 1, "user_id": 3, "message_id": 2, "token": "tok"}


@pytest.mark.asyncio
async def test_handle_dir_pick_defaults_corrupt_stack_cid(monkeypatch: pytest.MonkeyPatch) -> None:
    meta = {"stack": [{"cid": "oops", "name": "根目录"}]}
    answered: dict[str, object] = {}
    rendered: dict[str, object] = {}
    persisted: dict[str, object] = {}
    ctx = Cloud115DirCallbackContext(qid="q", data="", chat_id=1, message_id=2, user_id=3)

    async def _persist_cloud115_dir_async(cid: str, *, dir_name: str):
        persisted.update({"cid": cid, "dir_name": dir_name})
        return True

    async def _answer_callback(qid: str, text: str):
        answered.update({"qid": qid, "text": text})

    async def _render(chat_id: int, user_id: int, message_id: int, token: str):
        rendered.update({"chat_id": chat_id, "user_id": user_id, "message_id": message_id, "token": token})

    monkeypatch.setattr(
        dir_browser,
        "_persistence_module",
        lambda: SimpleNamespace(persist_cloud115_dir_async=_persist_cloud115_dir_async),
    )
    monkeypatch.setattr(dir_browser, "_tg_bot_api_module", lambda: SimpleNamespace(tg_answer_callback=_answer_callback))
    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render)

    await dir_browser._handle_dir_pick(ctx, "tok", meta)

    assert persisted == {"cid": "0", "dir_name": "根目录"}
    assert answered == {"qid": "q", "text": "已保存"}
    assert rendered == {"chat_id": 1, "user_id": 3, "message_id": 2, "token": "tok"}


@pytest.mark.asyncio
async def test_handle_dir_open_rejects_non_numeric_cid(monkeypatch: pytest.MonkeyPatch) -> None:
    meta = {"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}}
    answered: dict[str, object] = {}
    rendered: dict[str, object] = {}
    ctx = Cloud115DirCallbackContext(qid="q", data="", chat_id=1, message_id=2, user_id=3)

    async def _answer_callback(qid: str, text: str):
        answered.update({"qid": qid, "text": text})

    async def _render(chat_id: int, user_id: int, message_id: int, token: str):
        rendered.update({"chat_id": chat_id, "user_id": user_id, "message_id": message_id, "token": token})

    monkeypatch.setattr(dir_browser, "_tg_bot_api_module", lambda: SimpleNamespace(tg_answer_callback=_answer_callback))
    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render)

    await dir_browser._handle_dir_open(ctx, "tok", meta, "tok:oops")

    assert answered == {"qid": "q", "text": "无效目录"}
    assert meta["stack"] == [{"cid": 0, "name": "根目录"}]
    assert rendered == {}
