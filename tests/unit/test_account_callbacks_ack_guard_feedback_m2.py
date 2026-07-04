from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/account/callbacks.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _install(monkeypatch, *, panel_raises: bool = False):
    sys_modules = __import__("sys").modules
    events: dict[str, list] = {"answer": [], "panel": [], "edit": [], "guard_keys": []}

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    account_pkg = _make_package("tg_bot.features.account")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    common_pkg = _make_package("tg_bot.common")
    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *a, **k: None,
        ok=lambda *a, **k: None,
        warn=lambda *a, **k: None,
        warn_once=lambda *a, **k: None,
    )

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(ACC="acc:", MENU="menu:")

    handlers_module = ModuleType("tg_bot.features.account.handlers")

    async def _panel(chat_id, user_id, *, edit_message_id=None):
        events["panel"].append((chat_id, user_id, edit_message_id))
        if panel_raises:
            raise RuntimeError("boom")

    async def _mh(chat_id, user_id, *, edit_message_id=None):
        events["panel"].append(("mh", chat_id, user_id, edit_message_id))

    async def _c115(chat_id, user_id, *, edit_message_id=None):
        events["panel"].append(("115", chat_id, user_id, edit_message_id))

    handlers_module.send_account_panel = _panel
    handlers_module.send_mediahelp_detail = _mh
    handlers_module.send_cloud115_detail = _c115

    tg_api_module = ModuleType("ports.tg_bot_api")

    async def _answer(cbid, text):
        events["answer"].append((cbid, text))

    async def _edit_kb(chat_id, message_id, text, **k):
        events["edit"].append((chat_id, message_id, text))

    tg_api_module.tg_answer_callback = _answer
    tg_api_module.tg_edit_message_kb = _edit_kb

    guard_module = ModuleType("tg_bot.common.callback_guard")

    class _Guard:
        def guard(self, key, *, ttl_sec=90.0):
            events["guard_keys"].append(key)

            class _Ctx:
                async def __aenter__(self_inner):
                    return True

                async def __aexit__(self_inner, *a):
                    return False

            return _Ctx()

    guard_module.CALLBACK_GUARD = _Guard()

    callbacks_module = ModuleType("tg_bot.features.account.callbacks")
    callbacks_module.__file__ = str(CALLBACKS_PATH)
    callbacks_module.__package__ = "tg_bot.features.account"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.account": account_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.account.handlers": handlers_module,
        "ports.tg_bot_api": tg_api_module,
        "tg_bot.common.callback_guard": guard_module,
        "tg_bot.features.account.callbacks": callbacks_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks_module.__dict__)
    return callbacks_module, events


def test_account_callback_acks_on_entry(monkeypatch) -> None:
    mod, events = _install(monkeypatch)
    asyncio.run(mod.process_account_callback({"data": "acc:refresh", "id": "cb-1", "message": {"chat": {"id": 1}, "message_id": 2}, "from": {"id": 3}}))
    assert len(events["answer"]) > 0, f"expected ACK on entry, got answers={events['answer']}"
    assert events["panel"] == [(1, 3, 2)]


def test_account_callback_uses_guard(monkeypatch) -> None:
    mod, events = _install(monkeypatch)
    asyncio.run(mod.process_account_callback({"data": "acc:refresh", "id": "cb-1", "message": {"chat": {"id": 1}, "message_id": 2}, "from": {"id": 3}}))
    assert events["guard_keys"], "expected CALLBACK_GUARD to be used"


def test_account_callback_failure_shows_visible_feedback(monkeypatch) -> None:
    mod, events = _install(monkeypatch, panel_raises=True)
    asyncio.run(mod.process_account_callback({"data": "acc:refresh", "id": "cb-1", "message": {"chat": {"id": 1}, "message_id": 2}, "from": {"id": 3}}))
    assert any("失败" in t or "重试" in t for _c, _m, t in events["edit"]), f"expected visible failure text, got {events['edit']}"
