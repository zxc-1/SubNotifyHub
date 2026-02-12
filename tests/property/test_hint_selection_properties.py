"""Property-based tests for hint_selection module.

Tests:
- Property 3: Hint Selection Stability (Requirements 2.2, 2.3, 2.4)
- Property 4: Strict Year Extraction (Requirement 2.7)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.hint_selection import (
    select_hints,
    pick_primary_hint,
    compute_adaptive_hint_budget,
    extract_strict_year,
    should_force_stage_b,
    has_main_hint,
    rank_hints_by_strength,
    filter_weak_hints,
    build_hint_selection_result,
)


# =============================================================================
# Strategies
# =============================================================================

# Year strategy
year_strategy = st.integers(min_value=1990, max_value=2030)

# Hint strategy - non-empty strings
hint_strategy = st.text(
    alphabet=st.characters(
        whitelist_categories=("L", "N", "P", "Z"),
        whitelist_characters=" -_()[].",
    ),
    min_size=1,
    max_size=50,
).filter(lambda x: x.strip())

# CJK hint strategy - use actual CJK character range
cjk_hint_strategy = st.text(
    alphabet=st.characters(
        min_codepoint=0x4e00,
        max_codepoint=0x9fff,
    ),
    min_size=2,
    max_size=20,
).filter(lambda x: x.strip())

# Latin hint strategy
latin_hint_strategy = st.text(
    alphabet=st.characters(
        whitelist_categories=("Lu", "Ll"),  # Latin letters
    ),
    min_size=3,
    max_size=30,
).filter(lambda x: x.strip())

# Hint list strategy
hint_list_strategy = st.lists(hint_strategy, min_size=0, max_size=5)


# =============================================================================
# Property 3: Hint Selection Stability (Requirements 2.2, 2.3, 2.4)
# =============================================================================

class TestHintSelectionStability:
    """
    **Feature: tmdb-lookup-refactor, Property 3: Hint Selection Stability**
    **Validates: Requirements 2.2, 2.3, 2.4**
    
    For any hint pools (main, msg, extra), the hint selection function SHALL
    produce stable results - selecting the same hints in the same order for
    identical inputs.
    """
    
    @settings(max_examples=100)
    @given(
        hints_main=hint_list_strategy,
        hints_msg=hint_list_strategy,
        hints_extra=hint_list_strategy,
    )
    def test_select_hints_determinism(
        self,
        hints_main: List[str],
        hints_msg: List[str],
        hints_extra: List[str],
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 3: Hint Selection Stability**
        **Validates: Requirements 2.2, 2.3, 2.4**
        
        select_hints() produces deterministic results for same inputs.
        """
        # Build hints2 as union of all hints
        hints2 = list(set(hints_main + hints_msg + hints_extra))
        q_title = "Test Title"
        
        # Call twice with same inputs
        result1 = select_hints(hints_main, hints_msg, hints_extra, hints2, q_title)
        result2 = select_hints(hints_main, hints_msg, hints_extra, hints2, q_title)
        
        # Results should be identical
        assert result1 == result2, "Same inputs should produce same outputs"
    
    @settings(max_examples=100)
    @given(
        hints_main=hint_list_strategy,
        hints_msg=hint_list_strategy,
        hints_extra=hint_list_strategy,
    )
    def test_select_hints_order_stability(
        self,
        hints_main: List[str],
        hints_msg: List[str],
        hints_extra: List[str],
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 3: Hint Selection Stability**
        **Validates: Requirements 2.2, 2.3, 2.4**
        
        Selected hints maintain consistent order across calls.
        """
        hints2 = list(set(hints_main + hints_msg + hints_extra))
        q_title = "Test Title"
        
        # Call multiple times
        results = [
            select_hints(hints_main, hints_msg, hints_extra, hints2, q_title)
            for _ in range(3)
        ]
        
        # All results should have same order
        for i in range(1, len(results)):
            assert results[i][0] == results[0][0], "Hint order should be stable"
            assert results[i][1] == results[0][1], "Source mapping should be stable"
    
    @settings(max_examples=100)
    @given(
        hints=hint_list_strategy,
        strict_year=st.one_of(st.none(), year_strategy),
    )
    def test_pick_primary_hint_determinism(
        self,
        hints: List[str],
        strict_year: Optional[int],
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 3: Hint Selection Stability**
        **Validates: Requirements 2.2, 2.3, 2.4**
        
        pick_primary_hint() produces deterministic results.
        """
        assume(len(hints) > 0)
        
        # Build hint sources
        hint_sources = {h: "main" if i == 0 else "msg" for i, h in enumerate(hints)}
        
        # Call twice with same inputs
        result1 = pick_primary_hint(hints, hint_sources, strict_year)
        result2 = pick_primary_hint(hints, hint_sources, strict_year)
        
        # Results should be identical
        assert result1 == result2, "Same inputs should produce same outputs"
    
    @settings(max_examples=100)
    @given(
        hints_main=hint_list_strategy,
        hints_msg=hint_list_strategy,
    )
    def test_compute_adaptive_hint_budget_determinism(
        self,
        hints_main: List[str],
        hints_msg: List[str],
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 3: Hint Selection Stability**
        **Validates: Requirements 2.2, 2.3, 2.4**
        
        compute_adaptive_hint_budget() produces deterministic results.
        """
        hints2 = list(set(hints_main + hints_msg))
        
        # Call twice with same inputs
        result1 = compute_adaptive_hint_budget(hints_main, hints_msg, hints2)
        result2 = compute_adaptive_hint_budget(hints_main, hints_msg, hints2)
        
        # Results should be identical
        assert result1 == result2, "Same inputs should produce same outputs"


# =============================================================================
# Property 4: Strict Year Extraction (Requirement 2.7)
# =============================================================================

class TestStrictYearExtraction:
    """
    **Feature: tmdb-lookup-refactor, Property 4: Strict Year Extraction**
    **Validates: Requirements 2.7**
    
    For any CJK title containing an explicit year marker (e.g., "剧名(2025)"),
    the extraction function SHALL correctly identify and return the year.
    """
    
    @settings(max_examples=100)
    @given(
        cjk_title=cjk_hint_strategy,
        year=year_strategy,
    )
    def test_extract_strict_year_parentheses(
        self,
        cjk_title: str,
        year: int,
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 4: Strict Year Extraction**
        **Validates: Requirements 2.7**
        
        Extracts year from CJK title with parentheses: "剧名(2025)"
        """
        # Build hint with year in parentheses
        hint = f"{cjk_title}({year})"
        hints = [hint]
        
        result = extract_strict_year(hints)
        
        assert result == year, f"Should extract year {year} from '{hint}'"
    
    @settings(max_examples=100)
    @given(
        cjk_title=cjk_hint_strategy,
        year=year_strategy,
    )
    def test_extract_strict_year_fullwidth_parentheses(
        self,
        cjk_title: str,
        year: int,
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 4: Strict Year Extraction**
        **Validates: Requirements 2.7**
        
        Extracts year from CJK title with fullwidth parentheses: "剧名（2025）"
        """
        # Build hint with fullwidth parentheses
        hint = f"{cjk_title}（{year}）"
        hints = [hint]
        
        result = extract_strict_year(hints)
        
        assert result == year, f"Should extract year {year} from '{hint}'"
    
    @settings(max_examples=100)
    @given(
        latin_title=latin_hint_strategy,
        year=year_strategy,
    )
    def test_extract_strict_year_no_cjk(
        self,
        latin_title: str,
        year: int,
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 4: Strict Year Extraction**
        **Validates: Requirements 2.7**
        
        Does NOT extract year from Latin-only title (requires CJK).
        """
        # Build hint without CJK
        hint = f"{latin_title}({year})"
        hints = [hint]
        
        result = extract_strict_year(hints)
        
        # Should not extract year from Latin-only title
        assert result is None, f"Should not extract year from Latin title '{hint}'"
    
    @settings(max_examples=100)
    @given(
        cjk_title=cjk_hint_strategy,
    )
    def test_extract_strict_year_no_year(
        self,
        cjk_title: str,
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 4: Strict Year Extraction**
        **Validates: Requirements 2.7**
        
        Returns None when no year marker present.
        """
        hints = [cjk_title]
        
        result = extract_strict_year(hints)
        
        assert result is None, f"Should return None for title without year: '{cjk_title}'"
    
    @settings(max_examples=100)
    @given(
        cjk_title=cjk_hint_strategy,
        year=year_strategy,
    )
    def test_extract_strict_year_determinism(
        self,
        cjk_title: str,
        year: int,
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 4: Strict Year Extraction**
        **Validates: Requirements 2.7**
        
        extract_strict_year() produces deterministic results.
        """
        hint = f"{cjk_title}({year})"
        hints = [hint]
        
        # Call twice with same inputs
        result1 = extract_strict_year(hints)
        result2 = extract_strict_year(hints)
        
        assert result1 == result2, "Same inputs should produce same outputs"


# =============================================================================
# Hint Source Tests
# =============================================================================

class TestHintSources:
    """Tests for hint source tracking."""
    
    @settings(max_examples=100)
    @given(
        main_hint=hint_strategy,
        msg_hint=hint_strategy,
        extra_hint=hint_strategy,
    )
    def test_hint_sources_correct(
        self,
        main_hint: str,
        msg_hint: str,
        extra_hint: str,
    ):
        """Hint sources are correctly tracked."""
        assume(main_hint != msg_hint and msg_hint != extra_hint and main_hint != extra_hint)
        
        hints_main = [main_hint]
        hints_msg = [msg_hint]
        hints_extra = [extra_hint]
        hints2 = [main_hint, msg_hint, extra_hint]
        
        selected, sources = select_hints(hints_main, hints_msg, hints_extra, hints2, "Test")
        
        # Check sources are correct
        if main_hint in selected:
            assert sources.get(main_hint) == "main"
        if msg_hint in selected:
            assert sources.get(msg_hint) == "msg"
        if extra_hint in selected:
            assert sources.get(extra_hint) == "extra"
    
    @settings(max_examples=100)
    @given(
        hints=st.lists(hint_strategy, min_size=1, max_size=5, unique=True),
    )
    def test_has_main_hint_correct(
        self,
        hints: List[str],
    ):
        """has_main_hint() correctly detects main hints."""
        # All main sources
        sources_all_main = {h: "main" for h in hints}
        assert has_main_hint(sources_all_main) is True
        
        # All msg sources
        sources_all_msg = {h: "msg" for h in hints}
        assert has_main_hint(sources_all_msg) is False
        
        # Mixed sources (first is main, rest are msg)
        if len(hints) >= 1:
            sources_mixed = {hints[0]: "main"}
            for h in hints[1:]:
                sources_mixed[h] = "msg"
            assert has_main_hint(sources_mixed) is True


# =============================================================================
# Adaptive Budget Tests
# =============================================================================

class TestAdaptiveBudget:
    """Tests for adaptive hint budget computation."""
    
    def test_default_budget(self):
        """Default budget is 3."""
        result = compute_adaptive_hint_budget([], [], [])
        assert result == 3
    
    @settings(max_examples=100)
    @given(
        hint_count=st.integers(min_value=4, max_value=10),
    )
    def test_increased_budget_many_hints(self, hint_count: int):
        """Budget increases to 4 when many hints without main."""
        hints_msg = [f"msg_hint_{i}" for i in range(hint_count)]
        hints2 = hints_msg.copy()
        
        result = compute_adaptive_hint_budget([], hints_msg, hints2)
        
        assert result == 4, "Budget should be 4 for many hints without main"
    
    def test_budget_bounds(self):
        """Budget is always between 2 and 4."""
        # Various inputs
        test_cases = [
            ([], [], []),
            (["main1"], [], ["main1"]),
            ([], ["msg1", "msg2", "msg3", "msg4"], ["msg1", "msg2", "msg3", "msg4"]),
        ]
        
        for hints_main, hints_msg, hints2 in test_cases:
            result = compute_adaptive_hint_budget(hints_main, hints_msg, hints2)
            assert 2 <= result <= 4, f"Budget {result} out of bounds for {hints_main}, {hints_msg}"


# =============================================================================
# Bilingual Detection Tests
# =============================================================================

class TestBilingualDetection:
    """Tests for bilingual evidence detection."""
    
    def test_cjk_share_latin_main_forces_stage_b(self):
        """CJK share title with Latin main hints forces Stage-B."""
        hints_main = ["The.Movie.2024.1080p.mkv"]
        hints_msg = []
        share_title = "电影名称"
        
        result = should_force_stage_b(hints_main, hints_msg, share_title)
        
        assert result is True, "Should force Stage-B for CJK share + Latin main"
    
    def test_latin_only_no_force(self):
        """Latin-only content does not force Stage-B."""
        hints_main = ["The.Movie.2024.1080p.mkv"]
        hints_msg = []
        share_title = "The Movie"
        
        result = should_force_stage_b(hints_main, hints_msg, share_title)
        
        assert result is False, "Should not force Stage-B for Latin-only"
    
    def test_cjk_only_no_force(self):
        """CJK-only content does not force Stage-B."""
        # 使用纯 CJK 文件名，不包含 Latin 字符（如 .mkv）
        hints_main = ["电影名称"]
        hints_msg = []
        share_title = "电影名称"
        
        result = should_force_stage_b(hints_main, hints_msg, share_title)
        
        assert result is False, "Should not force Stage-B for CJK-only"


# =============================================================================
# Complete Result Tests
# =============================================================================

class TestBuildHintSelectionResult:
    """Tests for complete hint selection result building."""
    
    @settings(max_examples=100)
    @given(
        hints_main=hint_list_strategy,
        hints_msg=hint_list_strategy,
        hints_extra=hint_list_strategy,
    )
    def test_result_structure(
        self,
        hints_main: List[str],
        hints_msg: List[str],
        hints_extra: List[str],
    ):
        """Result contains all required fields."""
        hints2 = list(set(hints_main + hints_msg + hints_extra))
        
        result = build_hint_selection_result(
            hints_main, hints_msg, hints_extra, hints2, "Test Title", "Share Title"
        )
        
        # Check required fields
        assert "selected_hints" in result
        assert "hint_sources" in result
        assert "primary_hint" in result
        assert "strict_year" in result
        assert "force_stage_b" in result
        assert "has_main_hint" in result
        assert "hint_budget" in result
        
        # Check types
        assert isinstance(result["selected_hints"], list)
        assert isinstance(result["hint_sources"], dict)
        assert isinstance(result["primary_hint"], str)
        assert result["strict_year"] is None or isinstance(result["strict_year"], int)
        assert isinstance(result["force_stage_b"], bool)
        assert isinstance(result["has_main_hint"], bool)
        assert isinstance(result["hint_budget"], int)
    
    @settings(max_examples=100)
    @given(
        hints_main=hint_list_strategy,
        hints_msg=hint_list_strategy,
        hints_extra=hint_list_strategy,
    )
    def test_result_determinism(
        self,
        hints_main: List[str],
        hints_msg: List[str],
        hints_extra: List[str],
    ):
        """Result is deterministic for same inputs."""
        hints2 = list(set(hints_main + hints_msg + hints_extra))
        
        result1 = build_hint_selection_result(
            hints_main, hints_msg, hints_extra, hints2, "Test Title", "Share Title"
        )
        result2 = build_hint_selection_result(
            hints_main, hints_msg, hints_extra, hints2, "Test Title", "Share Title"
        )
        
        assert result1 == result2, "Same inputs should produce same outputs"
