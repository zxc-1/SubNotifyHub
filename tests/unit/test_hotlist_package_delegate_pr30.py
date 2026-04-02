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


def test_hotlist_package_exports_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/hotlist/__init__.py")

    assert "from .callbacks import handle_hotlist_callback" not in source
    assert "from .commands import (" not in source
    assert "from .handlers import (" not in source
    assert "from .views import is_douban_hotlist_url, show_hotlist_preview" not in source
    assert "from .ui_pages import is_douban_hotlist_url, show_hotlist_preview" not in source
    assert "from . import callbacks" not in source
    assert "from . import handlers" not in source
    assert "from . import commands" not in source
    assert "from . import views" not in source

    callback_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_hotlist_callback",
    )
    cmd_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist",
    )
    add_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_add",
    )
    builtin_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_builtin",
    )
    del_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_del",
    )
    ignore_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_ignore",
    )
    ignores_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_ignores",
    )
    unignore_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_unignore",
    )
    subs_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_subs",
    )
    rules_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_rules",
    )
    rule_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "handle_cmd_hotlist_rule",
    )
    preview_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "show_hotlist_preview",
    )
    match_source = _get_function_source(
        "tg_bot/features/hotlist/__init__.py",
        "is_douban_hotlist_url",
    )

    assert 'import_module("tg_bot.features.hotlist.callbacks")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in source
    assert 'import_module("tg_bot.features.hotlist.handlers")' not in source
    assert 'import_module("tg_bot.features.hotlist.commands")' in source
    assert 'import_module("tg_bot.features.hotlist.views")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source
    assert "return await _ui_router_flow_module().handle_hotlist_callback(cb)" in callback_source

    assert "return await _commands_module().handle_cmd_hotlist(" in cmd_source
    assert "return await _commands_module().handle_cmd_hotlist_add(" in add_source
    assert "return await _commands_module().handle_cmd_hotlist_builtin(" in builtin_source
    assert "return await _commands_module().handle_cmd_hotlist_del(" in del_source
    assert "return await _commands_module().handle_cmd_hotlist_ignore(" in ignore_source
    assert "return await _commands_module().handle_cmd_hotlist_ignores(" in ignores_source
    assert "return await _commands_module().handle_cmd_hotlist_unignore(" in unignore_source
    assert "return await _commands_module().handle_cmd_hotlist_subs(" in subs_source

    assert "return await _commands_module().handle_cmd_hotlist_rules(" in rules_source
    assert "return await _commands_module().handle_cmd_hotlist_rule(" in rule_source

    assert "return await _ui_pages_module().show_hotlist_preview(" in preview_source

    assert "return _ui_pages_module().is_douban_hotlist_url(url)" in match_source
