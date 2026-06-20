from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI


def test_shutdown_clears_tg_bot_api_binding_with_expected_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    from bootstrap.lifecycle_hooks import shutdown_hooks
    from ports import tg_bot_api

    monkeypatch.setattr(tg_bot_api, "_API", None)

    old_api = SimpleNamespace(name="old")
    new_api = SimpleNamespace(name="new")

    hook = next(hook for hook in shutdown_hooks() if hook.name == "telegram_api: clear")

    tg_bot_api.set_tg_bot_api(old_api)
    asyncio.run(hook.fn(FastAPI(), SimpleNamespace(tg_bot_api=old_api)))

    with pytest.raises(RuntimeError):
        tg_bot_api.get_tg_bot_api()

    tg_bot_api.set_tg_bot_api(new_api)
    asyncio.run(hook.fn(FastAPI(), SimpleNamespace(tg_bot_api=old_api)))

    assert tg_bot_api.get_tg_bot_api() is new_api
