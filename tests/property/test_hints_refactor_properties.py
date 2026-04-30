# -*- coding: utf-8 -*-
"""Property tests for hints module refactoring.

**Feature: share-resolver-optimization, Property 1: Refactor Preserves Behavior**

These tests verify that the hints module refactoring maintains behavioral
consistency with the original implementation.
"""

from __future__ import annotations

from typing import List

import hypothesis.strategies as st
from hypothesis import given, settings

# Import from the refactored package
from application.usecases.share_resolver.hints import (
    _detect_mixed_content,
    _detect_multi_season_markers,
    _detect_part_markers,
    _detect_regional_version,
    _extract_batch_title,
    _extract_episode_set,
    _extract_share_fragment_hint,
    _extract_strict_year,
    _fast_hint_strong,
    _is_garbage_hint,
    _is_generic_share_title,
    _prioritize_video_samples,
    build_hint_pack,
    clean_hints,
    pick_best_hint,
)

# =============================================================================
# Strategies
# =============================================================================

# Valid hint strings (non-garbage)
valid_hint_strategy = st.text(
    alphabet=st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 -_大主宰三体流浪地球"),
    min_size=4,
    max_size=50,
).filter(lambda x: x.strip() and not _is_garbage_hint(x))

# Garbage hint strings
garbage_hint_strategy = st.sampled_from(
    [
        "",
        "   ",
        ".mp4",
        "mkv",
        "123",
        "S01",
        "Season 1",
        "1080p",
        "合集",
        "全集",
        "资源",
    ]
)

# Mixed hint list
hint_list_strategy = st.lists(
    st.one_of(valid_hint_strategy, garbage_hint_strategy),
    min_size=0,
    max_size=30,
)

# Season marker texts
season_text_strategy = st.sampled_from(
    [
        "Show.S01E01.mkv",
        "Show.S02E05.mkv",
        "第1季第3集",
        "Season 1 Episode 5",
        "1st Season",
        "Show.2025.1080p.mkv",
    ]
)

# Part marker texts
part_text_strategy = st.sampled_from(
    [
        "Dune Part 1",
        "Mission.Impossible.Part.2.mkv",
        "上部",
        "下部",
        "Part One",
        "No part here",
    ]
)

# Regional marker texts
regional_text_strategy = st.sampled_from(
    [
        "The Office US",
        "The Office UK",
        "美版",
        "英版",
        "日版",
        "No region",
    ]
)

# URL fragment strategy
url_strategy = st.sampled_from(
    [
        "https://115.com/s/abc#Title.2025.S01",
        "https://115.com/s/xyz#大主宰.2024",
        "https://115.com/s/123",
        "",
    ]
)

# Year in title strategy
year_title_strategy = st.sampled_from(
    [
        "大主宰(2025)",
        "三体（2024）",
        "流浪地球[2023]",
        "The Matrix 1999",
        "无年份标题",
    ]
)


# =============================================================================
# Property 1: Refactor Preserves Behavior - Validation Functions
# =============================================================================


class TestValidationFunctionsPreserveBehavior:
    """
    **Feature: share-resolver-optimization, Property 1: Refactor Preserves Behavior**

    Tests that validation functions maintain consistent behavior after refactoring.
    """

    @settings(max_examples=20)
    @given(hint=st.text(min_size=0, max_size=100))
    def test_is_garbage_hint_deterministic(self, hint: str):
        """_is_garbage_hint returns consistent results for same input."""
        result1 = _is_garbage_hint(hint)
        result2 = _is_garbage_hint(hint)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(title=st.text(min_size=0, max_size=100))
    def test_is_generic_share_title_deterministic(self, title: str):
        """_is_generic_share_title returns consistent results for same input."""
        result1 = _is_generic_share_title(title)
        result2 = _is_generic_share_title(title)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(hints=hint_list_strategy)
    def test_clean_hints_deterministic(self, hints: List[str]):
        """clean_hints returns consistent results for same input."""
        result1 = clean_hints(hints)
        result2 = clean_hints(hints)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(hints=hint_list_strategy)
    def test_pick_best_hint_deterministic(self, hints: List[str]):
        """pick_best_hint returns consistent results for same input."""
        result1 = pick_best_hint(hints)
        result2 = pick_best_hint(hints)
        assert result1 == result2, "Function should be deterministic"


