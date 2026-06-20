from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/infra/polling.py"


class _Biz:
    def detail(self, *_args, **_kwargs) -> None:
        return None

    def warn(self, *_args, **_kwargs) -> None:
        return None

    def ok(self, *_args, **_kwargs) -> None:
        return None

    def fail(self, *_args, **_kwargs) -> None:
        return None


def _load_polling_with_fake_storage_modules(monkeypatch) -> ModuleType:  # noqa: C901  # modularity: ignore
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_app_pkg = ModuleType("tg_bot.app")
    tg_bot_app_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_common_pkg = ModuleType("tg_bot.common")
    tg_bot_common_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_pkg = ModuleType("tg_bot.storage")
    tg_bot_storage_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    tg_bot_storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_infra_pkg = ModuleType("tg_bot.infra")
    tg_bot_infra_pkg.__path__ = []  # type: ignore[attr-defined]

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: _Biz()

    core_loop_local = ModuleType("core.loop_local")
    core_loop_local.loop_local = lambda _key, factory: factory()

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(TG_BOT_MODE="polling")

    class _KVStore:
        async def get_json(self, _key: str):
            return None

        async def set_json(self, _key: str, _value) -> None:  # type: ignore[no-untyped-def]
            return None

        async def purge_expired(self, max_delete: int = 200) -> None:
            return None

    kv_store = _KVStore()

    stores_module = ModuleType("ports.stores")

    async def _get_kv_store_async():
        return kv_store

    stores_module.get_kv_store_async = _get_kv_store_async

    dispatcher_module = ModuleType("tg_bot.app.dispatcher")

    async def _process_update(_upd):
        return None

    dispatcher_module.process_update = _process_update

    settings_flags_module = ModuleType("tg_bot.common.settings_flags")

    def _settings_bool(value, *, default: bool = False):  # type: ignore[no-untyped-def]
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off", ""}:
                return False
            return bool(default)
        if value is None:
            return bool(default)
        return bool(value)

    settings_flags_module.settings_bool = _settings_bool

    telegram_api_module = ModuleType("tg_bot.infra.telegram_api")

    async def _noop_async(*_args, **_kwargs):
        return None

    telegram_api_module.tg_call_json = _noop_async
    telegram_api_module.tg_get_updates = _noop_async
    telegram_api_module.tg_send_message_with_token = _noop_async

    share_resolver_repo_module = ModuleType("tg_bot.infra.share_resolver_repo")
    share_resolver_repo_module.register_default_share_resolver_repo = lambda: None

    schema_module = ModuleType("tg_bot.storage.schema")
    schema_module.init_db = lambda: None

    failed_updates_module = ModuleType("tg_bot.storage.tables.failed_updates")
    failed_updates_module.record_failed_update = lambda *_args, **_kwargs: None
    failed_updates_module.purge_failed_updates_throttled = lambda **_kwargs: None

    polling_module = ModuleType("tg_bot.infra.polling")
    polling_module.__file__ = str(MODULE_PATH)
    polling_module.__package__ = "tg_bot.infra"

    modules = {
        "core": core_pkg,
        "core.logging": core_logging,
        "core.loop_local": core_loop_local,
        "ports": ports_pkg,
        "ports.settings_provider": settings_provider,
        "ports.stores": stores_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": tg_bot_app_pkg,
        "tg_bot.app.dispatcher": dispatcher_module,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.settings_flags": settings_flags_module,
        "tg_bot.storage": tg_bot_storage_pkg,
        "tg_bot.storage.schema": schema_module,
        "tg_bot.storage.tables": tg_bot_storage_tables_pkg,
        "tg_bot.storage.tables.failed_updates": failed_updates_module,
        "tg_bot.infra": tg_bot_infra_pkg,
        "tg_bot.infra.telegram_api": telegram_api_module,
        "tg_bot.infra.share_resolver_repo": share_resolver_repo_module,
        "tg_bot.infra.polling": polling_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), polling_module.__dict__)
    return polling_module


