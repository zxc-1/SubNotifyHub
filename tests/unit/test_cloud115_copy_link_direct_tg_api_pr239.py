from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
COPY_LINK_PATH = ROOT / "tg_bot/features/cloud115/copy_link.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeSessionManager:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def require_callback(self, scope: str, key: str, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append({"scope": scope, "key": key, **kwargs})
        return {"url": "https://example.com/live"}


def _load_copy_link_with_live_tg_api(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, tuple[object, ...]]], ModuleType]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, tuple[object, ...]]] = []

    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    ports_pkg = _make_package("ports")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
    )

    session_manager = _FakeSessionManager()
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_COPY="live-copy:")

    stale_service = ModuleType("stale_service")

    async def _stale_answer_callback(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_answer_callback")

    async def _stale_clear_keyboard(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_clear_keyboard")

    async def _stale_send_message(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_send_message")

    stale_service.tg_answer_callback = _stale_answer_callback
    stale_service.tg_clear_keyboard = _stale_clear_keyboard
    stale_service.tg_send_message = _stale_send_message

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service.tg_answer_callback = _stale_answer_callback
    live_service.tg_clear_keyboard = _stale_clear_keyboard
    live_service.tg_send_message = _stale_send_message

    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*args):  # type: ignore[no-untyped-def]
        events.append(("answer", args))
        return None

    async def _clear_keyboard(*args):  # type: ignore[no-untyped-def]
        events.append(("clear", args))
        return None

    async def _send_message(*args):  # type: ignore[no-untyped-def]
        events.append(("send", args))
        return None

    tg_bot_api.tg_answer_callback = _answer_callback
    tg_bot_api.tg_clear_keyboard = _clear_keyboard
    tg_bot_api.tg_send_message = _send_message

    copy_link = ModuleType("tg_bot.features.cloud115.copy_link")
    copy_link.__file__ = str(COPY_LINK_PATH)
    copy_link.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.copy_link": copy_link,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(COPY_LINK_PATH.read_text(encoding="utf-8"), str(COPY_LINK_PATH), "exec"), copy_link.__dict__)
    return copy_link, session_manager, events, tg_bot_api


def test_cloud115_copy_link_uses_direct_live_tg_api_module(monkeypatch) -> None:
    copy_link, session_manager, events, tg_bot_api = _load_copy_link_with_live_tg_api(monkeypatch)

    asyncio.run(
        copy_link._process_115copy_callback(
            {
                "id": "qid-1",
                "data": "live-copy:token-1",
                "message": {"chat": {"id": 101}, "message_id": 202},
                "from": {"id": 303},
            }
        )
    )

    assert session_manager.calls[0]["scope"] == "115copy"
    assert session_manager.calls[0]["key"] == "token-1"
    assert session_manager.calls[0]["answer_cb"] is tg_bot_api.tg_answer_callback
    assert session_manager.calls[0]["clear_keyboard"] is tg_bot_api.tg_clear_keyboard
    assert events == [
        ("answer", ("qid-1", "已发送")),
        ("send", (101, "🔗 复制链接：\nhttps://example.com/live")),
    ]


def test_cloud115_copy_link_source_uses_direct_tg_api_module() -> None:
    source = COPY_LINK_PATH.read_text(encoding="utf-8")

    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "_Cloud115ServiceProxy" not in source
