"""Property-based tests for candidate_merge module.

Tests:
- Property 5: Candidate Merge Idempotence (Requirements 3.2, 3.3)
- Property 6: Candidate Merge Commutativity (Requirement 3.2)
- Property 7: Top-1 Consensus Correctness (Requirement 3.5)
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Tuple

import pytest
from hypothesis import given, strategies as st, settings, assume, HealthCheck

from application.usecases.share_resolver.candidate_merge import (
    merge_candidates,
    inject_seeds,
    compute_top1_consensus,
    attach_top1_support,
    apply_evidence_fusion,
    build_candidate_list,
    merge_and_score,
)


# =============================================================================
# Strategies
# =============================================================================

# TMDB ID strategy
tmdb_id_strategy = st.integers(min_value=1, max_value=999999)

# Media type strategy
media_type_strategy = st.sampled_from(["tv", "movie"])

# Score strategy
score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)

# Coverage strategy
coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)

# Title strategy
title_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P", "Z")),
    min_size=1,
    max_size=50,
).filter(lambda x: x.strip())

# Hint strategy
hint_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N")),
    min_size=3,
    max_size=30,
).filter(lambda x: x.strip())

# Source strategy
source_strategy = st.sampled_from(["main", "msg", "extra"])


# Candidate strategy
@st.composite
def candidate_strategy(draw):
    """Generate a valid TMDB candidate dict."""
    return {
        "id": draw(tmdb_id_strategy),
        "tmdb_id": draw(tmdb_id_strategy),
        "media_type": draw(media_type_strategy),
        "title": draw(title_strategy),
        "name": draw(title_strategy),
        "score": draw(score_strategy),
        "coverage": draw(coverage_strategy),
    }


# Search result strategy (for gmap values)
@st.composite
def search_result_strategy(draw):
    """Generate a TMDB search result dict."""
    num_results = draw(st.integers(min_value=0, max_value=5))
    results = [draw(candidate_strategy()) for _ in range(num_results)]
    return {"results": results}


# Gmap strategy
@st.composite
def gmap_strategy(draw, min_hints=1, max_hints=4):
    """Generate a gmap dict (hint -> search result)."""
    num_hints = draw(st.integers(min_value=min_hints, max_value=max_hints))
    hints = [draw(hint_strategy) for _ in range(num_hints)]
    # Ensure unique hints
    hints = list(set(hints))
    if len(hints) < min_hints:
        hints = [f"hint_{i}" for i in range(min_hints)]
    
    gmap = {}
    for h in hints:
        gmap[h] = draw(search_result_strategy())
    
    return gmap


# Hint sources strategy
@st.composite
def hint_sources_strategy(draw, hints: List[str]):
    """Generate hint sources dict for given hints."""
    return {h: draw(source_strategy) for h in hints}


# =============================================================================
# Property 5: Candidate Merge Idempotence (Requirements 3.2, 3.3)
# =============================================================================

class TestCandidateMergeIdempotence:
    """
    **Feature: tmdb-lookup-refactor, Property 5: Candidate Merge Idempotence**
    **Validates: Requirements 3.2, 3.3**
    
    For any set of candidates, merging the same candidates twice SHALL
    produce the same result as merging once.
    """
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_merge_idempotence(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 5: Candidate Merge Idempotence**
        **Validates: Requirements 3.2, 3.3**
        
        Merging same candidates twice produces same result.
        """
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # First merge
        merged1 = merge_candidates(gmap, hints, hint_sources)
        
        # Second merge with same inputs
        merged2 = merge_candidates(gmap, hints, hint_sources)
        
        # Results should be identical
        assert set(merged1.keys()) == set(merged2.keys()), "Keys should match"
        
        for key in merged1:
            c1 = merged1[key]
            c2 = merged2[key]
            assert c1.get("_support_count") == c2.get("_support_count"), \
                f"Support count mismatch for {key}"
            assert c1.get("_support_weight") == c2.get("_support_weight"), \
                f"Support weight mismatch for {key}"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_merge_determinism(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 5: Candidate Merge Idempotence**
        **Validates: Requirements 3.2, 3.3**
        
        Multiple merges produce deterministic results.
        """
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Merge multiple times
        results = [
            merge_candidates(gmap, hints, hint_sources)
            for _ in range(3)
        ]
        
        # All results should be identical
        for i in range(1, len(results)):
            assert set(results[i].keys()) == set(results[0].keys())
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_inject_seeds_idempotence(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 5: Candidate Merge Idempotence**
        **Validates: Requirements 3.2, 3.3**
        
        Injecting same seeds twice doesn't change result.
        """
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Generate seeds
        num_seeds = data.draw(st.integers(min_value=0, max_value=3))
        seeds = [data.draw(candidate_strategy()) for _ in range(num_seeds)]
        
        # Merge and inject once
        merged1 = merge_candidates(gmap, hints, hint_sources)
        inject_seeds(merged1, seeds)
        keys_after_first = set(merged1.keys())
        
        # Inject same seeds again
        inject_seeds(merged1, seeds)
        keys_after_second = set(merged1.keys())
        
        # Keys should be same (no duplicates added)
        assert keys_after_first == keys_after_second


# =============================================================================
# Property 6: Candidate Merge Commutativity (Requirement 3.2)
# =============================================================================

class TestCandidateMergeCommutativity:
    """
    **Feature: tmdb-lookup-refactor, Property 6: Candidate Merge Commutativity**
    **Validates: Requirements 3.2**
    
    For any set of hints with candidates, the order in which hints are
    processed SHALL NOT affect the final merged result.
    """
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_hint_order_independence(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 6: Candidate Merge Commutativity**
        **Validates: Requirements 3.2**
        
        Hint processing order doesn't affect merged candidates.
        """
        gmap = data.draw(gmap_strategy(min_hints=2, max_hints=4))
        hints = list(gmap.keys())
        assume(len(hints) >= 2)
        
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Merge with original order
        merged1 = merge_candidates(gmap, hints, hint_sources)
        
        # Merge with reversed order
        reversed_hints = list(reversed(hints))
        merged2 = merge_candidates(gmap, reversed_hints, hint_sources)
        
        # Same candidates should be present
        assert set(merged1.keys()) == set(merged2.keys()), \
            "Same candidates should be merged regardless of order"
        
        # Support counts should be same
        for key in merged1:
            c1 = merged1[key]
            c2 = merged2[key]
            assert c1.get("_support_count") == c2.get("_support_count"), \
                f"Support count should be same for {key}"
            assert c1.get("_support_weight") == c2.get("_support_weight"), \
                f"Support weight should be same for {key}"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_shuffled_order_same_result(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 6: Candidate Merge Commutativity**
        **Validates: Requirements 3.2**
        
        Any permutation of hints produces same merged result.
        """
        gmap = data.draw(gmap_strategy(min_hints=2, max_hints=4))
        hints = list(gmap.keys())
        assume(len(hints) >= 2)
        
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Merge with original order
        merged_original = merge_candidates(gmap, hints, hint_sources)
        
        # Shuffle hints
        import random
        shuffled = hints.copy()
        random.shuffle(shuffled)
        
        # Merge with shuffled order
        merged_shuffled = merge_candidates(gmap, shuffled, hint_sources)
        
        # Results should be equivalent
        assert set(merged_original.keys()) == set(merged_shuffled.keys())
        
        for key in merged_original:
            assert merged_original[key].get("_support_count") == \
                   merged_shuffled[key].get("_support_count")


# =============================================================================
# Property 7: Top-1 Consensus Correctness (Requirement 3.5)
# =============================================================================

class TestTop1ConsensusCorrectness:
    """
    **Feature: tmdb-lookup-refactor, Property 7: Top-1 Consensus Correctness**
    **Validates: Requirements 3.5**
    
    For any merged candidate pool, the top-1 support metrics SHALL correctly
    reflect how many hints have that candidate as their top-1 result.
    """
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_top1_count_correctness(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 7: Top-1 Consensus Correctness**
        **Validates: Requirements 3.5**
        
        Top-1 support count matches actual top-1 occurrences.
        """
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Compute top-1 consensus
        top1_by_hint = compute_top1_consensus(gmap, hint_sources)
        
        # Merge candidates
        merged = merge_candidates(gmap, hints, hint_sources)
        
        # Attach top-1 support
        attach_top1_support(merged, top1_by_hint, hint_sources)
        
        # Verify counts
        for (tid, mt), d in merged.items():
            expected_count = sum(
                1 for h, (t0, mt0) in top1_by_hint.items()
                if int(t0) == int(tid) and str(mt0).lower() == str(mt).lower()
            )
            actual_count = d.get("_top1_support_count", 0)
            
            assert actual_count == expected_count, \
                f"Top-1 count mismatch for ({tid}, {mt}): expected {expected_count}, got {actual_count}"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_top1_weight_correctness(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 7: Top-1 Consensus Correctness**
        **Validates: Requirements 3.5**
        
        Top-1 support weight correctly reflects main vs msg hints.
        """
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Compute top-1 consensus
        top1_by_hint = compute_top1_consensus(gmap, hint_sources)
        
        # Merge candidates
        merged = merge_candidates(gmap, hints, hint_sources)
        
        # Attach top-1 support
        attach_top1_support(merged, top1_by_hint, hint_sources)
        
        # Verify weights
        for (tid, mt), d in merged.items():
            expected_weight = 0
            expected_main = 0
            
            for h, (t0, mt0) in top1_by_hint.items():
                if int(t0) == int(tid) and str(mt0).lower() == str(mt).lower():
                    src = hint_sources.get(h, "msg")
                    if src == "main":
                        expected_weight += 2
                        expected_main += 1
                    else:
                        expected_weight += 1
            
            actual_weight = d.get("_top1_support_weight", 0)
            actual_main = d.get("_top1_support_main", 0)
            
            assert actual_weight == expected_weight, \
                f"Top-1 weight mismatch for ({tid}, {mt})"
            assert actual_main == expected_main, \
                f"Top-1 main count mismatch for ({tid}, {mt})"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_top1_determinism(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 7: Top-1 Consensus Correctness**
        **Validates: Requirements 3.5**
        
        Top-1 consensus computation is deterministic.
        """
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Compute multiple times
        results = [
            compute_top1_consensus(gmap, hint_sources)
            for _ in range(3)
        ]
        
        # All results should be identical
        for i in range(1, len(results)):
            assert results[i] == results[0], "Top-1 consensus should be deterministic"


# =============================================================================
# Evidence Fusion Tests
# =============================================================================

class TestEvidenceFusion:
    """Tests for evidence fusion scoring."""
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_fusion_determinism(self, data):
        """Evidence fusion produces deterministic results."""
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Merge and score twice
        result1 = merge_and_score(gmap, hints, hint_sources)
        result2 = merge_and_score(gmap, hints, hint_sources)
        
        # Results should be identical
        assert len(result1) == len(result2)
        
        for c1, c2 in zip(result1, result2):
            assert c1.get("tmdb_id") == c2.get("tmdb_id")
            assert c1.get("_fused_score") == c2.get("_fused_score")
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_fusion_score_bounds(self, data):
        """Fused scores are bounded [0, 1]."""
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        result = merge_and_score(gmap, hints, hint_sources)
        
        for c in result:
            fused = c.get("_fused_score")
            if fused is not None:
                assert 0.0 <= fused <= 1.0, f"Fused score {fused} out of bounds"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_fusion_sorted_descending(self, data):
        """Result list is sorted by fused score descending."""
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        result = merge_and_score(gmap, hints, hint_sources)
        
        if len(result) >= 2:
            for i in range(len(result) - 1):
                # Use float() to handle None properly
                fused_i = result[i].get("_fused_score")
                fused_j = result[i + 1].get("_fused_score")
                score_i = float(fused_i if fused_i is not None else result[i].get("score") or 0)
                score_j = float(fused_j if fused_j is not None else result[i + 1].get("score") or 0)
                assert score_i >= score_j, "Results should be sorted descending"


# =============================================================================
# Seed Injection Tests
# =============================================================================

class TestSeedInjection:
    """Tests for seed candidate injection."""
    
    @settings(max_examples=100, suppress_health_check=[HealthCheck.large_base_example])
    @given(data=st.data())
    def test_seeds_marked_correctly(self, data):
        """Injected seeds are marked with _seed flag."""
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        # Generate unique seeds (not in gmap results)
        seeds = []
        existing_ids = set()
        for h, g in gmap.items():
            for c in g.get("results", []):
                existing_ids.add(c.get("id"))
        
        # Use simple seed generation
        for i in range(3):
            seed_id = 900000 + i  # Use high IDs unlikely to conflict
            while seed_id in existing_ids:
                seed_id += 1
            seeds.append({
                "id": seed_id,
                "tmdb_id": seed_id,
                "media_type": "movie",
                "title": f"Seed {i}",
                "name": f"Seed {i}",
                "score": 0.5,
                "coverage": 0.5,
                "_seed_reason": "test_seed",
            })
            existing_ids.add(seed_id)
        
        # Merge and inject
        merged = merge_candidates(gmap, hints, hint_sources)
        inject_seeds(merged, seeds)
        
        # Check seeds are marked
        for s in seeds:
            key = (s["id"], s["media_type"])
            if key in merged:
                assert merged[key].get("_seed") == 1, "Seed should be marked"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_seeds_zero_support(self, data):
        """New seeds start with zero support."""
        # Create empty gmap
        gmap = {}
        hints = []
        hint_sources = {}
        
        # Generate seeds
        seeds = [data.draw(candidate_strategy()) for _ in range(3)]
        for i, s in enumerate(seeds):
            s["id"] = 1000 + i  # Ensure unique
            s["tmdb_id"] = s["id"]
        
        # Merge (empty) and inject
        merged = merge_candidates(gmap, hints, hint_sources)
        inject_seeds(merged, seeds)
        
        # Check seeds have zero support
        for s in seeds:
            key = (s["id"], s["media_type"])
            if key in merged:
                assert merged[key].get("_support_count", 0) == 0
                assert merged[key].get("_support_weight", 0) == 0


# =============================================================================
# Complete Pipeline Tests
# =============================================================================

class TestCompletePipeline:
    """Tests for complete merge_and_score pipeline."""
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_pipeline_with_seeds(self, data):
        """Complete pipeline works with seeds."""
        gmap = data.draw(gmap_strategy())
        hints = list(gmap.keys())
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        seeds = [data.draw(candidate_strategy()) for _ in range(2)]
        
        result = merge_and_score(gmap, hints, hint_sources, seeds)
        
        # Result should be a list
        assert isinstance(result, list)
        
        # All items should be dicts
        for c in result:
            assert isinstance(c, dict)
            assert "tmdb_id" in c or "id" in c
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_pipeline_empty_gmap(self, data):
        """Pipeline handles empty gmap."""
        gmap = {}
        hints = []
        hint_sources = {}
        
        result = merge_and_score(gmap, hints, hint_sources)
        
        assert result == []
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_pipeline_empty_results(self, data):
        """Pipeline handles gmap with empty results."""
        hints = [data.draw(hint_strategy) for _ in range(3)]
        gmap = {h: {"results": []} for h in hints}
        hint_sources = data.draw(hint_sources_strategy(hints))
        
        result = merge_and_score(gmap, hints, hint_sources)
        
        assert result == []
