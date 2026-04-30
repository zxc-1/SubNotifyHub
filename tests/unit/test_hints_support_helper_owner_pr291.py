from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HINTS_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/hints/hints_support.py"
HINT_OWNER_MODULES = (
    "hints_message_state",
    "hints_share_evidence",
    "hints_query_resolution",
    "hints_episode_metrics",
)


def test_hints_support_does_not_expose_compat_build_hint_pack() -> None:
    from application.usecases.share_resolver.hints import hints_support

    assert not hasattr(hints_support, "build_hint_pack")


def test_hints_support_source_stays_helper_owner_only() -> None:
    source = HINTS_SUPPORT_PATH.read_text(encoding="utf-8")

    for module_name in HINT_OWNER_MODULES:
        assert f"from . import {module_name}" in source
    assert 'import_module("application.usecases.share_resolver.hints_pack_flow")' not in source
    assert "def build_hint_pack(" not in source
    assert "def _build_hint_pack_impl(" in source
    assert "def _warn_hints_support(" in source
    assert "build_degraded_context(" in source
    assert source.count("logger.warn_once(") == 1
    assert "biz.warn_once(" not in source
    assert "def _extract_message_state(" in source
    assert "return hints_message_state.extract_message_state(" in source
    assert "def _collect_best_evidence(" in source
    assert "return hints_share_evidence.collect_best_evidence(" in source
    assert "def _resolve_query_title_year(" in source
    assert "return hints_query_resolution.resolve_query_title_year(" in source
    assert "def _derive_episode_metrics(" in source
    assert "return hints_episode_metrics.derive_episode_metrics(" in source


def test_single_video_promotion_checks_whole_filename_for_season_marker() -> None:
    from application.usecases.share_resolver.hints import hints_episode_metrics
    from application.usecases.share_resolver.season import _has_explicit_season_marker

    evidence_level, evidence_level_desc = hints_episode_metrics.maybe_promote_single_video_evidence(
        evidence_level=1,
        evidence_level_desc="L1:title_only",
        vc_reliable=True,
        video_count=1,
        filename="Some.Show.S01E01.2024.WEB-DL.mkv",
        q_year=2024,
        clean_year=2024,
        force_mt=None,
        clean_media_hint=None,
        tvish=False,
        explicit_season=False,
        episode_count=0,
        clean_title="Some Show",
        clean_conf=0.95,
        has_explicit_season_marker=_has_explicit_season_marker,
        warn=lambda *_args, **_kwargs: None,
    )

    assert (evidence_level, evidence_level_desc) == (1, "L1:title_only")
