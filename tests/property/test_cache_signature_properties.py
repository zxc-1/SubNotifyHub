"""Property-based tests for cache signature validation.

Tests:
- Property 11: Cache Signature Content-Hash Validation (Requirements 7.2)
- Property 12: Cache Signature Mismatch Downgrade (Requirements 7.3)
"""

from __future__ import annotations

import asyncio
import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.signatures import (
    compute_share_file_sig_v1,
    compute_share_file_sig_v2,
    compute_share_file_sig,
)
from application.usecases.share_resolver.cache import (
    resolve_from_caches_initial,
    resolve_from_caches_with_sig,
)


# =============================================================================
# Strategies
# =============================================================================

share_code_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N")),
    min_size=6,
    max_size=20,
)

receive_code_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("N",)),
    min_size=4,
    max_size=8,
)

filename_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P")),
    min_size=5,
    max_size=50,
).map(lambda s: s + ".mkv")

file_id_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("N",)),
    min_size=10,
    max_size=20,
)

file_size_strategy = st.integers(min_value=100_000_000, max_value=50_000_000_000)

video_count_strategy = st.integers(min_value=1, max_value=100)

dir_path_strategy = st.lists(
    st.text(
        alphabet=st.characters(whitelist_categories=("L", "N")),
        min_size=1,
        max_size=20,
    ),
    min_size=0,
    max_size=5,
)

title_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P")),
    min_size=3,
    max_size=50,
)


def make_best_dict(
    filename: str = "test.mkv",
    best_file_id: str = "12345678901234567890",
    best_size: int = 1_000_000_000,
    video_count: int = 1,
    share_title: str = "Test Share",
    hint_name: str = "Test Hint",
    dir_path: list | None = None,
    fallback: bool = False,
) -> dict:
    """Create a best dict for testing."""
    return {
        "filename": filename,
        "best_file_id": best_file_id,
        "best_size": best_size,
        "video_count": video_count,
        "share_title": share_title,
        "hint_name": hint_name,
        "dir_path": dir_path or [],
        "fallback": fallback,
    }


def make_cached_strong(
    tmdb_id: int = 12345,
    media_type: str = "movie",
    title: str = "Test Movie",
    year: int = 2024,
    file_sig: str = "",
    confidence: float = 0.95,
    strength: str = "strong",
) -> dict:
    """Create a cached strong mapping for testing."""
    return {
        "tmdb_id": tmdb_id,
        "media_type": media_type,
        "title": title,
        "year": year,
        "file_sig": file_sig,
        "confidence": confidence,
        "strength": strength,
        "season": None,
    }


# =============================================================================
# Property 11: Cache Signature Content-Hash Validation
# =============================================================================

class TestCacheSignatureContentHash:
    """
    **Feature: share-resolver-optimization, Property 11: Cache Signature Content-Hash Validation**
    **Validates: Requirements 7.2**
    
    For any v2 signature comparison, only the content-hash portion SHALL be
    compared, ignoring filename changes.
    """
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
        best_file_id=file_id_strategy,
        best_size=file_size_strategy,
        video_count=video_count_strategy,
    )
    def test_v2_content_hash_ignores_filename(
        self,
        share_code: str,
        receive_code: str,
        best_file_id: str,
        best_size: int,
        video_count: int,
    ):
        """
        **Feature: share-resolver-optimization, Property 11: Cache Signature Content-Hash Validation**
        **Validates: Requirements 7.2**
        
        v2 signatures with same content but different filenames SHALL have
        the same content-hash portion.
        """
        assume(share_code.strip() and receive_code.strip() and best_file_id.strip())
        
        # Create two best dicts with same content but different filenames
        best1 = make_best_dict(
            filename="Original.Name.2024.1080p.BluRay.mkv",
            best_file_id=best_file_id,
            best_size=best_size,
            video_count=video_count,
            share_title="Original Share Title",
            hint_name="Original Hint",
        )
        
        best2 = make_best_dict(
            filename="Renamed.File.2024.1080p.BluRay.mkv",  # Different filename
            best_file_id=best_file_id,  # Same file ID
            best_size=best_size,  # Same size
            video_count=video_count,  # Same count
            share_title="Renamed Share Title",  # Different title
            hint_name="Renamed Hint",  # Different hint
        )
        
        sig1 = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best1,
        )
        
        sig2 = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best2,
        )
        
        # Both should be v2 format
        assert sig1.startswith("v2:")
        assert sig2.startswith("v2:")
        
        # Extract content-hash (second part)
        content_hash1 = sig1.split(":")[1]
        content_hash2 = sig2.split(":")[1]
        
        # Content hashes should be identical
        assert content_hash1 == content_hash2, (
            f"Content hashes should match when only filename/title changes: "
            f"{content_hash1} != {content_hash2}"
        )
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
        best_file_id1=file_id_strategy,
        best_file_id2=file_id_strategy,
        best_size=file_size_strategy,
    )
    def test_v2_content_hash_differs_on_file_id_change(
        self,
        share_code: str,
        receive_code: str,
        best_file_id1: str,
        best_file_id2: str,
        best_size: int,
    ):
        """Different file IDs should produce different content hashes."""
        assume(share_code.strip() and receive_code.strip())
        assume(best_file_id1.strip() and best_file_id2.strip())
        assume(best_file_id1 != best_file_id2)
        
        best1 = make_best_dict(best_file_id=best_file_id1, best_size=best_size)
        best2 = make_best_dict(best_file_id=best_file_id2, best_size=best_size)
        
        sig1 = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best1,
        )
        
        sig2 = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best2,
        )
        
        content_hash1 = sig1.split(":")[1]
        content_hash2 = sig2.split(":")[1]
        
        assert content_hash1 != content_hash2, (
            f"Content hashes should differ when file ID changes"
        )
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
        best_size1=file_size_strategy,
        best_size2=file_size_strategy,
    )
    def test_v2_content_hash_differs_on_size_change(
        self,
        share_code: str,
        receive_code: str,
        best_size1: int,
        best_size2: int,
    ):
        """Different file sizes should produce different content hashes."""
        assume(share_code.strip() and receive_code.strip())
        assume(best_size1 != best_size2)
        
        best1 = make_best_dict(best_size=best_size1)
        best2 = make_best_dict(best_size=best_size2)
        
        sig1 = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best1,
        )
        
        sig2 = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best2,
        )
        
        content_hash1 = sig1.split(":")[1]
        content_hash2 = sig2.split(":")[1]
        
        assert content_hash1 != content_hash2, (
            f"Content hashes should differ when file size changes"
        )


