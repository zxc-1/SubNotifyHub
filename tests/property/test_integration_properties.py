"""Property-based tests for integration module.

Tests:
- Evidence level integration
- Content detection integration
- Collision risk integration
- Debug mode completeness
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.integration_support import (
    resolve_share_to_tmdb_optimized,
)

# =============================================================================
# Strategies
# =============================================================================

share_code_strategy = st.text(
    min_size=8,
    max_size=20,
    alphabet=st.characters(
        whitelist_categories=("L", "N"),
    ),
)

title_strategy = st.text(min_size=1, max_size=100)
year_strategy = st.integers(min_value=1900, max_value=2030)
score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


def test_property_module_does_not_depend_on_deprecated_integration_warning_suppression() -> None:
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))

    deprecated_imports = [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "application.usecases.share_resolver.integration"
        for alias in node.names
    ]
    warning_suppression_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "warnings"
        and node.func.attr == "filterwarnings"
    ]

    assert deprecated_imports == []
    assert warning_suppression_calls == []


def make_hint_pack(
    q_title: str = "Test Title",
    q_year: int = 2024,
    tvish: bool = False,
    share_title: str = "Test Share",
    filename: str = "test.mkv",
    video_samples: list = None,
    standard_rate: float = 0.0,
    episode_set: list = None,
    count_mismatch: bool = False,
) -> dict:
    """Create a hint pack for testing."""
    return {
        "hints_main": [q_title] if q_title else [],
        "hints_msg": [],
        "hints_extra": [],
        "hints2": [q_title] if q_title else [],
        "q_title": q_title,
        "q_year": q_year,
        "tvish": tvish,
        "season_hint_eff": 1 if tvish else None,
        "share_title": share_title,
        "filename": filename,
        "video_samples": video_samples or [],
        "standard_rate": standard_rate,
        "episode_set": episode_set or [],
        "video_count": len(video_samples or []),
        "count_mismatch": count_mismatch,
    }


# =============================================================================
# Integration Properties
# =============================================================================


class TestIntegrationBasic:
    """Basic integration tests."""

    def test_returns_required_fields(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Integration Fields**
        **Validates: Requirements All**

        Integration result SHALL contain all required fields.
        """
        hint_pack = make_hint_pack()

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert "ok" in result
        assert "share_code" in result
        assert "evidence_level" in result
        assert "collision_risky" in result
        assert "decision_trace" in result

    @settings(max_examples=50)
    @given(share_code=share_code_strategy)
    def test_share_code_preserved(self, share_code: str):
        """Share code SHALL be preserved in result."""
        hint_pack = make_hint_pack()

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code=share_code,
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["share_code"] == share_code


