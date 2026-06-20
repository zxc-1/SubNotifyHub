from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from tg_bot.features.http_other import http_other_usecase as usecase


def test_http_other_share_callback_repeat_click_same_token_does_not_rerun_handle_share_link(monkeypatch) -> None:
    meta: dict[str, Any] = {
        "share_urls": ["https://115.com/s/demo"],
        "tmdb_id": 1001,
        "season": 1,
        "urls": [],
        "groups": [],
        "sel": set(),
    }
    answers: list[str] = []
    tasks: list[Any] = []
    handle_share_link_calls: list[tuple[Any, ...]] = []
    sent_messages: list[tuple[int, str]] = []

    async def _require_callback(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return meta

    async def _answer_callback(_cbid: str, text: str, *_args: Any, **_kwargs: Any) -> None:
        answers.append(text)

    async def _handle_share_link(*args: Any, **_kwargs: Any) -> SimpleNamespace:
        handle_share_link_calls.append(args)
        return SimpleNamespace(text="ok", reply_markup=None)

    async def _send_message_ret(chat_id: int, text: str, **_kwargs: Any) -> None:
        sent_messages.append((chat_id, text))

    def _create_task_logged(coro: Any, **_kwargs: Any) -> None:
        tasks.append(coro)

    monkeypatch.setattr(usecase, "SESSION_MANAGER", SimpleNamespace(require_callback=_require_callback))
    monkeypatch.setattr(usecase, "tg_answer_callback", _answer_callback)
    monkeypatch.setattr(usecase, "handle_share_link", _handle_share_link)
    monkeypatch.setattr(usecase, "tg_send_message_ret", _send_message_ret)
    monkeypatch.setattr(usecase, "create_task_logged", _create_task_logged)

    callback = {
        "data": f"{usecase._http_other_cb_prefix()}share:tok",
        "id": "cb-1",
        "message": {"chat": {"id": 11}, "message_id": 22},
        "from": {"id": 33},
    }

    async def _run_twice() -> None:
        await usecase.process_http_other_callback(callback)
        await tasks.pop(0)
        await usecase.process_http_other_callback({**callback, "id": "cb-2"})
        while tasks:
            await tasks.pop(0)

    asyncio.run(_run_twice())

    assert len(handle_share_link_calls) == 1
    assert sent_messages == [(11, "ok")]
    assert tasks == []
    assert answers[-1] == "已处理，无需重复点击"


def test_http_other_share_callback_retry_skips_urls_already_delegated_before_batch_failure(monkeypatch) -> None:
    meta: dict[str, Any] = {
        "share_urls": ["https://115.com/s/one", "https://115.com/s/two"],
        "tmdb_id": 1001,
        "season": 1,
        "urls": [],
        "groups": [],
        "sel": set(),
    }
    tasks: list[Any] = []
    handle_share_link_urls: list[str] = []
    sent_messages: list[tuple[int, str]] = []
    second_url_failures_left = 1

    async def _require_callback(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return meta

    async def _answer_callback(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _handle_share_link(_chat_id: int, _tmdb_id: int, share_url: str, **_kwargs: Any) -> SimpleNamespace:
        nonlocal second_url_failures_left
        handle_share_link_urls.append(share_url)
        if share_url.endswith("/two") and second_url_failures_left > 0:
            second_url_failures_left -= 1
            raise RuntimeError("second url failed once")
        return SimpleNamespace(text=f"ok:{share_url.rsplit('/', 1)[-1]}", reply_markup=None)

    async def _send_message_ret(chat_id: int, text: str, **_kwargs: Any) -> None:
        sent_messages.append((chat_id, text))

    def _create_task_logged(coro: Any, **_kwargs: Any) -> None:
        tasks.append(coro)

    monkeypatch.setattr(usecase, "SESSION_MANAGER", SimpleNamespace(require_callback=_require_callback))
    monkeypatch.setattr(usecase, "tg_answer_callback", _answer_callback)
    monkeypatch.setattr(usecase, "handle_share_link", _handle_share_link)
    monkeypatch.setattr(usecase, "tg_send_message_ret", _send_message_ret)
    monkeypatch.setattr(usecase, "create_task_logged", _create_task_logged)

    callback = {
        "data": f"{usecase._http_other_cb_prefix()}share:tok",
        "id": "cb-1",
        "message": {"chat": {"id": 11}, "message_id": 22},
        "from": {"id": 33},
    }

    async def _run_failed_then_retry() -> None:
        await usecase.process_http_other_callback(callback)
        await tasks.pop(0)
        await usecase.process_http_other_callback({**callback, "id": "cb-2"})
        await tasks.pop(0)

    asyncio.run(_run_failed_then_retry())

    assert handle_share_link_urls == [
        "https://115.com/s/one",
        "https://115.com/s/two",
        "https://115.com/s/two",
    ]
    assert sent_messages == [(11, "ok:one"), (11, "ok:two")]
    assert meta[usecase._H_SHARE_DONE_KEY] is True
