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


def test_cloud115_package_public_callbacks_use_dynamic_module_delegates() -> None:
    qr_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "process_115qr_callback",
    )
    qrsel_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "process_115qrsel_callback",
    )
    dir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "process_115dir_callback",
    )
    offdir_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "process_115offdir_callback",
    )
    dup_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "process_115dup_callback",
    )
    copy_source = _get_function_source(
        "tg_bot/features/cloud115/__init__.py",
        "process_115copy_callback",
    )

    assert "from . import callbacks" not in qr_source
    assert "return await _callback_flows_module()._process_115qr_callback(cb)" in qr_source

    assert "from . import callbacks" not in qrsel_source
    assert "return await _callback_flows_module()._process_115qrsel_callback(cb)" in qrsel_source

    assert "from . import callbacks" not in dir_source
    assert "return await _callback_flows_module()._process_115dir_callback(cb)" in dir_source

    assert "from . import callbacks" not in offdir_source
    assert "return await _callback_flows_module()._process_115offdir_callback(cb)" in offdir_source

    assert "from . import callbacks" not in dup_source
    assert "return await _callback_flows_module()._process_115dup_callback(cb)" in dup_source

    assert "from . import callbacks" not in copy_source
    assert "return await _callback_flows_module()._process_115copy_callback(cb)" in copy_source
