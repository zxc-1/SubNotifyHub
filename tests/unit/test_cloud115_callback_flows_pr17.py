from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _get_function_source(relative_path: str, function_name: str) -> str:
    path = ROOT / relative_path
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"函数不存在: {relative_path}::{function_name}")


def test_callbacks_module_delegates_dir_and_copy_to_exact_name_flow() -> None:
    dir_source = _get_function_source(
        "tg_bot/features/cloud115/callbacks.py",
        "_process_115dir_callback",
    )
    copy_source = _get_function_source(
        "tg_bot/features/cloud115/callbacks.py",
        "_process_115copy_callback",
    )

    assert "from . import callback_flows" not in dir_source
    assert "await _callback_flows_module()._process_115dir_callback(cb)" in dir_source
    assert "_process_115dir_callback_impl" not in dir_source

    assert "from . import callback_flows" not in copy_source
    assert "await _callback_flows_module()._process_115copy_callback(cb)" in copy_source
    assert "_process_115copy_callback_impl" not in copy_source


def test_callback_flows_routes_dir_and_copy_callbacks() -> None:
    dir_source = _get_function_source(
        "tg_bot/features/cloud115/callback_flows.py",
        "_process_115dir_callback",
    )
    copy_source = _get_function_source(
        "tg_bot/features/cloud115/callback_flows.py",
        "_process_115copy_callback",
    )

    assert "from .dir_browser import _process_115dir_callback" in dir_source
    assert "return getattr(_prefixes_module().CBPrefix, _PREFIX_EXPORTS[name])" in _get_function_source(
        "tg_bot/features/cloud115/callback_flows.py",
        "_prefix_attr",
    )
    assert 'await _route_callback(cb, prefix=_prefix_attr("_DIR_CB_PREFIX"), handler=_process_115dir_callback)' in dir_source

    assert "from .copy_link import _process_115copy_callback" in copy_source
    assert 'await _route_callback(cb, prefix=_prefix_attr("_COPY_CB_PREFIX"), handler=_process_115copy_callback)' in copy_source
