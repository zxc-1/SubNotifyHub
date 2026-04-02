from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRE_RESOLVE_PATH = ROOT / "application/usecases/share_resolver/pre_resolve.py"
SCORING_PATH = ROOT / "application/usecases/share_resolver/scoring.py"
TMDB_LOOKUP_PARTS_PATH = ROOT / "application/usecases/share_resolver/tmdb_lookup_parts.py"


def test_pre_resolve_reexports_live_candidate_shim_from_support() -> None:
    from application.usecases.share_resolver import pre_resolve, pre_resolve_support

    assert pre_resolve.CandidateShim is pre_resolve_support.CandidateShim


def test_tmdb_lookup_parts_uses_live_candidate_shim_from_support() -> None:
    from application.usecases.share_resolver import pre_resolve_support, tmdb_lookup_parts

    assert tmdb_lookup_parts.CandidateShim is pre_resolve_support.CandidateShim


def test_scoring_uses_live_candidate_shim_from_support() -> None:
    from application.usecases.share_resolver import pre_resolve_support, scoring

    assert scoring.CandidateShim is pre_resolve_support.CandidateShim


def test_pre_resolve_source_reexports_candidate_shim_from_support() -> None:
    source = PRE_RESOLVE_PATH.read_text(encoding="utf-8")

    assert "class CandidateShim" not in source
    assert "from .pre_resolve_support import CandidateShim" in source


def test_tmdb_lookup_parts_source_uses_direct_canonical_modules() -> None:
    source = TMDB_LOOKUP_PARTS_PATH.read_text(encoding="utf-8")

    assert "from .candidate_merge import (" not in source
    assert "from .pre_resolve import CandidateShim" not in source
    assert "from .candidate_merge_parts import (" in source
    assert "from .pre_resolve_support import CandidateShim" in source


def test_scoring_source_uses_candidate_shim_from_support() -> None:
    source = SCORING_PATH.read_text(encoding="utf-8")

    assert "class CandidateShim" not in source
    assert "from .pre_resolve_support import CandidateShim" in source
