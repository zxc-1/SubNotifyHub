from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRE_RESOLVE_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/pre_resolve_support.py"
PRE_RESOLVE_PATH = ROOT / "application/usecases/share_resolver/pre_resolve.py"


def test_pre_resolve_support_does_not_expose_duplicate_cache_helpers() -> None:
    import application.usecases.share_resolver.pre_resolve_support as pre_resolve_support

    assert not hasattr(pre_resolve_support, "_resolve_from_title_cache")
    assert not hasattr(pre_resolve_support, "_resolve_from_weak_cache")
    assert not hasattr(pre_resolve_support, "_resolve_from_series_cache")


def test_pre_resolve_support_source_does_not_define_duplicate_cache_helpers() -> None:
    source = PRE_RESOLVE_SUPPORT_PATH.read_text(encoding="utf-8")

    assert "async def _resolve_from_title_cache(" not in source
    assert "async def _resolve_from_weak_cache(" not in source
    assert "async def _resolve_from_series_cache(" not in source


def test_pre_resolve_cache_warns_stay_in_canonical_owner_source() -> None:
    source = PRE_RESOLVE_PATH.read_text(encoding="utf-8")

    assert "def _warn_pre_resolve(" in source
    assert "build_degraded_context(" in source
    assert source.count("logger.warn_once(") == 1
