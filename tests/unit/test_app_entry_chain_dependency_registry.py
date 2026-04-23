from __future__ import annotations

import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISPATCHER_PATH = ROOT / "tg_bot/app/dispatcher.py"
ROUTER_PATH = ROOT / "tg_bot/app/router.py"
DISPATCH_MESSAGE_PATH = ROOT / "tg_bot/app/dispatch_message.py"


def test_dispatcher_owner_drops_dependency_registry_and_module_magic() -> None:
    source = DISPATCHER_PATH.read_text(encoding="utf-8")

    assert "dispatcher_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "def _deps():" not in source


def test_router_owner_drops_dependency_registry_and_module_magic() -> None:
    source = ROUTER_PATH.read_text(encoding="utf-8")

    assert "router_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "def _deps():" not in source


def test_dispatch_message_owner_drops_dependency_registry_and_module_magic() -> None:
    source = DISPATCH_MESSAGE_PATH.read_text(encoding="utf-8")

    assert "dispatch_message_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "def _deps():" not in source


def test_dispatcher_exposes_real_collaborators_as_module_globals() -> None:
    dispatcher = importlib.import_module("tg_bot.app.dispatcher")

    for name in (
        "process_callback_update",
        "process_message_update",
        "build_callback_routes",
        "extract_inline_keyboard_urls",
        "build_log_prefix",
        "init_db",
        "UpdateContext",
    ):
        assert name in vars(dispatcher), name


def test_router_exposes_real_collaborators_as_module_globals() -> None:
    router = importlib.import_module("tg_bot.app.router")

    for name in (
        "resolve_telegra_and_normalize_url_sets",
        "summarize_action_types",
        "build_url_handlers",
        "dispatch_and_consume_urls",
        "spawn_bg_task",
        "TgProgressMessage",
        "build_share_route_trace",
        "send_type_hub_summary",
        "prepare_pending_password_assist",
        "run_share_urls",
        "run_cloud115_offline_submit",
        "handle_hdhive_link",
        "handle_plain_text_pending_password",
    ):
        assert name in vars(router), name


def test_dispatch_message_exposes_real_collaborators_as_module_globals() -> None:
    message = importlib.import_module("tg_bot.app.dispatch_message")

    for name in (
        "normalize_allowed_user_ids",
        "emit_message_audit_logs",
        "tg_audit_max_len",
        "tg_audit_trim",
        "enrich_message_text",
        "parse_incoming_message",
        "SESSION_MANAGER",
        "handle_command",
        "handle_text",
    ):
        assert name in vars(message), name