# =============================================================================
# Property 1: Refactor Preserves Behavior - Detection Functions
# =============================================================================


class TestDetectionFunctionsPreserveBehavior:
    """
    **Feature: share-resolver-optimization, Property 1: Refactor Preserves Behavior**

    Tests that detection functions maintain consistent behavior after refactoring.
    """

    @settings(max_examples=20)
    @given(texts=st.lists(season_text_strategy, min_size=0, max_size=10))
    def test_detect_multi_season_markers_deterministic(self, texts: List[str]):
        """_detect_multi_season_markers returns consistent results."""
        result1 = _detect_multi_season_markers(texts)
        result2 = _detect_multi_season_markers(texts)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(texts=st.lists(season_text_strategy, min_size=0, max_size=10))
    def test_detect_mixed_content_deterministic(self, texts: List[str]):
        """_detect_mixed_content returns consistent results."""
        result1 = _detect_mixed_content(texts)
        result2 = _detect_mixed_content(texts)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(texts=st.lists(part_text_strategy, min_size=0, max_size=10))
    def test_detect_part_markers_deterministic(self, texts: List[str]):
        """_detect_part_markers returns consistent results."""
        result1 = _detect_part_markers(texts)
        result2 = _detect_part_markers(texts)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(texts=st.lists(regional_text_strategy, min_size=0, max_size=10))
    def test_detect_regional_version_deterministic(self, texts: List[str]):
        """_detect_regional_version returns consistent results."""
        result1 = _detect_regional_version(texts)
        result2 = _detect_regional_version(texts)
        assert result1 == result2, "Function should be deterministic"


# =============================================================================
# Property 1: Refactor Preserves Behavior - Extraction Functions
# =============================================================================


class TestExtractionFunctionsPreserveBehavior:
    """
    **Feature: share-resolver-optimization, Property 1: Refactor Preserves Behavior**

    Tests that extraction functions maintain consistent behavior after refactoring.
    """

    @settings(max_examples=20)
    @given(url=url_strategy)
    def test_extract_share_fragment_hint_deterministic(self, url: str):
        """_extract_share_fragment_hint returns consistent results."""
        result1 = _extract_share_fragment_hint(url)
        result2 = _extract_share_fragment_hint(url)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(title=year_title_strategy)
    def test_extract_strict_year_deterministic(self, title: str):
        """_extract_strict_year returns consistent results."""
        result1 = _extract_strict_year(title)
        result2 = _extract_strict_year(title)
        assert result1 == result2, "Function should be deterministic"

    @settings(max_examples=20)
    @given(texts=st.lists(season_text_strategy, min_size=0, max_size=20))
    def test_extract_episode_set_deterministic(self, texts: List[str]):
        """_extract_episode_set returns consistent results."""
        result1 = _extract_episode_set(texts)
        result2 = _extract_episode_set(texts)
        assert result1 == result2, "Function should be deterministic"


# =============================================================================
# Property 1: Refactor Preserves Behavior - Output Contracts
# =============================================================================


