from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _get_function_source(relative_path: str, function_name: str) -> str:
    path = ROOT / relative_path
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.AsyncFunctionDef) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"函数不存在: {relative_path}::{function_name}")


def test_share115_private_impl_is_thin_delegate() -> None:
    source = _get_function_source(
        "integrations/share115/share115_resolve_helpers.py",
        "_resolve_best_video_for_share_impl",
    )

    assert "from . import share115_select_flow" in source
    assert "return await share115_select_flow.resolve_best_video_for_share(" in source
    assert "_snap_paged_files" not in source
    assert "_run_bfs_scan" not in source


def test_cloud115_private_impl_is_thin_delegate() -> None:
    source = _get_function_source(
        "tg_bot/features/cloud115/offline_submit_dedup.py",
        "_apply_dedup_impl",
    )

    assert "from . import offline_dedup_flow" not in source
    assert "return await _offline_dedup_flow_module().apply_dedup(" in source
    assert "_apply_persistent_dedup" not in source
    assert "_apply_window_dedup" not in source
