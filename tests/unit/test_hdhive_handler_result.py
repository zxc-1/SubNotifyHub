from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.hdhive import handlers


async def _noop_async(*_args, **_kwargs) -> None:
    return None


def _patch_handler_modules(monkeypatch) -> None:
    monkeypatch.setattr(handlers, "_service_module", lambda: SimpleNamespace(fetch_main_page=lambda _url: None))
    monkeypatch.setattr(handlers, "_views_module", lambda: SimpleNamespace(build_main_menu=lambda *_args: ("menu", None)))


@pytest.mark.asyncio
async def test_handle_hdhive_link_returns_false_when_credentials_are_missing(monkeypatch) -> None:
    _patch_handler_modules(monkeypatch)
    monkeypatch.setattr(handlers, "have_credentials", lambda: False)
    monkeypatch.setattr(handlers, "_send_hdhive_config_missing", _noop_async)

    handled = await handlers.handle_hdhive_link(
        chat_id=1,
        user_id=2,
        chat_type="private",
        url="https://hdhive.com/tv/271016",
    )

    assert handled is False


@pytest.mark.asyncio
async def test_handle_hdhive_link_returns_false_when_page_fetch_fails(monkeypatch) -> None:
    _patch_handler_modules(monkeypatch)
    monkeypatch.setattr(handlers, "have_credentials", lambda: True)
    monkeypatch.setattr(handlers, "_ensure_hdhive_progress_message", lambda *_args, **_kwargs: _return_value(55))
    monkeypatch.setattr(handlers, "_fetch_hdhive_page", lambda *_args, **_kwargs: _return_value(RuntimeError("boom")))
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _noop_async)

    handled = await handlers.handle_hdhive_link(
        chat_id=1,
        user_id=2,
        chat_type="private",
        url="https://hdhive.com/tv/271016",
    )

    assert handled is False


@pytest.mark.asyncio
async def test_handle_hdhive_link_returns_false_when_resources_are_empty(monkeypatch) -> None:
    _patch_handler_modules(monkeypatch)
    monkeypatch.setattr(handlers, "have_credentials", lambda: True)
    monkeypatch.setattr(handlers, "_ensure_hdhive_progress_message", lambda *_args, **_kwargs: _return_value(55))
    monkeypatch.setattr(handlers, "_fetch_hdhive_page", lambda *_args, **_kwargs: _return_value(({"115": []}, {})))
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _noop_async)

    handled = await handlers.handle_hdhive_link(
        chat_id=1,
        user_id=2,
        chat_type="private",
        url="https://hdhive.com/tv/271016",
    )

    assert handled is False


@pytest.mark.asyncio
async def test_handle_hdhive_link_returns_true_after_rendering_resource_menu(monkeypatch) -> None:
    _patch_handler_modules(monkeypatch)
    rendered: list[dict[str, object]] = []

    async def _render(*_args, **kwargs) -> None:
        rendered.append(dict(kwargs))

    monkeypatch.setattr(handlers, "have_credentials", lambda: True)
    monkeypatch.setattr(handlers, "_ensure_hdhive_progress_message", lambda *_args, **_kwargs: _return_value(55))
    monkeypatch.setattr(
        handlers,
        "_fetch_hdhive_page",
        lambda *_args, **_kwargs: _return_value(({"115": [{"slug": "demo"}]}, {"name": "Demo"})),
    )
    monkeypatch.setattr(handlers, "_create_hdhive_session", lambda **_kwargs: "token-1")
    monkeypatch.setattr(handlers, "_render_hdhive_main_menu", _render)

    handled = await handlers.handle_hdhive_link(
        chat_id=1,
        user_id=2,
        chat_type="private",
        url="https://hdhive.com/tv/271016",
    )

    assert handled is True
    assert rendered and rendered[0]["token"] == "token-1"


async def _return_value(value):
    return value