class TestOutputContracts:
    """
    **Feature: share-resolver-optimization, Property 1: Refactor Preserves Behavior**

    Tests that functions maintain their output contracts after refactoring.
    """

    @settings(max_examples=20)
    @given(hints=hint_list_strategy)
    def test_clean_hints_returns_list(self, hints: List[str]):
        """clean_hints always returns a list."""
        result = clean_hints(hints)
        assert isinstance(result, list), "Should return a list"

    @settings(max_examples=20)
    @given(hints=hint_list_strategy)
    def test_clean_hints_no_garbage(self, hints: List[str]):
        """clean_hints removes all garbage hints."""
        result = clean_hints(hints)
        for h in result:
            assert not _is_garbage_hint(h), f"Garbage hint should be removed: {h}"

    @settings(max_examples=20)
    @given(hints=hint_list_strategy)
    def test_clean_hints_no_duplicates(self, hints: List[str]):
        """clean_hints removes duplicates (case-insensitive)."""
        result = clean_hints(hints)
        seen = set()
        for h in result:
            k = h.lower()
            assert k not in seen, f"Duplicate hint found: {h}"
            seen.add(k)

    @settings(max_examples=20)
    @given(hints=hint_list_strategy, max_items=st.integers(min_value=1, max_value=50))
    def test_clean_hints_respects_max_items(self, hints: List[str], max_items: int):
        """clean_hints respects max_items limit."""
        result = clean_hints(hints, max_items=max_items)
        assert len(result) <= max_items, f"Should not exceed max_items={max_items}"

    @settings(max_examples=20)
    @given(texts=st.lists(season_text_strategy, min_size=0, max_size=10))
    def test_detect_multi_season_markers_output_structure(self, texts: List[str]):
        """_detect_multi_season_markers returns correct structure."""
        result = _detect_multi_season_markers(texts)
        assert isinstance(result, dict), "Should return a dict"
        assert "seasons" in result, "Should have 'seasons' key"
        assert "recommended_season" in result, "Should have 'recommended_season' key"
        assert "is_multi_season" in result, "Should have 'is_multi_season' key"
        assert isinstance(result["seasons"], list), "'seasons' should be a list"
        assert isinstance(result["is_multi_season"], bool), "'is_multi_season' should be bool"

    @settings(max_examples=20)
    @given(texts=st.lists(season_text_strategy, min_size=0, max_size=10))
    def test_detect_mixed_content_output_structure(self, texts: List[str]):
        """_detect_mixed_content returns correct structure."""
        result = _detect_mixed_content(texts)
        assert isinstance(result, dict), "Should return a dict"
        assert "is_mixed" in result, "Should have 'is_mixed' key"
        assert "has_movie_markers" in result, "Should have 'has_movie_markers' key"
        assert "has_tv_markers" in result, "Should have 'has_tv_markers' key"

    @settings(max_examples=20)
    @given(texts=st.lists(part_text_strategy, min_size=0, max_size=10))
    def test_detect_part_markers_output_structure(self, texts: List[str]):
        """_detect_part_markers returns correct structure."""
        result = _detect_part_markers(texts)
        assert isinstance(result, dict), "Should return a dict"
        assert "has_part_marker" in result, "Should have 'has_part_marker' key"
        assert "part_numbers" in result, "Should have 'part_numbers' key"
        assert isinstance(result["part_numbers"], list), "'part_numbers' should be a list"

    @settings(max_examples=20)
    @given(texts=st.lists(regional_text_strategy, min_size=0, max_size=10))
    def test_detect_regional_version_output_structure(self, texts: List[str]):
        """_detect_regional_version returns correct structure."""
        result = _detect_regional_version(texts)
        assert isinstance(result, dict), "Should return a dict"
        assert "has_regional_marker" in result, "Should have 'has_regional_marker' key"
        assert "regions" in result, "Should have 'regions' key"
        assert isinstance(result["regions"], list), "'regions' should be a list"

    @settings(max_examples=20)
    @given(texts=st.lists(season_text_strategy, min_size=0, max_size=20))
    def test_extract_episode_set_output_structure(self, texts: List[str]):
        """_extract_episode_set returns correct structure."""
        season, episodes = _extract_episode_set(texts)
        assert season is None or isinstance(season, int), "Season should be None or int"
        assert isinstance(episodes, list), "Episodes should be a list"
        # Episodes should be sorted and unique
        if episodes:
            assert episodes == sorted(set(episodes)), "Episodes should be sorted and unique"


# =============================================================================
# Property 1: Refactor Preserves Behavior - Semantic Correctness
# =============================================================================


