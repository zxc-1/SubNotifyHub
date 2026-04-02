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


def test_hotlist_handlers_use_dynamic_commands_delegates() -> None:
    source = _read_source("tg_bot/features/hotlist/handlers.py")

    assert "from .commands import (" not in source
    assert "from . import commands" not in source
    assert 'import_module("tg_bot.features.hotlist.commands")' in source

    cmd_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist",
    )
    add_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist_add",
    )
    builtin_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist_builtin",
    )
    del_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist_del",
    )
    ignore_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist_ignore",
    )
    ignores_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist_ignores",
    )
    unignore_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist_unignore",
    )
    subs_source = _get_function_source(
        "tg_bot/features/hotlist/handlers.py",
        "handle_cmd_hotlist_subs",
    )

    assert "return await _commands_module().handle_cmd_hotlist(chat_id, user_id, chat_type, text)" in cmd_source

    assert "return await _commands_module().handle_cmd_hotlist_add(chat_id, user_id, chat_type, text)" in add_source

    assert "return await _commands_module().handle_cmd_hotlist_builtin(chat_id, user_id, chat_type, text)" in builtin_source

    assert "return await _commands_module().handle_cmd_hotlist_del(chat_id, user_id, chat_type, text)" in del_source

    assert "return await _commands_module().handle_cmd_hotlist_ignore(chat_id, user_id, chat_type, text)" in ignore_source

    assert "return await _commands_module().handle_cmd_hotlist_ignores(chat_id, user_id, chat_type, text)" in ignores_source

    assert "return await _commands_module().handle_cmd_hotlist_unignore(chat_id, user_id, chat_type, text)" in unignore_source

    assert "return await _commands_module().handle_cmd_hotlist_subs(chat_id, user_id, chat_type, text)" in subs_source
