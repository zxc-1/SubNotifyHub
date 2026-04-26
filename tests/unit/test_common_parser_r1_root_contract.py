from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PARSER_PATH = ROOT / "tg_bot/common/parser.py"


def _module_tree() -> ast.Module:
    return ast.parse(PARSER_PATH.read_text(encoding="utf-8"))


def _explicit_all_exports() -> list[str]:
    tree = _module_tree()
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "__all__":
                if not isinstance(node.value, (ast.List, ast.Tuple)):
                    raise AssertionError("parser.__all__ 必须显式声明为字面量列表/元组")
                exports: list[str] = []
                for elt in node.value.elts:
                    if not isinstance(elt, ast.Constant) or not isinstance(elt.value, str):
                        raise AssertionError("parser.__all__ 只能包含显式字符串字面量")
                    exports.append(elt.value)
                return exports
    raise AssertionError("parser.py 缺少显式 __all__")


def test_parser_root_contract_replaces_dynamic_pattern_exports_with_explicit_re_exports() -> None:
    source = PARSER_PATH.read_text(encoding="utf-8")

    assert "def _url_re()" not in source
    assert "def _tmdb_explicit_re()" not in source
    assert "def _tmdb_re()" not in source
    assert "def __getattr__(name: str):" not in source
    assert "from tg_bot.common.patterns import TMDB_EXPLICIT_RE, TMDB_RE, URL_RE" in source


def test_parser_root_contract_keeps_explicit_public_exports() -> None:
    exports = _explicit_all_exports()

    assert "parse_incoming_text" in exports
    assert "parse_incoming_message" in exports
