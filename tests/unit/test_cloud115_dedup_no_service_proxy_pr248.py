from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DEDUP_PATH = ROOT / "tg_bot/features/cloud115/dedup.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_dedup_without_service_proxy(monkeypatch) -> tuple[ModuleType, list[tuple[str, tuple[object, ...]]]]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, tuple[object, ...]]] = []

    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    tg_bot_pkg = _make_package("tg_bot")
    storage_pkg = _make_package("tg_bot.storage")
    storage_tables_pkg = _make_package("tg_bot.storage.tables")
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

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")

    class _Guard:
        async def __aenter__(self) -> bool:
            return True

        async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
            return False

    callback_guard_module.CALLBACK_GUARD = SimpleNamespace(guard=lambda *args, **kwargs: _Guard())

    client_module = ModuleType("integrations.cloud115.client")
    client_module.Cloud115Client = type("Cloud115Client", (), {})

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")

    class _Cloud115DupCallbackContext:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            self.__dict__.update(kwargs)

    flow_types_module.Cloud115DupCallbackContext = _Cloud115DupCallbackContext

    stale_service = ModuleType("stale_service")
    stale_service._DUP_CB_PREFIX = "package-stale-dup:"
    stale_service._offline_title_and_brief = lambda url: ("stale-title", f"stale:{url}")

    def _unexpected_get_pending(token: str):
        raise AssertionError(f"不应命中 stale cloud115.service.get_pending_offline_dup: {token}")

    stale_service.get_pending_offline_dup = _unexpected_get_pending

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._DUP_CB_PREFIX = "service-stale-dup:"
    live_service._offline_title_and_brief = lambda url: ("service-title", f"service:{url}")
    live_service.get_pending_offline_dup = _unexpected_get_pending

    extract_module = ModuleType("tg_bot.features.cloud115.extract")
    extract_module._offline_title_and_brief = lambda url: ("live-title", f"live:{url}")

    templates_module = ModuleType("tg_bot.features.cloud115.templates")
    templates_module._render_magnet_receipt_card = lambda **kwargs: kwargs["top1"]
    templates_module._copy_link_kb = lambda url, chat_id, user_id: {"inline_keyboard": [[{"text": f"{chat_id}:{user_id}", "callback_data": url}]]}

    offline_submit_resp_module = ModuleType("tg_bot.features.cloud115.offline_submit_resp")
    offline_submit_resp_module.extract_title_from_resp = lambda response: str(response.get("title") or "")

    offline_table_module = ModuleType("tg_bot.storage.tables.offline")

    def _get_pending(token: str):
        events.append(("get-pending", (token,)))
        return None

    offline_table_module.get_pending_offline_dup = _get_pending
    offline_table_module.delete_pending_offline_dup = lambda token: events.append(("delete", (token,)))

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_DUP="live-dup:")

    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*args):  # type: ignore[no-untyped-def]
        events.append(("answer", args))
        return None

    async def _clear_keyboard(*args):  # type: ignore[no-untyped-def]
        events.append(("clear", args))
        return None

    async def _edit_message_kb(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("edit", args))
        return None

    tg_bot_api.tg_answer_callback = _answer_callback
    tg_bot_api.tg_clear_keyboard = _clear_keyboard
    tg_bot_api.tg_edit_message_kb = _edit_message_kb

    dedup = ModuleType("tg_bot.features.cloud115.dedup")
    dedup.__file__ = str(DEDUP_PATH)
    dedup.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.client": client_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "tg_bot.storage.tables.offline": offline_table_module,
        "tg_bot.common": common_pkg,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.flow_types": flow_types_module,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.extract": extract_module,
        "tg_bot.features.cloud115.templates": templates_module,
        "tg_bot.features.cloud115.offline_submit_resp": offline_submit_resp_module,
        "tg_bot.features.cloud115.dedup": dedup,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(DEDUP_PATH.read_text(encoding="utf-8"), str(DEDUP_PATH), "exec"), dedup.__dict__)
    return dedup, events


def test_cloud115_dedup_uses_live_direct_modules_without_service_proxy(monkeypatch) -> None:
    dedup, events = _load_dedup_without_service_proxy(monkeypatch)

    assert dedup._parse_action("live-dup:skip:token-1") == ("skip", "token-1")
    assert dedup._parse_action("package-stale-dup:skip:token-2") == ("", "")
    assert dedup._parse_action("service-stale-dup:skip:token-3") == ("", "")
    assert dedup._resolve_title({"url": "https://example.com/demo", "cnt": 3}) == (
        "live-title",
        "live:https://example.com/demo",
        3,
    )
    events.clear()

    asyncio.run(
        dedup._process_115dup_callback_impl(
            {
                "id": "qid-1",
                "data": "live-dup:skip:token-1",
                "message": {"chat": {"id": 11}, "message_id": 22},
                "from": {"id": 33},
            }
        )
    )

    assert events == [
        ("get-pending", ("token-1",)),
        ("answer", ("qid-1", "已过期")),
        ("clear", (11, 22)),
        ("edit", (11, 22, "⚠️ 该确认已过期")),
    ]


def test_cloud115_dedup_source_drops_dead_service_proxy() -> None:
    source = DEDUP_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "_Cloud115ServiceProxy" not in source
    assert "core = _Cloud115ServiceProxy()" not in source
    assert 'import_module("tg_bot.features.cloud115.extract")' in source
    assert 'import_module("tg_bot.features.cloud115.templates")' in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit_resp")' in source
    assert 'import_module("tg_bot.storage.tables.offline")' in source
