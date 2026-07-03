from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
STORAGE_INIT = ROOT / "tg_bot/storage/__init__.py"


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        if name == module_name:
            continue
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_tg_bot_storage_package_follows_live_exports(monkeypatch) -> None:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_pkg = ModuleType("tg_bot.storage")
    storage_pkg.__path__ = []  # type: ignore[attr-defined]
    tables_pkg = ModuleType("tg_bot.storage.tables")
    tables_pkg.__path__ = []  # type: ignore[attr-defined]

    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    core_cache = ModuleType("core.cache")
    core_cache.kv_cache_get_json = object()
    core_cache.kv_cache_purge_expired = object()
    core_cache.kv_cache_set_json = object()

    tg_settings = ModuleType("tg_bot.settings")
    tg_settings.get_settings = object()

    db_mod = ModuleType("tg_bot.storage.db")
    db_mod.logger = object()
    schema_mod = ModuleType("tg_bot.storage.schema")
    schema_mod.init_db = object()

    failed_updates = ModuleType("tg_bot.storage.tables.failed_updates")
    failed_updates.get_failed_update_detail = object()
    failed_updates.list_failed_updates = object()
    failed_updates.purge_failed_updates_throttled = object()
    failed_updates.record_failed_update = object()

    offline = ModuleType("tg_bot.storage.tables.offline")
    offline.cleanup_pending_offline_dup = object()
    offline.create_pending_offline_dup = object()
    offline.delete_pending_offline_dup = object()
    offline.get_pending_offline_dup = object()
    offline.offline_dedup_filter_new = object()
    offline.offline_dedup_mark_if_new = object()
    offline.offline_dedup_purge = object()
    offline.offline_seen_bump = object()
    offline.offline_seen_decr = object()

    pending_choice = ModuleType("tg_bot.storage.tables.pending_choice")
    pending_choice.cleanup_pending = object()
    pending_choice.create_pending_choice = object()
    pending_choice.delete_pending_choice = object()
    pending_choice.get_pending_choice = object()

    pending_rule_input = ModuleType("tg_bot.storage.tables.pending_rule_input")
    pending_rule_input.cleanup_pending_rule_input = object()
    pending_rule_input.delete_pending_rule_input = object()
    pending_rule_input.get_pending_rule_input = object()
    pending_rule_input.upsert_pending_rule_input = object()

    share_map = ModuleType("tg_bot.storage.tables.share_map")
    share_map.delete_mapping = object()
    share_map.get_mapping = object()
    share_map.upsert_mapping = object()

    title_series = ModuleType("tg_bot.storage.tables.title_series")
    title_series.delete_series_mappings_by_tmdb_id = object()
    title_series.delete_title_mappings_by_tmdb_id = object()
    title_series.get_series_mapping = object()
    title_series.get_title_mapping = object()
    title_series.upsert_series_mapping = object()
    title_series.upsert_title_mapping = object()

    user_settings = ModuleType("tg_bot.storage.tables.user_settings")
    user_settings.get_lixian_dir_pick_mode = object()
    user_settings.set_lixian_dir_pick_mode = object()
    user_settings.toggle_lixian_dir_pick_mode = object()

    extra = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": tables_pkg,
        "core": core_pkg,
        "core.cache": core_cache,
        "tg_bot.settings": tg_settings,
        "tg_bot.storage.db": db_mod,
        "tg_bot.storage.schema": schema_mod,
        "tg_bot.storage.tables.failed_updates": failed_updates,
        "tg_bot.storage.tables.offline": offline,
        "tg_bot.storage.tables.pending_choice": pending_choice,
        "tg_bot.storage.tables.pending_rule_input": pending_rule_input,
        "tg_bot.storage.tables.share_map": share_map,
        "tg_bot.storage.tables.title_series": title_series,
        "tg_bot.storage.tables.user_settings": user_settings,
    }

    storage_init = _load_module("tg_bot.storage", STORAGE_INIT, "tg_bot.storage", monkeypatch, extra)

    initial_get_settings = tg_settings.get_settings
    initial_kv_cache_get_json = core_cache.kv_cache_get_json
    initial_logger = db_mod.logger
    initial_init_db = schema_mod.init_db
    initial_record_failed_update = failed_updates.record_failed_update
    initial_get_mapping = share_map.get_mapping
    initial_get_title_mapping = title_series.get_title_mapping
    initial_get_lixian_dir_pick_mode = user_settings.get_lixian_dir_pick_mode

    new_get_settings = object()
    new_kv_cache_get_json = object()
    new_logger = object()
    new_init_db = object()
    new_record_failed_update = object()
    new_get_mapping = object()
    new_get_title_mapping = object()
    new_get_lixian_dir_pick_mode = object()
    tg_settings.get_settings = new_get_settings
    core_cache.kv_cache_get_json = new_kv_cache_get_json
    db_mod.logger = new_logger
    schema_mod.init_db = new_init_db
    failed_updates.record_failed_update = new_record_failed_update
    share_map.get_mapping = new_get_mapping
    title_series.get_title_mapping = new_get_title_mapping
    user_settings.get_lixian_dir_pick_mode = new_get_lixian_dir_pick_mode

    assert storage_init.get_settings is initial_get_settings
    assert storage_init.kv_cache_get_json is initial_kv_cache_get_json
    assert storage_init.logger is initial_logger
    assert storage_init.init_db is initial_init_db
    assert storage_init.record_failed_update is initial_record_failed_update
    assert storage_init.get_mapping is initial_get_mapping
    assert storage_init.get_title_mapping is initial_get_title_mapping
    assert storage_init.get_lixian_dir_pick_mode is initial_get_lixian_dir_pick_mode


def test_tg_bot_storage_package_source_does_not_keep_static_re_exports() -> None:
    source = STORAGE_INIT.read_text(encoding="utf-8")

    assert "def __getattr__(" not in source
    assert "import_module(" not in source
    assert "def __getattribute__(" not in source
    assert "sys.modules[__name__].__class__" not in source
