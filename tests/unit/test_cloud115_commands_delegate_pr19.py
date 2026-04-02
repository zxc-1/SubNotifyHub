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


def test_cloud115_commands_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/cloud115/commands.py")
    dir_source = _get_function_source(
        "tg_bot/features/cloud115/commands.py",
        "_handle_cmd_dir",
    )
    queue_source = _get_function_source(
        "tg_bot/features/cloud115/commands.py",
        "_handle_cmd_queue",
    )

    assert "from . import views" not in source
    assert "from . import queue" not in source
    assert 'import_module("tg_bot.features.cloud115.views")' not in source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in source
    assert 'import_module("tg_bot.features.cloud115.queue")' in source
    assert "_dir_browser_module()" in dir_source
    assert "return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)" in dir_source
    assert "from .dir_browser import _start_dir_browser" not in dir_source

    assert "_queue_module()" in queue_source
    assert "return await _queue_module().show_queue_overview(chat_id)" in queue_source
    assert "from .queue import show_queue_overview" not in queue_source
