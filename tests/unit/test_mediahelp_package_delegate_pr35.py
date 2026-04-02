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


def test_mediahelp_package_exports_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/mediahelp/__init__.py")

    assert "from .callbacks import process_menu_callback" not in source
    assert "from .handlers import handle_cmd_run, handle_cmd_search, handle_cmd_sub" not in source
    assert "from . import callbacks" not in source
    assert "from . import handlers" not in source

    callback_source = _get_function_source(
        "tg_bot/features/mediahelp/__init__.py",
        "process_menu_callback",
    )
    sub_source = _get_function_source(
        "tg_bot/features/mediahelp/__init__.py",
        "handle_cmd_sub",
    )
    run_source = _get_function_source(
        "tg_bot/features/mediahelp/__init__.py",
        "handle_cmd_run",
    )
    search_source = _get_function_source(
        "tg_bot/features/mediahelp/__init__.py",
        "handle_cmd_search",
    )

    assert "_callbacks_module()" in callback_source
    assert "return await _callbacks_module().process_menu_callback(cb)" in callback_source

    assert "_handlers_module()" in sub_source
    assert "return await _handlers_module().handle_cmd_sub(chat_id)" in sub_source

    assert "_handlers_module()" in run_source
    assert "return await _handlers_module().handle_cmd_run(chat_id, args)" in run_source

    assert "_handlers_module()" in search_source
    assert "return await _handlers_module().handle_cmd_search(" in search_source
