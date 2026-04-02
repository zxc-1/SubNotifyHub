from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/share/command_flow.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_command_flow_with_fake_modules(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[ModuleType, SimpleNamespace]:
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    share_pkg = _make_package("tg_bot.features.share")
    command_flow = ModuleType("tg_bot.features.share.command_flow")
    command_flow.__file__ = str(MODULE_PATH)
    command_flow.__package__ = "tg_bot.features.share"

    ports_pkg = _make_package("ports")
    storage_pkg = _make_package("tg_bot.storage")
    storage_tables_pkg = _make_package("tg_bot.storage.tables")
    domain_pkg = _make_package("domain")
    share115_pkg = _make_package("domain.share115")

    stale_service = ModuleType("tg_bot.features.share.service")

    def _stale_parse_share_url(_raw: str) -> tuple[str, None]:
        return "stale-code", None

    def _stale_init_db() -> None:
        raise AssertionError("命中了旧的 share.service.init_db 引用")

    def _stale_get_mapping(_share_code: str):  # type: ignore[no-untyped-def]
        raise AssertionError("命中了旧的 share.service.get_mapping 引用")

    def _stale_delete_mapping(_share_code: str):  # type: ignore[no-untyped-def]
        raise AssertionError("命中了旧的 share.service.delete_mapping 引用")

    async def _stale_tg_send_message(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("命中了旧的 share.service.tg_send_message 引用")

    stale_service.parse_share_url = _stale_parse_share_url
    stale_service.init_db = _stale_init_db
    stale_service.get_mapping = _stale_get_mapping
    stale_service.delete_mapping = _stale_delete_mapping
    stale_service.tg_send_message = _stale_tg_send_message

    share_url_module = ModuleType("domain.share115.url")
    share_url_module.parse_share_url = lambda raw: ("", None) if raw is None else (f"live:{raw}", None)

    schema_module = ModuleType("tg_bot.storage.schema")
    schema_module.init_db = lambda: None

    share_map_module = ModuleType("tg_bot.storage.tables.share_map")
    share_map_module.get_mapping = lambda _share_code: None
    share_map_module.delete_mapping = lambda _share_code: False

    title_series_module = ModuleType("tg_bot.storage.tables.title_series")
    title_series_module.delete_title_mappings_by_tmdb_id = lambda _tmdb_id: 0
    title_series_module.delete_series_mappings_by_tmdb_id = lambda _tmdb_id: 0

    tg_api_module = ModuleType("ports.tg_bot_api")

    async def _default_send(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("测试需要显式覆盖 tg_send_message")

    tg_api_module.tg_send_message = _default_send

    sys_modules = __import__("sys").modules
    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.features.share.command_flow": command_flow,
        "tg_bot.features.share.service": stale_service,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.schema": schema_module,
        "tg_bot.storage.tables": storage_tables_pkg,
        "tg_bot.storage.tables.share_map": share_map_module,
        "tg_bot.storage.tables.title_series": title_series_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_api_module,
        "domain": domain_pkg,
        "domain.share115": share115_pkg,
        "domain.share115.url": share_url_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    share_pkg.service = stale_service

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), command_flow.__dict__)
    return command_flow, SimpleNamespace(
        stale_service=stale_service,
        share_url=share_url_module,
        schema=schema_module,
        share_map=share_map_module,
        title_series=title_series_module,
        tg_api=tg_api_module,
    )


def test_resolve_share_code_uses_live_share_url_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    command_flow, modules = _load_command_flow_with_fake_modules(monkeypatch)

    modules.share_url.parse_share_url = lambda raw: (f"fresh:{raw}", None)

    assert command_flow._resolve_share_code("demo") == "fresh:demo"


def test_run_map_command_uses_live_canonical_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    command_flow, modules = _load_command_flow_with_fake_modules(monkeypatch)
    calls: list[object] = []

    modules.share_url.parse_share_url = lambda raw: (f"sc:{raw}", None)
    modules.schema.init_db = lambda: calls.append("init")

    def _fresh_get_mapping(share_code: str) -> dict[str, object]:
        calls.append(("get", share_code))
        return {
            "share_code": share_code,
            "receive_code": "abcd",
            "tmdb_id": 123,
            "media_type": "movie",
            "title": "Demo",
            "year": 2024,
            "season": None,
        }

    modules.share_map.get_mapping = _fresh_get_mapping

    async def _fresh_send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        calls.append(("send", chat_id, text, reply_markup))

    modules.tg_api.tg_send_message = _fresh_send

    async def _fake_to_thread(func, *args, **kwargs):  # type: ignore[no-untyped-def]
        return func(*args, **kwargs)

    monkeypatch.setattr(command_flow.asyncio, "to_thread", _fake_to_thread)

    asyncio.run(command_flow.run_map_command(42, "demo", logger=SimpleNamespace(detail=lambda *_a, **_k: None)))

    assert calls[0] == "init"
    assert calls[1] == ("get", "sc:demo")
    assert calls[2] == ("send", 42, command_flow._format_mapping_message(_fresh_get_mapping("sc:demo")), None)


def test_run_unbind_command_uses_live_canonical_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    command_flow, modules = _load_command_flow_with_fake_modules(monkeypatch)
    calls: list[object] = []

    modules.share_url.parse_share_url = lambda raw: (f"unbind:{raw}", None)
    modules.schema.init_db = lambda: calls.append("init")
    modules.share_map.get_mapping = lambda share_code: calls.append(("get", share_code)) or {"tmdb_id": None}
    modules.share_map.delete_mapping = lambda share_code: calls.append(("delete", share_code)) or True

    async def _fresh_send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        calls.append(("send", chat_id, text, reply_markup))

    modules.tg_api.tg_send_message = _fresh_send

    async def _fake_to_thread(func, *args, **kwargs):  # type: ignore[no-untyped-def]
        return func(*args, **kwargs)

    monkeypatch.setattr(command_flow.asyncio, "to_thread", _fake_to_thread)

    asyncio.run(command_flow.run_unbind_command(7, "demo", logger=SimpleNamespace(detail=lambda *_a, **_k: None)))

    assert calls[0] == "init"
    assert calls[1] == ("get", "unbind:demo")
    assert calls[2] == ("delete", "unbind:demo")
    assert calls[3] == ("send", 7, "✅ 已解除绑定：unbind:demo", None)


def test_share_command_flow_source_uses_runtime_canonical_helpers() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from . import service" not in source
    assert 'import_module("tg_bot.features.share.service")' not in source
    assert 'import_module("domain.share115.url")' in source
    assert 'import_module("tg_bot.storage.schema")' in source
    assert 'import_module("tg_bot.storage.tables.share_map")' in source
    assert 'import_module("ports.tg_bot_api")' in source
