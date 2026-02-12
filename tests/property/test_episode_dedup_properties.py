"""Property-based tests for episode deduplication module.

Tests:
- Best quality version selection (Requirement 20.1, 20.2)
- Episode coverage tracking (Requirement 20.4)
- Deduplication statistics (Requirement 20.3)
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.episode_dedup import (
    dedup_episodes_enhanced,
    select_best_quality_file,
    compute_episode_coverage,
    should_maintain_confidence,
    analyze_file_quality,
    get_dedup_summary,
    DedupResult,
    MIN_COVERAGE_RATIO,
)
from application.usecases.share_resolver.batch_group import (
    EpisodeFile,
    quality_score,
)


# =============================================================================
# Strategies
# =============================================================================

# Episode file strategy
def make_episode_file(episode: int, quality: str = "1080p", size: int = 1000000000) -> dict:
    """Create an episode file dict."""
    return {
        "name": f"Show.S01E{episode:02d}.{quality}.x264.mkv",
        "size": size,
    }


# Quality levels
quality_levels = ["480p", "720p", "1080p", "2160p"]

# File size strategy
file_size_strategy = st.integers(min_value=100000000, max_value=50000000000)

# Episode number strategy
episode_num_strategy = st.integers(min_value=1, max_value=24)


# =============================================================================
# Best Quality Selection Tests (Requirement 20.1, 20.2)
# =============================================================================

class TestBestQualitySelection:
    """Tests for best quality version selection."""
    
    def test_selects_higher_resolution(self):
        """
        **Feature: tmdb-recognition-optimization, Property 27: Episode Deduplication Correctness**
        **Validates: Requirements 20.1, 20.2**
        
        Higher resolution SHALL be preferred.
        """
        files = [
            {"name": "Show.S01E01.720p.mkv", "size": 1000000000},
            {"name": "Show.S01E01.1080p.mkv", "size": 1000000000},
            {"name": "Show.S01E01.480p.mkv", "size": 1000000000},
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        # Episode 1 should have 1080p version
        assert 1 in result.best_files
        assert "1080p" in result.best_files[1].name
    
    def test_selects_larger_file_same_quality(self):
        """Larger file SHALL be preferred when quality is same."""
        files = [
            {"name": "Show.S01E01.1080p.mkv", "size": 1000000000},
            {"name": "Show.S01E01.1080p.mkv", "size": 2000000000},
            {"name": "Show.S01E01.1080p.mkv", "size": 500000000},
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        # Episode 1 should have largest file
        assert 1 in result.best_files
        assert result.best_files[1].size == 2000000000
    
    @settings(max_examples=100)
    @given(
        ep1_quality=st.sampled_from(quality_levels),
        ep1_size=file_size_strategy,
        ep2_quality=st.sampled_from(quality_levels),
        ep2_size=file_size_strategy,
    )
    def test_quality_score_determines_best(
        self,
        ep1_quality: str,
        ep1_size: int,
        ep2_quality: str,
        ep2_size: int,
    ):
        """Quality score SHALL determine best file."""
        files = [
            {"name": f"Show.S01E01.{ep1_quality}.mkv", "size": ep1_size},
            {"name": f"Show.S01E01.{ep2_quality}.mkv", "size": ep2_size},
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        # Should have exactly one best file for episode 1
        assert 1 in result.best_files
        
        # Best file should have higher or equal quality score
        best = result.best_files[1]
        for f in files:
            best_score = (quality_score(best.name), best.size)
            other_score = (quality_score(f["name"]), f["size"])
            assert best_score >= other_score
    
    def test_duplicates_tracked(self):
        """Duplicate files SHALL be tracked."""
        files = [
            {"name": "Show.S01E01.1080p.mkv", "size": 2000000000},
            {"name": "Show.S01E01.720p.mkv", "size": 1000000000},
            {"name": "Show.S01E01.480p.mkv", "size": 500000000},
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        # Should have 2 duplicates
        assert result.dup_count == 2
        assert len(result.duplicates) == 2


class TestSelectBestQualityFile:
    """Tests for select_best_quality_file function."""
    
    def test_selects_best_from_list(self):
        """Best quality file SHALL be selected from list."""
        files = [
            {"name": "Movie.720p.mkv", "size": 1000000000},
            {"name": "Movie.1080p.mkv", "size": 2000000000},
            {"name": "Movie.480p.mkv", "size": 500000000},
        ]
        
        best = select_best_quality_file(files)
        
        assert best is not None
        assert "1080p" in best["name"]
    
    def test_empty_list_returns_none(self):
        """Empty list SHALL return None."""
        assert select_best_quality_file([]) is None
        assert select_best_quality_file(None) is None


# =============================================================================
# Episode Coverage Tests (Requirement 20.4)
# =============================================================================

class TestEpisodeCoverage:
    """Tests for episode coverage tracking."""
    
    def test_full_coverage(self):
        """
        **Feature: tmdb-recognition-optimization, Property 28: Episode Best Files Coverage**
        **Validates: Requirements 20.4**
        
        Full coverage SHALL be detected.
        """
        best_files = {
            1: EpisodeFile("S01E01.mkv", 1000),
            2: EpisodeFile("S01E02.mkv", 1000),
            3: EpisodeFile("S01E03.mkv", 1000),
        }
        expected = {1, 2, 3}
        
        result = compute_episode_coverage(best_files, expected)
        
        assert result["coverage_ratio"] == 1.0
        assert result["meets_threshold"] is True
        assert len(result["missing_episodes"]) == 0
    
    def test_partial_coverage(self):
        """Partial coverage SHALL be calculated correctly."""
        best_files = {
            1: EpisodeFile("S01E01.mkv", 1000),
            2: EpisodeFile("S01E02.mkv", 1000),
        }
        expected = {1, 2, 3, 4}
        
        result = compute_episode_coverage(best_files, expected)
        
        assert result["coverage_ratio"] == 0.5
        assert result["missing_episodes"] == [3, 4]
    
    def test_extra_episodes_tracked(self):
        """Extra episodes SHALL be tracked."""
        best_files = {
            1: EpisodeFile("S01E01.mkv", 1000),
            2: EpisodeFile("S01E02.mkv", 1000),
            5: EpisodeFile("S01E05.mkv", 1000),
        }
        expected = {1, 2}
        
        result = compute_episode_coverage(best_files, expected)
        
        assert result["extra_episodes"] == [5]
    
    @settings(max_examples=100)
    @given(
        actual_count=st.integers(min_value=0, max_value=24),
        expected_count=st.integers(min_value=1, max_value=24),
    )
    def test_coverage_ratio_bounds(self, actual_count: int, expected_count: int):
        """Coverage ratio SHALL be between 0 and 1."""
        best_files = {
            i: EpisodeFile(f"S01E{i:02d}.mkv", 1000)
            for i in range(1, actual_count + 1)
        }
        expected = set(range(1, expected_count + 1))
        
        result = compute_episode_coverage(best_files, expected)
        
        assert 0.0 <= result["coverage_ratio"] <= 1.0


class TestConfidenceMaintenance:
    """Tests for confidence maintenance."""
    
    def test_maintains_confidence_with_high_coverage(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Confidence Maintenance**
        **Validates: Requirements 20.4**
        
        Confidence SHALL be maintained with >= 75% coverage.
        """
        files = [
            make_episode_file(1, "1080p", 2000000000),
            make_episode_file(1, "720p", 1000000000),  # Duplicate
            make_episode_file(2, "1080p", 2000000000),
            make_episode_file(3, "1080p", 2000000000),
            make_episode_file(4, "1080p", 2000000000),
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        # 4 episodes out of 4 expected = 100% coverage
        assert should_maintain_confidence(result, 4) is True
    
    def test_loses_confidence_with_low_coverage(self):
        """Confidence SHALL be lost with < 75% coverage."""
        files = [
            make_episode_file(1, "1080p", 2000000000),
            make_episode_file(1, "720p", 1000000000),  # Duplicate
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        # 1 episode out of 10 expected = 10% coverage
        assert should_maintain_confidence(result, 10) is False
    
    def test_no_duplicates_maintains_confidence(self):
        """No duplicates SHALL maintain confidence."""
        files = [
            make_episode_file(1, "1080p", 2000000000),
            make_episode_file(2, "1080p", 2000000000),
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        assert result.dup_count == 0
        assert should_maintain_confidence(result, 10) is True


# =============================================================================
# Quality Analysis Tests
# =============================================================================

class TestQualityAnalysis:
    """Tests for quality analysis."""
    
    def test_sorts_by_quality(self):
        """Files SHALL be sorted by quality (best first)."""
        files = [
            {"name": "Show.S01E01.480p.mkv", "size": 500000000},
            {"name": "Show.S01E01.2160p.mkv", "size": 5000000000},
            {"name": "Show.S01E01.1080p.mkv", "size": 2000000000},
        ]
        
        result = analyze_file_quality(files)
        
        # First should be 2160p (highest quality)
        assert "2160p" in result[0].name
    
    def test_extracts_episode_info(self):
        """Episode info SHALL be extracted."""
        files = [
            {"name": "Show.S01E05.1080p.mkv", "size": 2000000000},
        ]
        
        result = analyze_file_quality(files)
        
        assert result[0].episode == 5
        assert result[0].season == 1


# =============================================================================
# Summary Function Tests
# =============================================================================

class TestDedupSummary:
    """Tests for deduplication summary."""
    
    def test_returns_complete_summary(self):
        """Summary SHALL contain all deduplication information."""
        files = [
            make_episode_file(1, "1080p", 2000000000),
            make_episode_file(1, "720p", 1000000000),
            make_episode_file(2, "1080p", 2000000000),
        ]
        
        result = get_dedup_summary(files, season_hint=1, expected_episode_count=3)
        
        assert "dedup_result" in result
        assert "coverage_info" in result
        assert "maintain_confidence" in result
        assert "quality_analysis" in result
    
    def test_coverage_info_when_expected_provided(self):
        """Coverage info SHALL be computed when expected count provided."""
        files = [
            make_episode_file(1, "1080p", 2000000000),
            make_episode_file(2, "1080p", 2000000000),
        ]
        
        result = get_dedup_summary(files, season_hint=1, expected_episode_count=4)
        
        assert result["coverage_info"] is not None
        assert result["coverage_info"]["coverage_ratio"] == 0.5
    
    def test_no_coverage_info_without_expected(self):
        """Coverage info SHALL be None without expected count."""
        files = [
            make_episode_file(1, "1080p", 2000000000),
        ]
        
        result = get_dedup_summary(files, season_hint=1)
        
        assert result["coverage_info"] is None


# =============================================================================
# Edge Cases
# =============================================================================

class TestEdgeCases:
    """Tests for edge cases."""
    
    def test_empty_files_list(self):
        """Empty files list SHALL be handled."""
        result = dedup_episodes_enhanced([], season_hint=1)
        
        assert len(result.best_files) == 0
        assert result.dup_count == 0
        assert result.total_files == 0
    
    def test_no_valid_episodes(self):
        """Files without valid episodes SHALL be handled."""
        files = [
            {"name": "random_file.mkv", "size": 1000000000},
            {"name": "another_file.mkv", "size": 2000000000},
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        assert len(result.best_files) == 0
    
    def test_mixed_valid_invalid_files(self):
        """Mixed valid/invalid files SHALL be handled."""
        files = [
            {"name": "Show.S01E01.1080p.mkv", "size": 2000000000},
            {"name": "random_file.mkv", "size": 1000000000},
            {"name": "Show.S01E02.1080p.mkv", "size": 2000000000},
        ]
        
        result = dedup_episodes_enhanced(files, season_hint=1)
        
        assert len(result.best_files) == 2
        assert 1 in result.best_files
        assert 2 in result.best_files
