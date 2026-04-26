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


def test_cloud115_package_legacy_exports_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/cloud115/__init__.py")

    assert "from .callbacks import (" not in source
    assert "from .commands import (" not in source
    assert "from .dir_browser import (" not in source

    qr_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_process_115qr_callback",
    )
    qrsel_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_process_115qrsel_callback",
    )
    dir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_process_115dir_callback",
    )
    offdir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_process_115offdir_callback",
    )
    dup_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_process_115dup_callback",
    )
    copy_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_process_115copy_callback",
    )
    cmd_dir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_handle_cmd_dir",
    )
    cmd_queue_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_handle_cmd_queue",
    )
    start_dir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "_start_dir_browser",
    )

    assert "from . import callbacks" not in qr_source
    assert "from tg_bot.features.cloud115.callback_flows import _process_115qr_callback as _handler" in qr_source
    assert "return await _handler(cb)" in qr_source

    assert "from . import callbacks" not in qrsel_source
    assert "from tg_bot.features.cloud115.callback_flows import _process_115qrsel_callback as _handler" in qrsel_source
    assert "return await _handler(cb)" in qrsel_source

    assert "from . import callbacks" not in dir_source
    assert "from tg_bot.features.cloud115.callback_flows import _process_115dir_callback as _handler" in dir_source
    assert "return await _handler(cb)" in dir_source

    assert "from . import callbacks" not in offdir_source
    assert "from tg_bot.features.cloud115.callback_flows import _process_115offdir_callback as _handler" in offdir_source
    assert "return await _handler(cb)" in offdir_source

    assert "from . import callbacks" not in dup_source
    assert "from tg_bot.features.cloud115.callback_flows import _process_115dup_callback as _handler" in dup_source
    assert "return await _handler(cb)" in dup_source

    assert "from . import callbacks" not in copy_source
    assert "from tg_bot.features.cloud115.callback_flows import _process_115copy_callback as _handler" in copy_source
    assert "return await _handler(cb)" in copy_source

    assert "from . import commands" not in cmd_dir_source
    assert "return await _start_dir_browser_impl(chat_id, user_id, edit_message_id=None)" in cmd_dir_source

    assert "from . import commands" not in cmd_queue_source
    assert "return await show_queue_overview(chat_id)" in cmd_queue_source

    assert "from . import views" not in start_dir_source
    assert "return await _start_dir_browser_impl(" in start_dir_source
