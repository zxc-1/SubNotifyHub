from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DEDUP_PATH = ROOT / "tg_bot/features/cloud115/dedup.py"
OFFDIR_PATH = ROOT / "tg_bot/features/cloud115/offdir_picker.py"
QR_LOGIN_PATH = ROOT / "tg_bot/features/cloud115/qr_login.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _minimal_logger():
    return SimpleNamespace(warn_once=lambda *_a, **_k: None, detail=lambda *_a, **_k: None, ok=lambda *_a, **_k: None)


def _load_dedup_with_stale_callback_flows(monkeypatch) -> tuple[ModuleType, list[tuple[str, str]]]:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, str]] = []

    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    tg_bot_pkg = _make_package("tg_bot")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    tg_bot_features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _minimal_logger()

    client_module = ModuleType("integrations.cloud115.client")
    client_module.Cloud115Client = type("Cloud115Client", (), {})

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = object()

    flow_types = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types.Cloud115DupCallbackContext = SimpleNamespace

    stale_callback_flows = ModuleType("stale_callback_flows")

    async def _stale_dup(_cb):  # type: ignore[no-untyped-def]
        calls.append(("stale", "dup"))
        return "stale"

    stale_callback_flows._process_115dup_callback = _stale_dup

    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")

    async def _live_dup(cb):  # type: ignore[no-untyped-def]
        calls.append(("live", str(cb.get("data") or "")))
        return ("live-dup", cb)

    live_callback_flows._process_115dup_callback = _live_dup

    live_service = ModuleType("tg_bot.features.cloud115.service")

    module = ModuleType("tg_bot.features.cloud115.dedup")
    module.__file__ = str(DEDUP_PATH)
    module.__package__ = "tg_bot.features.cloud115"

    for name, value in {
        "core": core_pkg,
        "core.logging": logging_module,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.client": client_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.flow_types": flow_types,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.callback_flows": live_callback_flows,
        "tg_bot.features.cloud115.dedup": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    cloud115_pkg.callback_flows = stale_callback_flows

    exec(compile(DEDUP_PATH.read_text(encoding="utf-8"), str(DEDUP_PATH), "exec"), module.__dict__)
    return module, calls


def _load_offdir_picker_with_stale_callback_flows(monkeypatch) -> tuple[ModuleType, list[tuple[str, str]]]:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, str]] = []

    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    cloud115_integrations_pkg = _make_package("integrations.cloud115")
    tg_bot_pkg = _make_package("tg_bot")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    tg_bot_features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _minimal_logger()

    extract_module = ModuleType("integrations.cloud115.extract")
    extract_module._offline_key = lambda url: url

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = object()

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace()

    browser_flow_module = ModuleType("tg_bot.features.cloud115.browser_flow")
    browser_flow_module.build_path_text = lambda *_a, **_k: ""
    browser_flow_module.cache_visible_folder_names = lambda *_a, **_k: None
    browser_flow_module.fetch_child_folders = object()

    flow_types = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types.Cloud115OffdirContext = SimpleNamespace

    stale_callback_flows = ModuleType("stale_callback_flows")

    async def _stale_offdir(_cb):  # type: ignore[no-untyped-def]
        calls.append(("stale", "offdir"))
        return "stale"

    stale_callback_flows._process_115offdir_callback = _stale_offdir

    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")

    async def _live_offdir(cb):  # type: ignore[no-untyped-def]
        calls.append(("live", str(cb.get("data") or "")))
        return ("live-offdir", cb)

    live_callback_flows._process_115offdir_callback = _live_offdir

    live_service = ModuleType("tg_bot.features.cloud115.service")

    module = ModuleType("tg_bot.features.cloud115.offdir_picker")
    module.__file__ = str(OFFDIR_PATH)
    module.__package__ = "tg_bot.features.cloud115"

    for name, value in {
        "core": core_pkg,
        "core.logging": logging_module,
        "integrations": integrations_pkg,
        "integrations.cloud115": cloud115_integrations_pkg,
        "integrations.cloud115.extract": extract_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.browser_flow": browser_flow_module,
        "tg_bot.features.cloud115.flow_types": flow_types,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.callback_flows": live_callback_flows,
        "tg_bot.features.cloud115.offdir_picker": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    cloud115_pkg.callback_flows = stale_callback_flows

    exec(compile(OFFDIR_PATH.read_text(encoding="utf-8"), str(OFFDIR_PATH), "exec"), module.__dict__)
    return module, calls


def _load_qr_login_with_stale_callback_flows(monkeypatch) -> tuple[ModuleType, list[tuple[str, str]]]:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, str]] = []

    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    tg_bot_pkg = _make_package("tg_bot")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    tg_bot_features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    env_utils_module = ModuleType("core.env_utils")
    env_utils_module.env_str = lambda *_a, **_k: ""

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _minimal_logger()
    logging_module.log_run = lambda *_args, **_kwargs: None
    logging_module.log_ok = lambda *_args, **_kwargs: None

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _delete_message(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_api_module.tg_delete_message = _delete_message

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace()

    stale_callback_flows = ModuleType("stale_callback_flows")

    async def _stale_qr(_cb):  # type: ignore[no-untyped-def]
        calls.append(("stale", "qr"))
        return "stale-qr"

    async def _stale_qrsel(_cb):  # type: ignore[no-untyped-def]
        calls.append(("stale", "qrsel"))
        return "stale-qrsel"

    stale_callback_flows._process_115qr_callback = _stale_qr
    stale_callback_flows._process_115qrsel_callback = _stale_qrsel

    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")

    async def _live_qr(cb):  # type: ignore[no-untyped-def]
        calls.append(("live-qr", str(cb.get("data") or "")))
        return ("live-qr", cb)

    async def _live_qrsel(cb):  # type: ignore[no-untyped-def]
        calls.append(("live-qrsel", str(cb.get("data") or "")))
        return ("live-qrsel", cb)

    live_callback_flows._process_115qr_callback = _live_qr
    live_callback_flows._process_115qrsel_callback = _live_qrsel

    live_service = ModuleType("tg_bot.features.cloud115.service")

    module = ModuleType("tg_bot.features.cloud115.qr_login")
    module.__file__ = str(QR_LOGIN_PATH)
    module.__package__ = "tg_bot.features.cloud115"

    for name, value in {
        "core": core_pkg,
        "core.env_utils": env_utils_module,
        "core.logging": logging_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.callback_flows": live_callback_flows,
        "tg_bot.features.cloud115.qr_login": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    cloud115_pkg.callback_flows = stale_callback_flows

    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), module.__dict__)
    return module, calls


