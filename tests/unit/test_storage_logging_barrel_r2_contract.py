from __future__ import annotations

from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
STORAGE_INIT = ROOT / "tg_bot/storage/__init__.py"
LOGGING_INIT = ROOT / "core/logging/__init__.py"

EXPECTED_STORAGE_ALL = {
    "get_settings",
    "init_db",
    "get_mapping",
    "upsert_mapping",
    "delete_mapping",
    "create_pending_choice",
    "get_pending_choice",
    "delete_pending_choice",
    "cleanup_pending",
    "upsert_pending_rule_input",
    "get_pending_rule_input",
    "delete_pending_rule_input",
    "cleanup_pending_rule_input",
    "get_title_mapping",
    "upsert_title_mapping",
    "get_series_mapping",
    "delete_title_mappings_by_tmdb_id",
    "delete_series_mappings_by_tmdb_id",
    "upsert_series_mapping",
    "offline_dedup_purge",
    "offline_dedup_mark_if_new",
    "offline_dedup_filter_new",
    "offline_seen_bump",
    "offline_seen_decr",
    "create_pending_offline_dup",
    "get_pending_offline_dup",
    "delete_pending_offline_dup",
    "cleanup_pending_offline_dup",
    "get_lixian_dir_pick_mode",
    "set_lixian_dir_pick_mode",
    "toggle_lixian_dir_pick_mode",
    "record_failed_update",
    "list_failed_updates",
    "get_failed_update_detail",
    "purge_failed_updates_throttled",
    "kv_cache_get_json",
    "kv_cache_set_json",
    "kv_cache_purge_expired",
    "logger",
}

DISALLOWED_STORAGE_ROOT_MODULE_ATTRS = {
    "db",
    "failed_updates",
    "offline",
    "pending_choice",
    "pending_rule_input",
    "schema",
    "share_map",
    "tables",
    "title_series",
    "user_settings",
}

EXPECTED_LOGGING_ALL = {
    "BizLogger",
    "get_biz_logger",
    "is_detail_enabled",
    "_throttle_map",
    "_should_log_item",
    "_top",
    "_stack_var",
    "BizLoggerAdapter",
    "get_biz_logger_adapter",
    "get_logger",
    "init_logging",
    "log_ok",
    "log_run",
    "log_fetch",
    "BizTextFormatter",
    "JsonLineFormatter",
    "get_kind_colors",
    "AutoKVFilter",
    "ContextKindFilter",
    "ContextTraceFilter",
    "ContextFlowFilter",
    "ContextSpanFilter",
    "ContextIndentFilter",
    "_ANSI",
    "_KIND_COLORS",
    "_style",
    "get_kind",
    "set_kind",
    "get_trace_id",
    "set_trace_id",
    "get_step",
    "set_step",
    "get_phase",
    "set_phase",
    "get_req_path",
    "get_req_method",
    "set_request",
    "get_span_id",
    "get_parent_span_id",
    "set_span",
    "get_indent",
    "set_indent",
    "inc_indent",
    "is_user_path",
    "best_effort_log",
}


