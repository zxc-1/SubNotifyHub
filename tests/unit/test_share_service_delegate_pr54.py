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


def test_share_service_handle_share_link_is_dynamic_delegate() -> None:
    path = "tg_bot/features/share/service.py"
    source = _read_source(path)
    func_source = _get_function_source(path, "handle_share_link")

    assert "from .share_usecase import handle_share_link" not in source
    assert "from . import share_usecase" not in source
    assert "_share_usecase_module()" in func_source
    assert "return await _share_usecase_module().handle_share_link(" in func_source
