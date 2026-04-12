from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISPATCHER_PATH = ROOT / "tg_bot/app/dispatcher.py"


def _function_names() -> set[str]:
    tree = ast.parse(DISPATCHER_PATH.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if not node.name.startswith("_")
        if not (node.name.startswith("__") and node.name.endswith("__"))
    }


def _all_defined_function_names() -> set[str]:
    tree = ast.parse(DISPATCHER_PATH.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if not (node.name.startswith("__") and node.name.endswith("__"))
    }


def test_dispatcher_only_keeps_process_update_and_delegation() -> None:
    assert _function_names() == {
        "process_update",
        "build_update_context",
        "route_update",
    }


def test_dispatcher_does_not_keep_legacy_private_helpers() -> None:
    assert "_download_tg_file_bytes" not in _all_defined_function_names()
    assert "_run_share_urls" not in _all_defined_function_names()
    assert "_run_cloud115_offline_submit" not in _all_defined_function_names()


def test_dispatcher_source_does_not_keep_cloud115_submit_owner_details() -> None:
    source = DISPATCHER_PATH.read_text(encoding="utf-8")

    assert "handle_cloud115_offline(" not in source
    assert "start_offdir_picker(" not in source
