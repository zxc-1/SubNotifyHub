from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/dispatch_message.py"


class _FakeLogger:
    def warn(self, *args, **kwargs) -> None:
        return None

    def warn_once(self, *args, **kwargs) -> None:
        return None

    def step(self, *args, **kwargs) -> None:
        return None

    def ok(self, *args, **kwargs) -> None:
        return None


def _load_dispatch_message_without_runtime_context_import(monkeypatch) -> ModuleType:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _FakeLogger()

    metrics_module = ModuleType("core.metrics")
    metrics_module.metrics = SimpleNamespace(inc=lambda *args, **kwargs: None)

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        TG_BOT_INBOUND_ENABLED=True,
        TG_BOT_ALLOWED_USER_IDS="77",
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_edit_message = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    urls_module = ModuleType("settings.urls")
    urls_module.URLCategory = SimpleNamespace(TELEGRAM_API="telegram")
    urls_module.get_url = lambda _category: "https://example.com"

    parser_module = ModuleType("tg_bot.common.parser")
    parser_module.parse_incoming_text = lambda _text: {}

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(create=lambda *args, **kwargs: "tok")

    auth_module = ModuleType("tg_bot.app.auth")
    auth_module._normalize_allowed_user_ids = lambda _raw: {77}

    dispatch_audit_module = ModuleType("tg_bot.app.dispatch_audit")
    dispatch_audit_module.emit_message_audit_logs = lambda **_kwargs: None
    dispatch_audit_module.tg_audit_max_len = lambda: 0
    dispatch_audit_module.tg_audit_trim = lambda text, *_args, **_kwargs: text

    dispatch_text_enrichment_module = ModuleType("tg_bot.app.dispatch_text_enrichment")
    dispatch_text_enrichment_module.enrich_message_text = lambda **kwargs: kwargs.get("text") or ""

    message_module = ModuleType("tg_bot.app.dispatch_message")
    message_module.__file__ = str(MODULE_PATH)
    message_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "settings": settings_pkg,
        "core.logging": logging_module,
        "core.metrics": metrics_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "settings.urls": urls_module,
        "tg_bot.common.parser": parser_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.app.auth": auth_module,
        "tg_bot.app.dispatch_audit": dispatch_audit_module,
        "tg_bot.app.dispatch_text_enrichment": dispatch_text_enrichment_module,
        "tg_bot.app.dispatch_message": message_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), message_module.__dict__)
    return message_module


def test_dispatch_message_module_loads_without_runtime_context_import(monkeypatch) -> None:
    message_module = _load_dispatch_message_without_runtime_context_import(monkeypatch)
    payload_calls: list[str] = []

    message_module.authorize_message_user = lambda **_kwargs: _async_return(True)  # type: ignore[assignment]
    message_module._handle_document_message = lambda **_kwargs: _async_return(False)  # type: ignore[assignment]
    message_module._handle_pending_rule_input = lambda **_kwargs: _async_return(False)  # type: ignore[assignment]
    message_module.dispatch_message_payload = lambda **kwargs: _async_record(payload_calls, kwargs["text"])  # type: ignore[assignment]

    asyncio.run(
        message_module.process_message_update(
            update={
                "update_id": 9,
                "message": {
                    "message_id": 3,
                    "chat": {"id": 123, "type": "private"},
                    "from": {"id": 77},
                    "text": "hello",
                },
            },
            ctx=SimpleNamespace(
                update_id="9",
                settings=SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77"),
            ),
        )
    )

    assert payload_calls == ["hello"]


def test_dispatch_message_source_does_not_keep_static_context_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "if TYPE_CHECKING:\n    from ..common.context import UpdateContext" in source
    assert source.count("from ..common.context import UpdateContext") == 1


async def _async_return(value):
    return value


async def _async_record(bucket: list[str], value: str):
    bucket.append(value)
    return None
