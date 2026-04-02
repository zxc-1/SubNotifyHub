from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offdir_picker.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeSessionManager:
    def __init__(self) -> None:
        self.create_calls: list[dict[str, object]] = []
        self.find_calls: list[dict[str, object]] = []

    def cleanup(self) -> None:
        return None

    def find_active_by_owner(self, scope: str, *, chat_id: int, user_id: int):  # type: ignore[no-untyped-def]
        self.find_calls.append({"scope": scope, "chat_id": chat_id, "user_id": user_id})
        return None

    def get_item(self, scope: str, token: str, *, touch: bool = False):  # type: ignore[no-untyped-def]
        return None

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return "token-1"


async def _noop_async(*_args, **_kwargs):
    return None


def _load_offdir_picker_without_service_proxy(monkeypatch) -> tuple[ModuleType, _FakeSessionManager]:
    sys_modules = __import__("sys").modules

    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )

    extract_module = ModuleType("integrations.cloud115.extract")
    extract_module._offline_key = lambda url: url

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")

    class _Guard:
        async def __aenter__(self) -> bool:
            return True

        async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
            return False

    callback_guard_module.CALLBACK_GUARD = SimpleNamespace(guard=lambda *args, **kwargs: _Guard())

    session_manager = _FakeSessionManager()
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_OFFDIR="live-offdir:")

    browser_flow_module = ModuleType("tg_bot.features.cloud115.browser_flow")
    browser_flow_module.build_path_text = lambda stack: " / ".join(str((item or {}).get("name") or "") for item in stack)
    browser_flow_module.cache_visible_folder_names = lambda *args, **kwargs: None
    browser_flow_module.fetch_child_folders = _noop_async

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types_module.Cloud115OffdirContext = type("Cloud115OffdirContext", (), {})

    stale_service = ModuleType("stale_service")
    stale_service._OFFDIR_SCOPE = "package-stale-offdir-scope"
    stale_service._OFFDIR_SESSION_TTL_SEC = 22

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._OFFDIR_SCOPE = "live-offdir-scope"
    live_service._OFFDIR_SESSION_TTL_SEC = 222

    persistence_module = ModuleType("tg_bot.features.cloud115.persistence")
    persistence_module.current_cloud115_cookie = lambda: "cookie"
    persistence_module.persist_cloud115_dir_async = _noop_async

    offline_submit_module = ModuleType("tg_bot.features.cloud115.offline_submit")
    offline_submit_module.handle_cloud115_offline = _noop_async

    callback_flows_module = ModuleType("tg_bot.features.cloud115.callback_flows")
    callback_flows_module._process_115offdir_callback = _noop_async

    tg_bot_api = ModuleType("ports.tg_bot_api")
    tg_bot_api.tg_answer_callback = _noop_async
    tg_bot_api.tg_clear_keyboard = _noop_async
    tg_bot_api.tg_edit_message_kb = _noop_async
    tg_bot_api.tg_send_message = _noop_async
    tg_bot_api.tg_send_message_ret = _noop_async

    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    offdir_picker.__file__ = str(MODULE_PATH)
    offdir_picker.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.logging": logging_module,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.extract": extract_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.browser_flow": browser_flow_module,
        "tg_bot.features.cloud115.flow_types": flow_types_module,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.persistence": persistence_module,
        "tg_bot.features.cloud115.offline_submit": offline_submit_module,
        "tg_bot.features.cloud115.callback_flows": callback_flows_module,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), offdir_picker.__dict__)
    return offdir_picker, session_manager


def test_offdir_picker_uses_local_scope_constants_instead_of_service_proxy(monkeypatch) -> None:
    offdir_picker, session_manager = _load_offdir_picker_without_service_proxy(monkeypatch)
    render_calls: list[tuple[int, int, int | None, str]] = []

    async def _render_offdir_browser(chat_id: int, user_id: int, *, edit_message_id: int | None, token: str):  # type: ignore[no-untyped-def]
        render_calls.append((chat_id, user_id, edit_message_id, token))
        return None

    monkeypatch.setattr(offdir_picker, "_render_offdir_browser", _render_offdir_browser)

    assert asyncio.run(offdir_picker.start_offdir_picker(400, 500, ["u1"], edit_message_id=600)) is None
    assert render_calls == [(400, 500, 600, "token-1")]
    assert session_manager.find_calls[0]["scope"] == "115offdir"
    assert session_manager.create_calls[0]["scope"] == "115offdir"
    assert session_manager.create_calls[0]["ttl_sec"] == 600


def test_offdir_picker_source_drops_dead_service_proxy() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "_Cloud115ServiceProxy" not in source
    assert "core = _Cloud115ServiceProxy()" not in source
