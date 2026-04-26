from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HINTS_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/hints/hints_support.py"


def test_hints_support_does_not_expose_compat_build_hint_pack() -> None:
    from application.usecases.share_resolver.hints import hints_support

    assert not hasattr(hints_support, "build_hint_pack")


def test_hints_support_source_stays_helper_owner_only() -> None:
    source = HINTS_SUPPORT_PATH.read_text(encoding="utf-8")

    assert 'import_module("application.usecases.share_resolver.hints_pack_flow")' not in source
    assert "def build_hint_pack(" not in source
    assert "def _build_hint_pack_impl(" in source
    assert "def _warn_hints_support(" in source
    assert "build_degraded_context(" in source
    assert source.count("logger.warn_once(") == 1
    assert "biz.warn_once(" not in source
