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


def test_type_hub_package_exports_use_dynamic_module_delegates() -> None:
    source = _read_source("tg_bot/features/type_hub/__init__.py")

    assert "from .callbacks import TYPE_HUB_CB_PREFIX, process_type_hub_callback" not in source
    assert "from . import callbacks" not in source

    callback_source = _get_function_source(
        "tg_bot/features/type_hub/__init__.py",
        "process_type_hub_callback",
    )

    assert 'import_module("tg_bot.features.type_hub.callbacks")' in source
    assert "return await _callbacks_module().process_type_hub_callback(cb)" in callback_source