# =============================================================================
# Property 12: Cache Signature Mismatch Downgrade
# =============================================================================

class TestCacheSignatureMismatchDowngrade:
    """
    **Feature: share-resolver-optimization, Property 12: Cache Signature Mismatch Downgrade**
    **Validates: Requirements 7.3**
    
    For any strong cached mapping where file_sig validation fails, the mapping
    SHALL be downgraded to weak and resolution SHALL continue.
    """
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_sig_mismatch_downgrades_to_weak(
        self,
        share_code: str,
        receive_code: str,
    ):
        """
        **Feature: share-resolver-optimization, Property 12: Cache Signature Mismatch Downgrade**
        **Validates: Requirements 7.3**
        
        When signature mismatches, strong mapping SHALL be downgraded to weak.
        """
        assume(share_code.strip() and receive_code.strip())
        
        # Create a cached strong mapping with a v2 signature
        old_sig = "v2:old_content_hash_12345:old_hint_hash_67890"
        cached_strong = make_cached_strong(file_sig=old_sig)
        
        # Create a different current signature
        new_sig = "v2:new_content_hash_99999:new_hint_hash_11111"
        
        decision_trace = []
        
        result, new_strong, new_weak, sig_mismatch = asyncio.run(resolve_from_caches_with_sig(
            cached_strong=cached_strong,
            cached_weak=None,
            share_code=share_code,
            receive_code=receive_code,
            file_sig=new_sig,
            best={},
            share_title="Test",
            filename="test.mkv",
            hint_name="Test",
            decision_trace=decision_trace,
        ))
        
        # Should return no hit (continue resolution)
        assert result is None, "Mismatched signature should not return cache hit"
        
        # Should downgrade strong to weak
        assert new_strong is None, "Strong mapping should be cleared"
        assert new_weak is not None, "Weak mapping should be set"
        assert new_weak.get("tmdb_id") == cached_strong["tmdb_id"]
        
        # Should indicate mismatch
        assert sig_mismatch is True
        assert "cache_sig_mismatch" in decision_trace
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_sig_match_returns_cache_hit(
        self,
        share_code: str,
        receive_code: str,
    ):
        """Matching signature should return cache hit."""
        assume(share_code.strip() and receive_code.strip())
        
        # Create best dict and compute signature
        best = make_best_dict()
        sig = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best,
        )
        
        # Create cached strong with same signature
        cached_strong = make_cached_strong(file_sig=sig)
        
        decision_trace = []
        
        result, new_strong, new_weak, sig_mismatch = asyncio.run(resolve_from_caches_with_sig(
            cached_strong=cached_strong,
            cached_weak=None,
            share_code=share_code,
            receive_code=receive_code,
            file_sig=sig,
            best=best,
            share_title="Test",
            filename="test.mkv",
            hint_name="Test",
            decision_trace=decision_trace,
        ))
        
        # Should return cache hit
        assert result is not None, "Matching signature should return cache hit"
        assert result.get("ok") is True
        assert result.get("from") == "cache_sig"
        assert result.get("tmdb_id") == cached_strong["tmdb_id"]
        
        # Should not indicate mismatch
        assert sig_mismatch is False
        assert "cache_sig_hit" in decision_trace
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_no_current_sig_returns_unchecked(
        self,
        share_code: str,
        receive_code: str,
    ):
        """No current signature should return unchecked cache hit."""
        assume(share_code.strip() and receive_code.strip())
        
        # Create cached strong with signature
        cached_strong = make_cached_strong(file_sig="v2:some_hash:other_hash")
        
        decision_trace = []
        
        result, new_strong, new_weak, sig_mismatch = asyncio.run(resolve_from_caches_with_sig(
            cached_strong=cached_strong,
            cached_weak=None,
            share_code=share_code,
            receive_code=receive_code,
            file_sig=None,  # No current signature
            best={},
            share_title="Test",
            filename="test.mkv",
            hint_name="Test",
            decision_trace=decision_trace,
        ))
        
        # Should return unchecked cache hit
        assert result is not None
        assert result.get("from") == "cache_sig_unchecked"
        assert sig_mismatch is False
        assert "cache_sig_unchecked" in decision_trace


