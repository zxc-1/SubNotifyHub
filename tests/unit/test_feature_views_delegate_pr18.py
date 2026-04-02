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


def test_cloud115_views_are_thin_dynamic_delegates() -> None:
    source = _read_source("tg_bot/features/cloud115/views.py")
    dir_source = _get_function_source(
        "tg_bot/features/cloud115/views.py",
        "_start_dir_browser",
    )
    offdir_source = _get_function_source(
        "tg_bot/features/cloud115/views.py",
        "start_offdir_picker",
    )

    assert "from . import dir_browser" not in source
    assert "from . import offdir_picker" not in source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in source
    assert 'import_module("tg_bot.features.cloud115.offdir_picker")' in source
    assert "_dir_browser_module()" in dir_source
    assert "return await _dir_browser_module()._start_dir_browser(" in dir_source
    assert "from .dir_browser import _start_dir_browser" not in dir_source

    assert "_offdir_picker_module()" in offdir_source
    assert "return await _offdir_picker_module().start_offdir_picker(" in offdir_source
    assert "from .offdir_picker import start_offdir_picker" not in offdir_source


def test_mediahelp_views_are_live_export_facade() -> None:
    source = _read_source("tg_bot/features/mediahelp/views.py")

    assert "from .ui import kb_back_to_link" not in source
    assert "def __getattr__(name: str)" in source
    assert 'if name == "kb_back_to_link":' in source
