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


def _load_dedup_with_live_persistence_and_client(monkeypatch) -> tuple[ModuleType, list[tuple[str, object]]]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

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

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")

    class _Guard:
        async def __aenter__(self) -> bool:
            return True

        async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
            return False

    callback_guard_module.CALLBACK_GUARD = SimpleNamespace(guard=lambda *args, **kwargs: _Guard())

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")

    class _Cloud115DupCallbackContext:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            self.__dict__.update(kwargs)

    flow_types_module.Cloud115DupCallbackContext = _Cloud115DupCallbackContext

    stale_service = ModuleType("stale_service")
    stale_service._DUP_CB_PREFIX = "package-stale-dup:"

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._DUP_CB_PREFIX = "service-stale-dup:"
    live_service.tg_answer_callback = lambda *_args, **_kwargs: None
    live_service.tg_edit_message_kb = lambda *_args, **_kwargs: None

    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*args):  # type: ignore[no-untyped-def]
        events.append(("answer", args))
        return None

    async def _edit_message_kb(chat_id: int, message_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(
            (
                "edit",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                    "reply_markup": reply_markup,
                },
            )
        )
        return None

    tg_bot_api.tg_answer_callback = _answer_callback
    tg_bot_api.tg_edit_message_kb = _edit_message_kb

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_DUP="live-dup:")

    extract_module = ModuleType("tg_bot.features.cloud115.extract")
    extract_module._offline_title_and_brief = lambda url: ("live-title", f"live:{url}")
    extract_module._extract_task_hint_from_resp = lambda _response: "任务 7"

    templates_module = ModuleType("tg_bot.features.cloud115.templates")
    templates_module._copy_link_kb = lambda url, chat_id, user_id: {"inline_keyboard": [[{"text": f"{chat_id}:{user_id}", "callback_data": url}]]}
    templates_module._render_magnet_receipt_card = lambda **kwargs: f"{kwargs['top1']}|{kwargs['top2']}|{kwargs['title_or_guess']}"

    offline_submit_resp_module = ModuleType("tg_bot.features.cloud115.offline_submit_resp")
    offline_submit_resp_module.extract_title_from_resp = lambda _response: "响应标题"

    offline_table_module = ModuleType("tg_bot.storage.tables.offline")
    offline_table_module.get_pending_offline_dup = lambda token: {
        "chat_id": 11,
        "user_id": 33,
        "url": "magnet:?xt=urn:btih:demo",
        "cnt": 4,
        "wp_path_id": None,
    }
    offline_table_module.delete_pending_offline_dup = lambda token: events.append(("delete-pending", token))

    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    def _current_cookie():
        events.append(("current-cookie", None))
        return "cookie-live"

    async def _resolve_wp_path_id(client):  # type: ignore[no-untyped-def]
        events.append(("resolve-wp-path", type(client).__name__))
        return "custom", "998", "自定义：影视"

    live_persistence.current_cloud115_cookie = _current_cookie
    live_persistence._cloud115_resolve_wp_path_id = _resolve_wp_path_id

    client_module = ModuleType("integrations.cloud115.client")

    class _LiveCloud115Client:
        def __init__(self, cookie: str):  # type: ignore[no-untyped-def]
            events.append(("client-init", cookie))

        async def add_offline_url(self, url: str, *, wp_path_id=None):  # type: ignore[no-untyped-def]
            events.append(("add-offline-url", {"url": url, "wp_path_id": wp_path_id}))
            return {"state": True}

        async def close(self):  # type: ignore[no-untyped-def]
            events.append(("client-close", None))
            return None

    client_module.Cloud115Client = _LiveCloud115Client

    dedup = ModuleType("tg_bot.features.cloud115.dedup")
    dedup.__file__ = str(DEDUP_PATH)
    dedup.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.logging": logging_module,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.client": client_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.storage": _make_package("tg_bot.storage"),
        "tg_bot.storage.tables": _make_package("tg_bot.storage.tables"),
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
        "tg_bot.features.cloud115.persistence": live_persistence,
        "tg_bot.features.cloud115.dedup": dedup,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service
    cloud115_pkg.persistence = ModuleType("stale_persistence_alias")

    exec(compile(DEDUP_PATH.read_text(encoding="utf-8"), str(DEDUP_PATH), "exec"), dedup.__dict__)
    return dedup, events


def test_cloud115_dedup_force_uses_direct_live_persistence_and_client(monkeypatch) -> None:
    dedup, events = _load_dedup_with_live_persistence_and_client(monkeypatch)

    asyncio.run(
        dedup._process_115dup_callback_impl(
            {
                "id": "qid-1",
                "data": "live-dup:force:token-1",
                "message": {"chat": {"id": 11}, "message_id": 22},
                "from": {"id": 33},
            }
        )
    )

    assert ("answer", ("qid-1", "提交中…")) in events
    assert ("current-cookie", None) in events
    assert ("client-init", "cookie-live") in events
    assert ("resolve-wp-path", "_LiveCloud115Client") in events
    assert ("add-offline-url", {"url": "magnet:?xt=urn:btih:demo", "wp_path_id": 998}) in events
    assert ("delete-pending", "token-1") in events
    assert ("client-close", None) in events
    assert any(event == "edit" and "✅ 已提交离线任务（强制）" in payload["text"] and "响应标题" in payload["text"] for event, payload in events)


def test_cloud115_dedup_source_uses_direct_persistence_and_client_helpers() -> None:
    source = DEDUP_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.persistence")' in source
    assert 'import_module("tg_bot.features.cloud115.extract")' in source
    assert 'import_module("tg_bot.features.cloud115.templates")' in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit_resp")' in source
    assert 'import_module("tg_bot.storage.tables.offline")' in source
    assert "from integrations.cloud115.client import Cloud115Client" in source
    assert "_persistence_module().current_cloud115_cookie()" in source
    assert "_persistence_module()._cloud115_resolve_wp_path_id(client)" in source
    assert "core._offline_title_and_brief(" not in source
    assert "core._extract_task_hint_from_resp(" not in source
    assert "core._extract_title_from_resp(" not in source
    assert "core._copy_link_kb(" not in source
    assert "core._render_magnet_receipt_card(" not in source