# =============================================================================
# Signature Format Tests
# =============================================================================

class TestSignatureFormat:
    """Tests for signature format and structure."""
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_v2_signature_format(self, share_code: str, receive_code: str):
        """v2 signature should have correct format."""
        assume(share_code.strip() and receive_code.strip())
        
        best = make_best_dict()
        sig = compute_share_file_sig_v2(
            share_code=share_code,
            receive_code=receive_code,
            best=best,
        )
        
        # Should start with v2:
        assert sig.startswith("v2:")
        
        # Should have 3 parts: v2, content_hash, hint_hash
        parts = sig.split(":")
        assert len(parts) == 3
        assert parts[0] == "v2"
        assert len(parts[1]) == 40  # SHA1 hex
        assert len(parts[2]) == 40  # SHA1 hex
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_v1_signature_format(self, share_code: str, receive_code: str):
        """v1 signature should be plain SHA1."""
        assume(share_code.strip() and receive_code.strip())
        
        best = make_best_dict()
        sig = compute_share_file_sig_v1(
            share_code=share_code,
            receive_code=receive_code,
            best=best,
        )
        
        # Should be plain SHA1 (40 hex chars)
        assert len(sig) == 40
        assert all(c in "0123456789abcdef" for c in sig)
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_default_signature_is_v2(self, share_code: str, receive_code: str):
        """Default signature function should return v2."""
        assume(share_code.strip() and receive_code.strip())
        
        best = make_best_dict()
        sig = compute_share_file_sig(
            share_code=share_code,
            receive_code=receive_code,
            best=best,
        )
        
        assert sig.startswith("v2:")


# =============================================================================
# Initial Cache Resolution Tests
# =============================================================================

class TestInitialCacheResolution:
    """Tests for initial cache resolution (fast path)."""
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_no_sig_returns_fast_hit(self, share_code: str, receive_code: str):
        """Strong mapping without signature returns fast hit."""
        assume(share_code.strip() and receive_code.strip())
        
        cached_strong = make_cached_strong(file_sig="")  # No signature
        
        decision_trace = []
        result = resolve_from_caches_initial(
            cached_strong=cached_strong,
            share_code=share_code,
            receive_code=receive_code,
            decision_trace=decision_trace,
        )
        
        assert result is not None
        assert result.get("ok") is True
        assert result.get("from") == "cache"
        assert "cache_fast" in decision_trace
    
    @settings(max_examples=20)
    @given(
        share_code=share_code_strategy,
        receive_code=receive_code_strategy,
    )
    def test_with_sig_returns_none(self, share_code: str, receive_code: str):
        """Strong mapping with signature should not return fast hit."""
        assume(share_code.strip() and receive_code.strip())
        
        cached_strong = make_cached_strong(file_sig="v2:hash:hash")  # Has signature
        
        result = resolve_from_caches_initial(
            cached_strong=cached_strong,
            share_code=share_code,
            receive_code=receive_code,
        )
        
        assert result is None, "Mapping with signature should not use fast path"
    
    def test_no_cached_strong_returns_none(self):
        """No cached strong mapping returns None."""
        result = resolve_from_caches_initial(
            cached_strong=None,
            share_code="test",
            receive_code="1234",
        )
        
        assert result is None
    
    def test_no_tmdb_id_returns_none(self):
        """Cached strong without tmdb_id returns None."""
        cached_strong = {"file_sig": "", "tmdb_id": None}
        
        result = resolve_from_caches_initial(
            cached_strong=cached_strong,
            share_code="test",
            receive_code="1234",
        )
        
        assert result is None