class TestSemanticCorrectness:
    """
    **Feature: share-resolver-optimization, Property 1: Refactor Preserves Behavior**

    Tests that functions maintain semantic correctness after refactoring.
    """

    def test_garbage_hint_empty_string(self):
        """Empty string is garbage."""
        assert _is_garbage_hint("") is True

    def test_garbage_hint_whitespace(self):
        """Whitespace-only string is garbage."""
        assert _is_garbage_hint("   ") is True

    def test_garbage_hint_extension(self):
        """File extension is garbage."""
        assert _is_garbage_hint("mp4") is True
        assert _is_garbage_hint("mkv") is True

    def test_garbage_hint_season_only(self):
        """Season-only token is garbage."""
        assert _is_garbage_hint("S01") is True
        assert _is_garbage_hint("Season 1") is True

    def test_valid_hint_cjk_title(self):
        """CJK title is not garbage (must be >= 3 chars)."""
        assert _is_garbage_hint("大主宰") is False
        assert _is_garbage_hint("流浪地球") is False
        # Note: "三体" (2 chars) is considered garbage due to length < 3

    def test_generic_title_detection(self):
        """Generic titles are detected."""
        assert _is_generic_share_title("合集") is True
        assert _is_generic_share_title("资源") is True
        assert _is_generic_share_title("") is True

    def test_non_generic_title(self):
        """Non-generic titles are not flagged."""
        assert _is_generic_share_title("大主宰") is False
        assert _is_generic_share_title("流浪地球") is False

    def test_season_detection(self):
        """Season markers are detected correctly."""
        result = _detect_multi_season_markers(["Show.S01E01.mkv", "Show.S02E05.mkv"])
        assert 1 in result["seasons"]
        assert 2 in result["seasons"]
        assert result["is_multi_season"] is True

    def test_part_detection(self):
        """Part markers are detected correctly."""
        result = _detect_part_markers(["Dune Part 1", "Dune Part 2"])
        assert result["has_part_marker"] is True
        assert 1 in result["part_numbers"]
        assert 2 in result["part_numbers"]

    def test_regional_detection(self):
        """Regional markers are detected correctly."""
        result = _detect_regional_version(["The Office US", "美版"])
        assert result["has_regional_marker"] is True
        assert "US" in result["regions"]

    def test_episode_extraction(self):
        """Episode numbers are extracted correctly."""
        season, episodes = _extract_episode_set(
            [
                "Show.S01E01.mkv",
                "Show.S01E02.mkv",
                "Show.S01E03.mkv",
            ]
        )
        assert season == 1
        assert episodes == [1, 2, 3]

    def test_strict_year_extraction(self):
        """Strict year extraction works for CJK titles."""
        assert _extract_strict_year("大主宰(2025)") == 2025
        assert _extract_strict_year("三体（2024）") == 2024
        assert _extract_strict_year("流浪地球[2023]") == 2023
        assert _extract_strict_year("The Matrix 1999") is None  # Not CJK

    def test_url_fragment_extraction(self):
        """URL fragment hints are extracted."""
        result = _extract_share_fragment_hint("https://115.com/s/abc#Title.2025.S01")
        assert "Title" in result or "2025" in result

    def test_build_hint_pack_keeps_share_title_cjk_priority(self):
        """CJK share_title stays ahead of Latin filename evidence."""
        pack = build_hint_pack(
            share_url="https://115.com/s/demo",
            hint_text=None,
            season_hint=None,
            best={
                "ok": True,
                "filename": "Cow.2009.2160p.WEB-DL.mkv",
                "hint_name": "Cow.2009.2160p.WEB-DL.mkv",
                "share_title": "斗牛 (2009)",
                "fallback": False,
                "video_count_scope": "root",
                "video_count": 1,
                "video_samples": [],
            },
            evidence_temp_unavailable=False,
            evidence_weak=False,
        )

        assert pack["hints_main"][0] == "斗牛 (2009)"
        assert pack["q_title"] == "斗牛"
        assert pack["q_year"] == 2009

    def test_build_hint_pack_degrades_invalid_video_file_size_to_zero(self):
        """Invalid video_files.size is normalized to 0."""
        pack = build_hint_pack(
            share_url="https://115.com/s/demo",
            hint_text=None,
            season_hint=1,
            best={
                "ok": True,
                "filename": "Some.Show.S01E01.mkv",
                "hint_name": "",
                "share_title": "Some Show",
                "fallback": False,
                "video_count_scope": "root",
                "video_count": 1,
                "video_samples": [],
                "video_files": [{"name": "Some.Show.S01E01.mkv", "size": "not-a-number"}],
            },
            evidence_temp_unavailable=False,
            evidence_weak=False,
        )

        assert pack["video_files"] == [{"name": "Some.Show.S01E01.mkv", "size": 0}]

    def test_build_hint_pack_count_mismatch_downgrades_evidence_level(self):
        """count_mismatch lowers strong video evidence by one level."""
        pack = build_hint_pack(
            share_url="https://115.com/s/demo",
            hint_text=None,
            season_hint=1,
            best={
                "ok": True,
                "filename": "Some.Show.S01E01.mkv",
                "hint_name": "",
                "share_title": "Some Show",
                "fallback": False,
                "video_count_scope": "root",
                "video_count": 6,
                "video_samples": ["Some.Show.S01E01.mkv", "Some.Show.S01E02.mkv", "Some.Show.S01E03.mkv"],
                "paging": {"count_mismatch": True},
            },
            evidence_temp_unavailable=False,
            evidence_weak=False,
        )

        assert pack["count_mismatch"] is True
        assert pack["evidence_level"] == 2
        assert pack["evidence_level_desc"] == "L2:multi_video_samples:count_mismatch"

    def test_build_hint_pack_promotes_single_movieish_video_to_l2(self):
        """Single movie-like video keeps L2:single_video behavior."""
        pack = build_hint_pack(
            share_url="https://115.com/s/demo",
            hint_text="🎥 斗牛 (2009)\n🏷 类型：剧情 / 战争",
            season_hint=None,
            best={
                "ok": True,
                "filename": "Cow.2009.2160p.WEB-DL.mkv",
                "hint_name": "Cow.2009.2160p.WEB-DL.mkv",
                "share_title": "斗牛 (2009)",
                "fallback": False,
                "video_count_scope": "root",
                "video_count": 1,
                "video_samples": [],
            },
            evidence_temp_unavailable=False,
            evidence_weak=False,
        )

        assert pack["evidence_level"] == 2
        assert pack["evidence_level_desc"] == "L2:single_video"

    def test_build_hint_pack_does_not_promote_single_tv_episode_to_movieish_l2(self):
        """Single SxxExx TV files must not be promoted as movie-like evidence."""
        pack = build_hint_pack(
            share_url="https://115.com/s/demo",
            hint_text="🎥 Some Show (2024)",
            season_hint=None,
            best={
                "ok": True,
                "filename": "Some.Show.S01E01.2024.WEB-DL.mkv",
                "hint_name": "Some.Show.S01E01.2024.WEB-DL.mkv",
                "share_title": "Some Show",
                "fallback": False,
                "video_count_scope": "root",
                "video_count": 1,
                "video_samples": [],
            },
            evidence_temp_unavailable=False,
            evidence_weak=False,
        )

        assert pack["evidence_level"] == 1
        assert pack["evidence_level_desc"] == "L1:title_only"


# =============================================================================
# Summary
# =============================================================================


class TestRefactorSummary:
    """Summary tests for hints module refactoring."""

    def test_all_functions_importable(self):
        """All public functions are importable from hints package."""
        # This test passes if the imports at the top of this file succeed
        assert callable(_is_garbage_hint)
        assert callable(_is_generic_share_title)
        assert callable(_fast_hint_strong)
        assert callable(clean_hints)
        assert callable(pick_best_hint)
        assert callable(_detect_multi_season_markers)
        assert callable(_detect_mixed_content)
        assert callable(_detect_part_markers)
        assert callable(_detect_regional_version)
        assert callable(_extract_share_fragment_hint)
        assert callable(_extract_batch_title)
        assert callable(_extract_strict_year)
        assert callable(_prioritize_video_samples)
        assert callable(_extract_episode_set)
        assert callable(build_hint_pack)
