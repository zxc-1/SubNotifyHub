from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRE_RESOLVE_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/pre_resolve_support.py"


def test_pre_resolve_support_does_not_expose_main_pre_resolve_entry() -> None:
    import application.usecases.share_resolver.pre_resolve_support as pre_resolve_support

    assert not hasattr(pre_resolve_support, "pre_resolve_from_names_and_caches")


def test_pre_resolve_support_source_stays_helper_owner_only() -> None:
    source = PRE_RESOLVE_SUPPORT_PATH.read_text(encoding="utf-8")

    assert "def pre_resolve_from_names_and_caches(" not in source
    assert "def _warn_pre_resolve_support(" in source
    assert "build_degraded_context(" in source
    assert source.count("logger.warn_once(") == 1
