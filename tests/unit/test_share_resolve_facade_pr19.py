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


def test_share_resolve_facade_uses_dynamic_module_delegates() -> None:
    module_source = _read_source("tg_bot/features/share/resolve.py")
    handle_link_source = _get_function_source(
        "tg_bot/features/share/resolve.py",
        "handle_share_link",
    )
    handle_no_tmdb_source = _get_function_source(
        "tg_bot/features/share/resolve.py",
        "handle_share_without_tmdb",
    )
    resolve_tmdb_source = _get_function_source(
        "tg_bot/features/share/resolve.py",
        "_resolve_tmdb_for_share",
    )

    assert "from . import share_usecase" not in module_source
    assert "_share_usecase_module()" in handle_link_source
    assert "return await _share_usecase_module().handle_share_link(" in handle_link_source
    assert "from .service import handle_share_link" not in handle_link_source

    assert "from . import resolve_no_tmdb" not in module_source
    assert "_resolve_no_tmdb_module()" in handle_no_tmdb_source
    assert "return await _resolve_no_tmdb_module().handle_share_without_tmdb(" in handle_no_tmdb_source
    assert "from .resolve_no_tmdb import handle_share_without_tmdb" not in handle_no_tmdb_source

    assert "from . import resolve_tmdb" not in module_source
    assert "_resolve_tmdb_module()" in resolve_tmdb_source
    assert "return await _resolve_tmdb_module()._resolve_tmdb_for_share(" in resolve_tmdb_source
    assert "from .resolve_tmdb import _resolve_tmdb_for_share" not in resolve_tmdb_source
