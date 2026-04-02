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


def test_share_handlers_use_dynamic_runtime_delegates() -> None:
    path = "tg_bot/features/share/handlers.py"
    source = _read_source(path)
    link_source = _get_function_source(
        path,
        "handle_share_link",
    )
    no_tmdb_source = _get_function_source(
        path,
        "handle_share_without_tmdb",
    )

    assert "from . import resolve" not in source
    assert "_resolve_module()" in link_source
    assert "return await _resolve_module().handle_share_link(" in link_source
    assert "from .share_usecase import handle_share_link" not in link_source

    assert "_resolve_module()" in no_tmdb_source
    assert "return await _resolve_module().handle_share_without_tmdb(" in no_tmdb_source
    assert "from .resolve_no_tmdb import handle_share_without_tmdb" not in no_tmdb_source
