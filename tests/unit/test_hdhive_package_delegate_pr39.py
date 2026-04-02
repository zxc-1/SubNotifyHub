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


def test_hdhive_package_exports_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/hdhive/__init__.py")

    assert "from .callbacks import HDHIVE_CB_PREFIX, process_hdhive_callback" not in source
    assert "from .handlers import handle_hdhive_link, is_hdhive_url" not in source
    assert "from . import callbacks" not in source
    assert "from . import handlers" not in source

    callback_source = _get_function_source(
        "tg_bot/features/hdhive/__init__.py",
        "process_hdhive_callback",
    )
    handler_source = _get_function_source(
        "tg_bot/features/hdhive/__init__.py",
        "handle_hdhive_link",
    )
    match_source = _get_function_source(
        "tg_bot/features/hdhive/__init__.py",
        "is_hdhive_url",
    )

    assert 'import_module("tg_bot.features.hdhive.callbacks")' in source
    assert 'import_module("tg_bot.features.hdhive.handlers")' in source
    assert "return await _callbacks_module().process_hdhive_callback(cb)" in callback_source

    assert "return await _handlers_module().handle_hdhive_link(" in handler_source

    assert "return _handlers_module().is_hdhive_url(url)" in match_source