class TestEvidenceLevelIntegration:
    """Tests for evidence level integration."""

    def test_no_video_samples_weak_evidence(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Weak Evidence**
        **Validates: Requirements 15.3**

        No video samples SHALL result in weak evidence (L1).
        """
        hint_pack = make_hint_pack(video_samples=[])

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["evidence_level"] == 1  # L1_WEAK

    def test_strong_evidence_with_episode_patterns(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Strong Evidence**
        **Validates: Requirements 15.3**

        High standard_rate with episode patterns SHALL result in strong evidence.
        """
        hint_pack = make_hint_pack(
            video_samples=["S01E01.mkv", "S01E02.mkv", "S01E03.mkv"],
            standard_rate=0.90,
            episode_set=[1, 2, 3],
        )

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["evidence_level"] == 3  # L3_STRONG

    def test_count_mismatch_downgrades_evidence(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Count Mismatch Downgrade**
        **Validates: Requirements 15.2**

        Count mismatch SHALL downgrade evidence level.
        """
        # Without count mismatch
        hint_pack_normal = make_hint_pack(
            video_samples=["S01E01.mkv", "S01E02.mkv", "S01E03.mkv"],
            standard_rate=0.90,
            episode_set=[1, 2, 3],
            count_mismatch=False,
        )

        result_normal = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack_normal,
            )
        )

        # With count mismatch
        hint_pack_mismatch = make_hint_pack(
            video_samples=["S01E01.mkv", "S01E02.mkv", "S01E03.mkv"],
            standard_rate=0.90,
            episode_set=[1, 2, 3],
            count_mismatch=True,
        )

        result_mismatch = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack_mismatch,
            )
        )

        # Mismatch should have lower or equal evidence level
        assert result_mismatch["evidence_level"] <= result_normal["evidence_level"]


class TestCollisionRiskIntegration:
    """Tests for collision risk integration."""

    def test_short_title_collision_risky(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Short Title Risk**
        **Validates: Requirements 9.1, 9.2**

        Short generic titles SHALL be marked as collision risky.
        """
        hint_pack = make_hint_pack(q_title="Up")

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["collision_risky"] is True

    def test_long_specific_title_not_risky(self):
        """Long specific titles SHALL NOT be collision risky."""
        hint_pack = make_hint_pack(q_title="The Shawshank Redemption 1994")

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["collision_risky"] is False


class TestContentDetectionIntegration:
    """Tests for content detection integration."""

    def test_multi_season_detected(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Multi-Season Detection**
        **Validates: Requirements 11.1**

        Multi-season markers SHALL be detected.
        """
        hint_pack = make_hint_pack(
            share_title="Breaking Bad S01-S05",
            video_samples=["S01E01.mkv", "S02E01.mkv", "S03E01.mkv"],
        )

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["is_multi_season"] is True

    def test_part_movie_detected(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Part Movie Detection**
        **Validates: Requirements 11.4**

        Part markers SHALL be detected.
        """
        hint_pack = make_hint_pack(
            share_title="Dune Part 2",
            filename="Dune.Part.2.2024.mkv",
        )

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["is_part_movie"] is True


class TestBilingualDetectionIntegration:
    """Tests for bilingual evidence detection integration."""

    def test_cjk_and_latin_bilingual(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Bilingual Detection**
        **Validates: Requirements 4.2, 12.1**

        CJK + Latin hints SHALL be detected as bilingual.
        """
        hint_pack = make_hint_pack(
            q_title="Breaking Bad",
            share_title="绝命毒师",
        )
        hint_pack["hints_main"] = ["Breaking Bad", "绝命毒师"]

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["bilingual_evidence"] is True

    def test_latin_only_not_bilingual(self):
        """Latin-only hints SHALL NOT be bilingual."""
        hint_pack = make_hint_pack(
            q_title="Breaking Bad",
            share_title="Breaking Bad Complete",
        )

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        assert result["bilingual_evidence"] is False


class TestDebugModeIntegration:
    """Tests for debug mode integration."""

    def test_debug_mode_includes_debug_response(self):
        """
        **Feature: tmdb-recognition-optimization, Property 22: Debug Mode Completeness**
        **Validates: Requirements 14.5**

        Debug mode SHALL include full debug response.
        """
        hint_pack = make_hint_pack()

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
                debug_mode=True,
            )
        )

        assert "debug" in result
        assert "hint_pack" in result["debug"]
        assert "decision_trace" in result["debug"]

    def test_non_debug_mode_no_debug_response(self):
        """Non-debug mode SHALL NOT include debug response."""
        hint_pack = make_hint_pack()

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
                debug_mode=False,
            )
        )

        assert "debug" not in result


class TestDecisionTraceIntegration:
    """Tests for decision trace integration."""

    def test_decision_trace_contains_stages(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Decision Trace Stages**
        **Validates: Requirements 14.2**

        Decision trace SHALL contain all pipeline stages.
        """
        hint_pack = make_hint_pack()

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        trace = result["decision_trace"]

        # Should contain start and stage markers
        assert any("start" in entry for entry in trace)
        assert any("evidence_level" in entry for entry in trace)
        assert any("collision_risk" in entry for entry in trace)

    @settings(max_examples=50)
    @given(
        count_mismatch=st.booleans(),
        collision_risky_title=st.sampled_from(["Up", "Her", "The Shawshank Redemption"]),
    )
    def test_context_reflects_inputs(self, count_mismatch: bool, collision_risky_title: str):
        """Context SHALL reflect input conditions."""
        hint_pack = make_hint_pack(
            q_title=collision_risky_title,
            count_mismatch=count_mismatch,
        )

        result = asyncio.run(
            resolve_share_to_tmdb_optimized(
                share_code="test12345",
                receive_code="",
                hint_pack=hint_pack,
            )
        )

        context = result["context"]

        # Count mismatch should be reflected
        assert context["count_mismatch"] == count_mismatch
