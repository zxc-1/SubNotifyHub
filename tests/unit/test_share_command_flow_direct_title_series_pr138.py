from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

from tests.unit.test_share_command_flow_delegate_pr49 import _load_command_flow_with_fake_modules

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/share/command_flow.py"


def test_run_unbind_command_uses_direct_title_series_storage_submodule(monkeypatch) -> None:
    command_flow, modules = _load_command_flow_with_fake_modules(monkeypatch)
    seen: list[str] = []
    sent: list[tuple[int, str]] = []
    sys_modules = __import__("sys").modules

    title_series_module = ModuleType("tg_bot.storage.tables.title_series")
    forward_bridge_pkg = ModuleType("forward_bridge")
    forward_bridge_pkg.__path__ = []  # type: ignore[attr-defined]
    subscriptions_module = ModuleType("forward_bridge.subscriptions")
    subscriptions_module.SUB_CACHE = {321: "cached"}
    sub_cache_module = ModuleType("forward_bridge.sub_cache")
    sub_cache_module.invalidate_sub_entry = lambda tid: subscriptions_module.SUB_CACHE.pop(tid, None)

    def _stale_delete_title_mappings_by_tmdb_id(_tmdb_id: int) -> int:
        seen.append("stale-title")
        return 0

    def _stale_delete_series_mappings_by_tmdb_id(_tmdb_id: int) -> int:
        seen.append("stale-series")
        return 0

    def _live_delete_title_mappings_by_tmdb_id(_tmdb_id: int) -> int:
        seen.append("live-title")
        return 2

    def _live_delete_series_mappings_by_tmdb_id(_tmdb_id: int) -> int:
        seen.append("live-series")
        return 3

    async def _fake_send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        sent.append((chat_id, text))

    async def _fake_to_thread(func, *args, **kwargs):  # type: ignore[no-untyped-def]
        return func(*args, **kwargs)

    modules.share_url.parse_share_url = lambda raw: (f"unbind:{raw}", None)
    modules.schema.init_db = lambda: None
    modules.share_map.get_mapping = lambda _share_code: {"tmdb_id": 321}
    modules.share_map.delete_mapping = lambda _share_code: True
    modules.tg_api.tg_send_message = _fake_send

    modules.stale_service.delete_title_mappings_by_tmdb_id = _stale_delete_title_mappings_by_tmdb_id
    modules.stale_service.delete_series_mappings_by_tmdb_id = _stale_delete_series_mappings_by_tmdb_id
    title_series_module.delete_title_mappings_by_tmdb_id = _live_delete_title_mappings_by_tmdb_id
    title_series_module.delete_series_mappings_by_tmdb_id = _live_delete_series_mappings_by_tmdb_id

    for name, module in {
        "tg_bot.storage.tables.title_series": title_series_module,
        "forward_bridge": forward_bridge_pkg,
        "forward_bridge.subscriptions": subscriptions_module,
        "forward_bridge.sub_cache": sub_cache_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    monkeypatch.setattr(command_flow.asyncio, "to_thread", _fake_to_thread)

    asyncio.run(command_flow.run_unbind_command(7, "demo", logger=SimpleNamespace(detail=lambda *_a, **_k: None)))

    assert seen == ["live-title", "live-series"]
    assert subscriptions_module.SUB_CACHE == {}
    assert sent == [(7, "✅ 已解除绑定：unbind:demo（已清理：title_cache:2, series_cache:3）")]


def test_share_command_flow_source_does_not_keep_storage_package_root_mapping_cleanup_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import delete_series_mappings_by_tmdb_id, delete_title_mappings_by_tmdb_id" not in source