def test_cloud115_dedup_wrapper_uses_live_callback_flows_submodule(monkeypatch) -> None:
    module, calls = _load_dedup_with_stale_callback_flows(monkeypatch)

    result = asyncio.run(module._process_115dup_callback({"data": "live-dup:skip:1"}))

    assert result == ("live-dup", {"data": "live-dup:skip:1"})
    assert calls == [("live", "live-dup:skip:1")]


def test_cloud115_offdir_picker_wrapper_uses_live_callback_flows_submodule(monkeypatch) -> None:
    module, calls = _load_offdir_picker_with_stale_callback_flows(monkeypatch)

    result = asyncio.run(module._process_115offdir_callback({"data": "live-offdir:pick:2"}))

    assert result == ("live-offdir", {"data": "live-offdir:pick:2"})
    assert calls == [("live", "live-offdir:pick:2")]


def test_cloud115_qr_login_wrappers_use_live_callback_flows_submodule(monkeypatch) -> None:
    module, calls = _load_qr_login_with_stale_callback_flows(monkeypatch)

    qr_result = asyncio.run(module._process_115qr_callback({"data": "live-qr:poll:3"}))
    qrsel_result = asyncio.run(module._process_115qrsel_callback({"data": "live-qrsel:pick:4:web"}))

    assert qr_result == ("live-qr", {"data": "live-qr:poll:3"})
    assert qrsel_result == ("live-qrsel", {"data": "live-qrsel:pick:4:web"})
    assert calls == [
        ("live-qr", "live-qr:poll:3"),
        ("live-qrsel", "live-qrsel:pick:4:web"),
    ]


def test_cloud115_exact_name_callback_wrapper_sources_use_direct_submodule_helpers() -> None:
    dedup_source = DEDUP_PATH.read_text(encoding="utf-8")
    offdir_source = OFFDIR_PATH.read_text(encoding="utf-8")
    qr_login_source = QR_LOGIN_PATH.read_text(encoding="utf-8")

    assert "from . import callback_flows" not in dedup_source
    assert "from . import callback_flows" not in offdir_source
    assert "from . import callback_flows" not in qr_login_source
    assert 'import_module("tg_bot.features.cloud115.callback_flows")' in dedup_source
    assert 'import_module("tg_bot.features.cloud115.callback_flows")' in offdir_source
    assert 'import_module("tg_bot.features.cloud115.callback_flows")' in qr_login_source
