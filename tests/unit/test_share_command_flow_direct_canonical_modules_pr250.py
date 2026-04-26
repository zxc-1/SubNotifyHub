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


def test_share_command_flow_uses_direct_canonical_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules
    seen: list[str] = []
    sent: list[tuple[int, str]] = []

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
    stale_service.parse_share_url = lambda raw: seen.append(f"stale-parse:{raw}") or ("stale-code", None)
    stale_service.init_db = lambda: seen.append("stale-init")
    stale_service.get_mapping = lambda share_code: seen.append(f"stale-get:{share_code}") or None
    stale_service.delete_mapping = lambda share_code: seen.append(f"stale-delete:{share_code}") or False

    async def _stale_send(*_args, **_kwargs):
        seen.append("stale-send")

    stale_service.tg_send_message = _stale_send

    share_url_module = ModuleType("domain.share115.url")
    share_url_module.parse_share_url = lambda raw: seen.append(f"live-parse:{raw}") or (f"live:{raw}", None)

    schema_module = ModuleType("tg_bot.storage.schema")
    schema_module.init_db = lambda: seen.append("live-init")

    share_map_module = ModuleType("tg_bot.storage.tables.share_map")
    share_map_module.get_mapping = lambda share_code: (
        seen.append(f"live-get:{share_code}")
        or {
            "share_code": share_code,
            "receive_code": "abcd",
            "tmdb_id": 321,
            "media_type": "movie",
            "title": "Demo",
            "year": 2024,
            "season": None,
        }
    )
    share_map_module.delete_mapping = lambda share_code: seen.append(f"live-delete:{share_code}") or True

    title_series_module = ModuleType("tg_bot.storage.tables.title_series")
    title_series_module.delete_title_mappings_by_tmdb_id = lambda _tmdb_id: 0
    title_series_module.delete_series_mappings_by_tmdb_id = lambda _tmdb_id: 0

    tg_api_module = ModuleType("ports.tg_bot_api")

    async def _live_send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        seen.append(f"live-send:{chat_id}")
        sent.append((chat_id, text))

    tg_api_module.tg_send_message = _live_send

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

    async def _fake_to_thread(func, *args, **kwargs):  # type: ignore[no-untyped-def]
        return func(*args, **kwargs)

    monkeypatch.setattr(command_flow.asyncio, "to_thread", _fake_to_thread)

    assert command_flow._resolve_share_code("demo") == "live:demo"
    asyncio.run(command_flow.run_map_command(7, "demo", logger=SimpleNamespace(detail=lambda *_a, **_k: None)))
    asyncio.run(command_flow.run_unbind_command(8, "demo", logger=SimpleNamespace(detail=lambda *_a, **_k: None)))

    assert "stale-init" not in seen
    assert not any(item.startswith("stale-get:") for item in seen)
    assert not any(item.startswith("stale-delete:") for item in seen)
    assert "stale-send" not in seen
    assert seen[:3] == ["live-parse:demo", "live-parse:demo", "live-init"]
    assert sent[0] == (7, command_flow._format_mapping_message(share_map_module.get_mapping("live:demo")))
    assert sent[1] == (8, "✅ 已解除绑定：live:demo")


def test_share_command_flow_source_does_not_keep_service_facade_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.share.service")' not in source
    assert 'import_module("domain.share115.url")' in source
    assert 'import_module("tg_bot.storage.schema")' in source
    assert 'import_module("tg_bot.storage.tables.share_map")' in source
    assert 'import_module("ports.tg_bot_api")' in source
