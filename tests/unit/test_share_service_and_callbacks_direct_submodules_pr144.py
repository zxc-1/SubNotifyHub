from __future__ import annotations

import asyncio
from types import ModuleType

import pytest

from tg_bot.features import share as share_pkg
from tg_bot.features.share import callback_compat, service


def test_share_service_uses_direct_share_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    stale_share_signatures = ModuleType("stale_share_signatures")
    stale_share_usecase = ModuleType("stale_share_usecase")
    live_share_signatures = ModuleType("tg_bot.features.share.share_signatures")
    live_share_usecase = ModuleType("tg_bot.features.share.share_usecase")

    stale_share_signatures.compute_share_file_sig_v2 = lambda *_args, **_kwargs: seen.append("stale-signatures") or "stale"

    async def _stale_handle_share_link(*_args, **_kwargs):
        seen.append("stale-usecase")
        return "stale"

    stale_share_usecase.handle_share_link = _stale_handle_share_link

    live_share_signatures.compute_share_file_sig_v2 = lambda *_args, **_kwargs: seen.append("live-signatures") or "live"

    async def _live_handle_share_link(*args, **kwargs):
        seen.append("live-usecase")
        return {"args": args, "kwargs": kwargs}

    live_share_usecase.handle_share_link = _live_handle_share_link

    monkeypatch.setattr(share_pkg, "share_signatures", stale_share_signatures, raising=False)
    monkeypatch.setattr(share_pkg, "share_usecase", stale_share_usecase, raising=False)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_signatures", live_share_signatures)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_usecase", live_share_usecase)

    sig = service.compute_share_file_sig("demo", season=1)
    result = asyncio.run(service.handle_share_link(1, 2, "https://115.com/s/demo", season=3))

    assert sig == "live"
    assert result == {
        "args": (1, 2, "https://115.com/s/demo"),
        "kwargs": {"season": 3},
    }
    assert seen == ["live-signatures", "live-usecase"]


def test_share_callbacks_use_direct_canonical_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    stale_service = ModuleType("stale_service")
    live_pick_ui = ModuleType("tg_bot.common.pick_ui")
    live_share_format = ModuleType("tg_bot.features.share.share_format")
    live_tg_api = ModuleType("ports.tg_bot_api")

    stale_service.CB_PREFIX = "sharepick:stale:"
    stale_service._to_int = lambda value: seen.append("stale-to-int") or (int(value) + 1000)
    stale_service.tg_answer_callback = lambda *_args, **_kwargs: seen.append("stale-answer") or "stale"

    live_pick_ui.CB_PREFIX = "tgp:live:"
    live_share_format._to_int = lambda value: seen.append("live-to-int") or (int(value) + 2000)

    async def _live_answer(*args, **kwargs):
        seen.append("live-answer")
        return {"args": args, "kwargs": kwargs}

    live_tg_api.tg_answer_callback = _live_answer

    monkeypatch.setattr(share_pkg, "service", stale_service, raising=False)
    monkeypatch.setitem(sys_modules, "tg_bot.common.pick_ui", live_pick_ui)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_format", live_share_format)
    monkeypatch.setitem(sys_modules, "ports.tg_bot_api", live_tg_api)

    assert callback_compat.CB_PREFIX == "tgp:live:"
    assert callback_compat._to_int("5") == 2005
    answer_result = asyncio.run(callback_compat.tg_answer_callback("cb-1", "收到"))

    assert answer_result == {
        "args": ("cb-1", "收到"),
        "kwargs": {},
    }
    assert seen == ["live-to-int", "live-answer"]
