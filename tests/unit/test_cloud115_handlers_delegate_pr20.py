from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def _get_function_source(relative_path: str, function_name: str) -> str:
    source = _read_source(relative_path)
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"函数不存在: {relative_path}::{function_name}")


def test_cloud115_handlers_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/cloud115/handlers.py")
    cmd_dir_source = _get_function_source(
        "tg_bot/features/cloud115/handlers.py",
        "handle_cmd_dir",
    )
    queue_source = _get_function_source(
        "tg_bot/features/cloud115/handlers.py",
        "handle_cmd_queue",
    )

    offline_source = _get_function_source(
        "tg_bot/features/cloud115/handlers.py",
        "handle_cloud115_offline",
    )
    login_source = _get_function_source(
        "tg_bot/features/cloud115/handlers.py",
        "start_qrcode_login",
    )
    cookie_source = _get_function_source(
        "tg_bot/features/cloud115/handlers.py",
        "persist_cloud115_cookie_async",
    )
    persist_dir_source = _get_function_source(
        "tg_bot/features/cloud115/handlers.py",
        "persist_cloud115_dir_async",
    )

    assert "from . import commands" not in source
    assert "from . import service" not in source
    assert 'import_module("tg_bot.features.cloud115.commands")' not in source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in source
    assert 'import_module("tg_bot.features.cloud115.queue")' in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert 'import_module("tg_bot.features.cloud115.login")' in source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in source
    assert "_dir_browser_module()" in cmd_dir_source
    assert "return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)" in cmd_dir_source
    assert "_handle_cmd_dir as handle_cmd_dir" not in cmd_dir_source

    assert "_queue_module()" in queue_source
    assert "return await _queue_module().show_queue_overview(chat_id)" in queue_source
    assert "_handle_cmd_queue as handle_cmd_queue" not in queue_source

    assert "_offline_submit_module()" in offline_source
    assert "return await _offline_submit_module().handle_cloud115_offline(" in offline_source
    assert "_service_module()" not in offline_source

    assert "_login_module()" in login_source
    assert "return await _login_module().start_qrcode_login()" in login_source
    assert "_service_module()" not in login_source

    assert "_persistence_module()" in cookie_source
    assert "return await _persistence_module().persist_cloud115_cookie_async(cookie)" in cookie_source

    assert "_persistence_module()" in persist_dir_source
    assert "return await _persistence_module().persist_cloud115_dir_async(dir_cid, dir_name)" in persist_dir_source
