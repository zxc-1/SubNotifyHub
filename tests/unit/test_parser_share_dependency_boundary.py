from __future__ import annotations

from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[2] / "tg_bot/common/parser_share.py"


def test_parser_share_keeps_dependency_boundary_small() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert source.count("import_module(") <= 3


def test_parser_share_keeps_share115_import_owner_centralized() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert source.count("from integrations.share115 import") <= 2
    assert "def _merge_multiline_share_passwords" in source
    assert "def _attach_single_share_password_hint" in source
    assert "def _load_share115_module" in source