def test_polling_failed_update_recording_uses_direct_storage_submodules(monkeypatch) -> None:
    polling_module = _load_polling_with_fake_storage_modules(monkeypatch)
    seen: list[str] = []
    sent: list[tuple[int, str, str]] = []
    sys_modules = __import__("sys").modules

    def _stale_init_db() -> None:
        seen.append("stale-init")

    def _stale_record_failed_update(*_args, **_kwargs) -> None:
        seen.append("stale-record")

    def _live_init_db() -> None:
        seen.append("live-init")

    def _live_record_failed_update(update_id: int, chat_id: int | None, *, error: str, payload: dict, trace: str | None = None) -> None:
        seen.append(f"live-record:{update_id}:{chat_id}")

    async def _fake_send_message_with_token(chat_id: int, text: str, *, token: str) -> None:
        sent.append((chat_id, text, token))

    sys_modules["tg_bot.storage"].init_db = _stale_init_db
    sys_modules["tg_bot.storage"].record_failed_update = _stale_record_failed_update
    sys_modules["tg_bot.storage.tables.failed_updates"].record_failed_update = _live_record_failed_update
    sys_modules["tg_bot.storage.schema"].init_db = _live_init_db
    polling_module.tg_send_message_with_token = _fake_send_message_with_token

    asyncio.run(
        polling_module._record_failed_update_and_notify(
            token="bot-token",
            uid=123,
            upd={"message": {"chat": {"id": 456}}},
            error="RuntimeError: boom",
            trace="traceback",
        )
    )

    assert seen == ["live-init", "live-record:123:456"]
    assert sent == [
        (
            456,
            "❌ 处理失败：内部错误（已记录日志）。\n建议：请稍后重试；如需排查请联系管理员并提供发生时间与截图。",
            "bot-token",
        )
    ]


def test_polling_maintenance_uses_direct_failed_updates_submodule(monkeypatch) -> None:
    polling_module = _load_polling_with_fake_storage_modules(monkeypatch)
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    class _KVStore:
        async def purge_expired(self, max_delete: int = 200) -> None:
            seen.append(f"kv:{max_delete}")

    def _fake_get_kv_store_async():
        return _KVStore()

    def _stale_purge_failed_updates_throttled(**_kwargs) -> None:
        seen.append("stale-purge")

    def _live_purge_failed_updates_throttled(*, max_age_days: int = 30, max_rows: int = 5000, interval_sec: int = 3600) -> None:
        seen.append(f"live-purge:{max_age_days}:{max_rows}:{interval_sec}")

    polling_module.get_kv_store_async = _fake_get_kv_store_async
    sys_modules["tg_bot.storage"].purge_failed_updates_throttled = _stale_purge_failed_updates_throttled
    sys_modules["tg_bot.storage.tables.failed_updates"].purge_failed_updates_throttled = _live_purge_failed_updates_throttled

    asyncio.run(polling_module._run_polling_maintenance())

    assert seen == ["kv:200", "live-purge:30:5000:3600"]


def test_polling_source_does_not_keep_storage_package_root_failed_update_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import init_db as _tgdb_init" not in source
    assert "from tg_bot.storage import purge_failed_updates_throttled, record_failed_update" not in source


def test_poll_timeout_falls_back_to_default_for_invalid_config(monkeypatch) -> None:
    polling_module = _load_polling_with_fake_storage_modules(monkeypatch)

    assert polling_module._poll_timeout(SimpleNamespace(TG_BOT_POLL_TIMEOUT="oops")) == 25


def test_ensure_polling_mode_treats_false_string_drop_pending_as_false(monkeypatch) -> None:
    polling_module = _load_polling_with_fake_storage_modules(monkeypatch)
    payloads: list[dict[str, object]] = []

    monkeypatch.setattr(
        polling_module,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_MODE="polling", TG_BOT_POLL_DROP_PENDING_UPDATES="false"),
    )

    async def _fake_tg_call_json(*_args, **kwargs):  # type: ignore[no-untyped-def]
        payloads.append(dict(kwargs.get("json_payload") or {}))
        return {"ok": True}

    monkeypatch.setattr(polling_module, "tg_call_json", _fake_tg_call_json)

    asyncio.run(polling_module.ensure_polling_mode(token="bot-token"))

    assert payloads == [{"drop_pending_updates": False}]


def test_run_polling_treats_false_string_inbound_flag_as_idle(monkeypatch) -> None:
    polling_module = _load_polling_with_fake_storage_modules(monkeypatch)
    stop_event = asyncio.Event()
    seen_enabled: list[bool] = []

    monkeypatch.setattr(
        polling_module,
        "get_settings",
        lambda: SimpleNamespace(TG_BOT_TOKEN="bot-token", TG_BOT_INBOUND_ENABLED="false", TG_BOT_MODE="polling"),
    )

    async def _fake_enter_idle(_runtime, *, token: str, enabled: bool, mode: str):  # type: ignore[no-untyped-def]
        del token, mode
        seen_enabled.append(enabled)
        stop_event.set()

    async def _unexpected_get_updates(*_args, **_kwargs):
        raise AssertionError("disabled inbound flag should keep polling idle")

    monkeypatch.setattr(polling_module, "_enter_polling_idle_state", _fake_enter_idle)
    monkeypatch.setattr(polling_module, "tg_get_updates", _unexpected_get_updates)

    asyncio.run(asyncio.wait_for(polling_module.run_polling(stop_event), timeout=0.05))

    assert seen_enabled == [False]