def _load_module(
    module_name: str,
    file_path: Path,
    package_name: str,
    monkeypatch,
    extra_modules: dict[str, ModuleType],
) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    for name, value in extra_modules.items():
        monkeypatch.setitem(sys_modules, name, value)
    monkeypatch.setitem(sys_modules, module_name, module)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def _build_storage_modules() -> dict[str, ModuleType]:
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

    return {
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


def _build_logging_modules() -> dict[str, ModuleType]:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    logging_pkg = ModuleType("core.logging")
    logging_pkg.__path__ = []  # type: ignore[attr-defined]

    best_effort = ModuleType("core.logging.best_effort")
    best_effort.best_effort_log = object()

    bizlog = ModuleType("core.logging.bizlog")
    bizlog.BizLogger = object()
    bizlog._should_log_item = object()
    bizlog._stack_var = object()
    bizlog._throttle_map = object()
    bizlog._top = object()
    bizlog.get_biz_logger = object()
    bizlog.is_detail_enabled = object()

    bizlogger_adapter = ModuleType("core.logging.bizlogger_adapter")
    bizlogger_adapter.BizLoggerAdapter = object()
    bizlogger_adapter.get_biz_logger_adapter = object()

    logctx = ModuleType("core.logging.logctx")
    for name in [
        "get_indent",
        "get_kind",
        "get_parent_span_id",
        "get_phase",
        "get_req_method",
        "get_req_path",
        "get_span_id",
        "get_step",
        "get_trace_id",
        "inc_indent",
        "is_user_path",
        "set_indent",
        "set_kind",
        "set_phase",
        "set_request",
        "set_span",
        "set_step",
        "set_trace_id",
    ]:
        setattr(logctx, name, object())

    logging_setup = ModuleType("core.logging.logging_setup")
    for name in [
        "_ANSI",
        "_KIND_COLORS",
        "AutoKVFilter",
        "BizTextFormatter",
        "ContextFlowFilter",
        "ContextIndentFilter",
        "ContextKindFilter",
        "ContextSpanFilter",
        "ContextTraceFilter",
        "JsonLineFormatter",
        "_style",
        "get_kind_colors",
        "init_logging",
        "log_fetch",
        "log_ok",
        "log_run",
    ]:
        setattr(logging_setup, name, object())

    return {
        "core": core_pkg,
        "core.logging": logging_pkg,
        "core.logging.best_effort": best_effort,
        "core.logging.bizlog": bizlog,
        "core.logging.bizlogger_adapter": bizlogger_adapter,
        "core.logging.logctx": logctx,
        "core.logging.logging_setup": logging_setup,
    }


@pytest.mark.parametrize(
    ("path", "label"),
    [
        (STORAGE_INIT, "tg_bot.storage"),
        (LOGGING_INIT, "core.logging"),
    ],
)
def test_storage_logging_r2_contract_sources_drop_dynamic_getattr_proxy(path: Path, label: str) -> None:
    source = path.read_text(encoding="utf-8")

    assert "from importlib import import_module" not in source, f"{label} 不应再导入 import_module"
    assert "import_module(" not in source, f"{label} 不应再保留 import_module 动态导入"
    assert "def __getattr__(" not in source, f"{label} 不应再保留 __getattr__ 动态代理"
    assert "def __getattribute__(" not in source, f"{label} 不应换成 __getattribute__ 动态代理"
    assert "sys.modules[__name__].__class__" not in source, f"{label} 不应替换模块 __class__"
    assert "__class__ =" not in source, f"{label} 不应替换模块 __class__"


def test_tg_bot_storage_r2_contract_keeps_surface_and_explicit_bindings(monkeypatch) -> None:
    modules = _build_storage_modules()
    storage_init = _load_module("tg_bot.storage", STORAGE_INIT, "tg_bot.storage", monkeypatch, modules)

    assert set(storage_init.__all__) == EXPECTED_STORAGE_ALL
    for module_attr in DISALLOWED_STORAGE_ROOT_MODULE_ATTRS:
        assert not hasattr(storage_init, module_attr), f"tg_bot.storage 不应额外挂出 {module_attr!r} 子模块"

    assert storage_init.get_settings is modules["tg_bot.settings"].get_settings
    assert storage_init.kv_cache_get_json is modules["core.cache"].kv_cache_get_json
    assert storage_init.logger is modules["tg_bot.storage.db"].logger
    assert storage_init.init_db is modules["tg_bot.storage.schema"].init_db
    assert storage_init.record_failed_update is modules["tg_bot.storage.tables.failed_updates"].record_failed_update
    assert storage_init.get_mapping is modules["tg_bot.storage.tables.share_map"].get_mapping
    assert storage_init.get_title_mapping is modules["tg_bot.storage.tables.title_series"].get_title_mapping
    assert storage_init.get_lixian_dir_pick_mode is modules["tg_bot.storage.tables.user_settings"].get_lixian_dir_pick_mode


def test_core_logging_r2_contract_keeps_surface_placeholder_and_explicit_bindings(monkeypatch) -> None:
    modules = _build_logging_modules()
    logging_init = _load_module("core.logging", LOGGING_INIT, "core.logging", monkeypatch, modules)

    assert set(logging_init.__all__) == EXPECTED_LOGGING_ALL
    assert logging_init.logctx is None
    assert "logctx" in dir(logging_init)

    assert logging_init.BizLogger is modules["core.logging.bizlog"].BizLogger
    assert logging_init.get_biz_logger is modules["core.logging.bizlog"].get_biz_logger
    assert logging_init.BizLoggerAdapter is modules["core.logging.bizlogger_adapter"].BizLoggerAdapter
    assert logging_init.get_trace_id is modules["core.logging.logctx"].get_trace_id
    assert logging_init.init_logging is modules["core.logging.logging_setup"].init_logging
    assert logging_init._ANSI is modules["core.logging.logging_setup"]._ANSI
    assert logging_init.best_effort_log is modules["core.logging.best_effort"].best_effort_log
    assert callable(logging_init.get_logger)
