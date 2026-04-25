from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISPATCH_MESSAGE_PATH = ROOT / "tg_bot/app/dispatch_message.py"

EXPECTED_PUBLIC_FUNCTIONS = {
    "authorize_message_user",
    "dispatch_message_payload",
    "normalize_message_or_edited_message",
    "process_message_update",
}


def _module_tree() -> ast.Module:
    return ast.parse(DISPATCH_MESSAGE_PATH.read_text(encoding="utf-8"))


def _public_function_names() -> set[str]:
    tree = _module_tree()
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if not node.name.startswith("_")
        if not (node.name.startswith("__") and node.name.endswith("__"))
    }


def _explicit_all_exports() -> list[str]:
    tree = _module_tree()
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "__all__":
                if not isinstance(node.value, (ast.List, ast.Tuple)):
                    raise AssertionError("dispatch_message.__all__ 必须显式声明为字面量列表/元组")
                exports: list[str] = []
                for elt in node.value.elts:
                    if not isinstance(elt, ast.Constant) or not isinstance(elt.value, str):
                        raise AssertionError("dispatch_message.__all__ 只能包含显式字符串字面量")
                    exports.append(elt.value)
                return exports
    raise AssertionError("dispatch_message.py 缺少显式 __all__，message entry public seam 仍不够显式")


def test_dispatch_message_r1_contract_only_keeps_message_entry_public_surface() -> None:
    assert _public_function_names() == EXPECTED_PUBLIC_FUNCTIONS


def test_dispatch_message_r1_contract_declares_explicit_public_exports() -> None:
    assert set(_explicit_all_exports()) == EXPECTED_PUBLIC_FUNCTIONS


def test_dispatch_message_r1_source_does_not_keep_legacy_live_lookup_export_bridge() -> None:
    source = DISPATCH_MESSAGE_PATH.read_text(encoding="utf-8")

    assert "def __getattr__(name: str):" not in source
    assert 'globals().get("parse_incoming_text"' not in source
    assert 'globals().get("parse_incoming_message"' not in source
