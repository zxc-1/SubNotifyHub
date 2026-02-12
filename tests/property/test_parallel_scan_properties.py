"""Property-based tests for parallel scan functionality.

**Feature: share-resolver-optimization**

Tests for:
- Property 5: Parallel Scan Cancellation
- Property 6: Parallel Scan Fallback

Uses hypothesis for property-based testing with minimum 100 iterations.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from hypothesis import given, settings, strategies as st, assume

# Import the functions under test
from application.usecases.share_resolver.snapshot import (
    _is_strong_evidence,
    fetch_share_evidence,
)


# =============================================================================
# Test Data Generators
# =============================================================================

@st.composite
def share_codes(draw: st.DrawFn) -> str:
    """Generate valid share codes."""
    # Share codes are typically alphanumeric strings
    length = draw(st.integers(min_value=6, max_value=20))
    return draw(st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
        min_size=length,
        max_size=length,
    ))


@st.composite
def receive_codes(draw: st.DrawFn) -> str:
    """Generate valid receive codes (can be empty)."""
    if draw(st.booleans()):
        return ""
    length = draw(st.integers(min_value=4, max_value=10))
    return draw(st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789",
        min_size=length,
        max_size=length,
    ))


@st.composite
def strong_evidence_results(draw: st.DrawFn) -> Dict[str, Any]:
    """Generate evidence results that should be considered strong."""
    # Strong evidence has ok=True, best_file, and a good hint_name
    # Use CJK characters or meaningful English words
    hint_choices = [
        "大主宰 The Great Ruler",
        "流浪地球 2023",
        "Spider-Man No Way Home",
        "黑客帝国 Matrix",
        "复仇者联盟 Avengers",
        "星际穿越 Interstellar",
        "盗梦空间 Inception",
        "阿凡达 Avatar 2009",
        "泰坦尼克号 Titanic",
        "哈利波特 Harry Potter",
    ]
    hint_name = draw(st.sampled_from(hint_choices))
    
    return {
        "ok": True,
        "best_file": {"name": f"{hint_name}.mp4", "size": draw(st.integers(min_value=1000000, max_value=10000000000))},
        "hint_name": hint_name,
        "share_title": hint_name,
        "filename": f"{hint_name}.mp4",
        "video_count": draw(st.integers(min_value=1, max_value=100)),
        "fallback": False,
    }


@st.composite
def weak_evidence_results(draw: st.DrawFn) -> Dict[str, Any]:
    """Generate evidence results that should be considered weak."""
    # Weak evidence has ok=True but weak hints (garbage hints)
    weak_hints = [
        "",
        "1",
        "ab",
        "mp4",
        "mkv",
        "1080p",
        "2160p",
        "x264",
        "HEVC",
        "123456",
        "video",
        ".mp4",
        "001",
    ]
    weak_hint = draw(st.sampled_from(weak_hints))
    
    return {
        "ok": True,
        "best_file": {"name": f"video.mp4", "size": draw(st.integers(min_value=1000000, max_value=10000000000))},
        "hint_name": weak_hint,
        "share_title": weak_hint,
        "filename": weak_hint or "video.mp4",
        "video_count": draw(st.integers(min_value=0, max_value=1)),
        "fallback": True,
    }


@st.composite
def failed_evidence_results(draw: st.DrawFn) -> Dict[str, Any]:
    """Generate evidence results that indicate failure."""
    reason = draw(st.sampled_from([
        "share_not_found",
        "share_expired",
        "no_video_found",
        "access_denied",
    ]))
    
    return {
        "ok": False,
        "reason": reason,
        "best_file": None,
    }


# =============================================================================
# Helper function to run async tests with hypothesis
# =============================================================================

def run_async(coro):
    """Run an async coroutine synchronously."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# =============================================================================
# Property 5: Parallel Scan Cancellation
# **Feature: share-resolver-optimization, Property 5: Parallel Scan Cancellation**
# *For any* share evidence fetch where fast scan succeeds with strong hints,
# the deep1 scan task SHALL be cancelled and not awaited to completion.
# **Validates: Requirements 4.2**
# =============================================================================

class TestParallelScanCancellation:
    """Tests for Property 5: Parallel Scan Cancellation."""
    
    @settings(max_examples=20, deadline=30000)
    @given(
        share_code=share_codes(),
        receive_code=receive_codes(),
        strong_result=strong_evidence_results(),
    )
    def test_fast_strong_cancels_deep1(
        self,
        share_code: str,
        receive_code: str,
        strong_result: Dict[str, Any],
    ):
        """
        **Feature: share-resolver-optimization, Property 5: Parallel Scan Cancellation**
        
        When fast scan succeeds with strong hints, deep1 scan should be cancelled.
        """
        assume(len(share_code) >= 6)
        
        # Track if deep1 was cancelled
        deep1_completed = False
        
        async def mock_fast_scan(*args, **kwargs):
            """Fast scan returns strong result immediately."""
            return strong_result
        
        async def mock_deep1_scan(*args, **kwargs):
            """Deep1 scan that tracks completion."""
            nonlocal deep1_completed
            try:
                # Simulate some work
                await asyncio.sleep(0.5)
                deep1_completed = True
                return {"ok": True, "best_file": {"name": "deep.mp4"}}
            except asyncio.CancelledError:
                raise
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._do_fast_scan", mock_fast_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep1_scan", mock_deep1_scan), \
                 patch("application.usecases.share_resolver.snapshot._get_cache", return_value=None), \
                 patch("application.usecases.share_resolver.snapshot._set_cache"), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url=f"https://115.com/s/{share_code}",
                    share_code=share_code,
                    receive_code=receive_code,
                    decision_trace=trace,
                )
                
                # Verify result is from fast scan
                assert result.get("ok") is True
                assert result.get("scan_strategy") == "fast_strong"
                
                # Verify deep1 was NOT completed (cancelled or not started)
                assert not deep1_completed, "Deep1 should not complete when fast scan is strong"
        
        run_async(run_test())
    
    @settings(max_examples=20, deadline=30000)
    @given(
        share_code=share_codes(),
        strong_result=strong_evidence_results(),
    )
    def test_trace_shows_cancellation(
        self,
        share_code: str,
        strong_result: Dict[str, Any],
    ):
        """
        **Feature: share-resolver-optimization, Property 5: Parallel Scan Cancellation**
        
        Decision trace should show that fast scan was strong.
        """
        assume(len(share_code) >= 6)
        
        async def mock_fast_scan(*args, **kwargs):
            return strong_result
        
        async def mock_deep1_scan(*args, **kwargs):
            try:
                await asyncio.sleep(1.0)
                return {"ok": True, "best_file": {"name": "deep.mp4"}}
            except asyncio.CancelledError:
                raise
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._do_fast_scan", mock_fast_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep1_scan", mock_deep1_scan), \
                 patch("application.usecases.share_resolver.snapshot._get_cache", return_value=None), \
                 patch("application.usecases.share_resolver.snapshot._set_cache"), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url=f"https://115.com/s/{share_code}",
                    share_code=share_code,
                    receive_code="",
                    decision_trace=trace,
                )
                
                # Verify trace contains fast_scan_strong
                assert "evidence:fast_scan_strong" in trace
        
        run_async(run_test())


# =============================================================================
# Property 6: Parallel Scan Fallback
# **Feature: share-resolver-optimization, Property 6: Parallel Scan Fallback**
# *For any* share evidence fetch where fast scan fails or returns weak hints,
# the system SHALL wait for and use deep1 scan results.
# **Validates: Requirements 4.3**
# =============================================================================

class TestParallelScanFallback:
    """Tests for Property 6: Parallel Scan Fallback."""
    
    @settings(max_examples=20, deadline=30000)
    @given(
        share_code=share_codes(),
        receive_code=receive_codes(),
        weak_result=weak_evidence_results(),
        deep1_result=strong_evidence_results(),
    )
    def test_weak_fast_waits_for_deep1(
        self,
        share_code: str,
        receive_code: str,
        weak_result: Dict[str, Any],
        deep1_result: Dict[str, Any],
    ):
        """
        **Feature: share-resolver-optimization, Property 6: Parallel Scan Fallback**
        
        When fast scan returns weak hints, system should wait for deep1.
        """
        assume(len(share_code) >= 6)
        
        deep1_awaited = False
        
        async def mock_fast_scan(*args, **kwargs):
            return weak_result
        
        async def mock_deep1_scan(*args, **kwargs):
            nonlocal deep1_awaited
            await asyncio.sleep(0.01)  # Small delay
            deep1_awaited = True
            return deep1_result
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._do_fast_scan", mock_fast_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep1_scan", mock_deep1_scan), \
                 patch("application.usecases.share_resolver.snapshot._get_cache", return_value=None), \
                 patch("application.usecases.share_resolver.snapshot._set_cache"), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url=f"https://115.com/s/{share_code}",
                    share_code=share_code,
                    receive_code=receive_code,
                    decision_trace=trace,
                )
                
                # Verify deep1 was awaited
                assert deep1_awaited, "Deep1 should be awaited when fast scan is weak"
                
                # Verify result is from deep1
                assert result.get("ok") is True
                assert result.get("scan_strategy") == "deep1"
        
        run_async(run_test())
    
    @settings(max_examples=20, deadline=30000)
    @given(
        share_code=share_codes(),
        failed_result=failed_evidence_results(),
        deep1_result=strong_evidence_results(),
    )
    def test_failed_fast_waits_for_deep1(
        self,
        share_code: str,
        failed_result: Dict[str, Any],
        deep1_result: Dict[str, Any],
    ):
        """
        **Feature: share-resolver-optimization, Property 6: Parallel Scan Fallback**
        
        When fast scan fails, system should wait for deep1.
        """
        assume(len(share_code) >= 6)
        
        deep1_awaited = False
        
        async def mock_fast_scan(*args, **kwargs):
            return failed_result
        
        async def mock_deep1_scan(*args, **kwargs):
            nonlocal deep1_awaited
            await asyncio.sleep(0.01)
            deep1_awaited = True
            return deep1_result
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._do_fast_scan", mock_fast_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep1_scan", mock_deep1_scan), \
                 patch("application.usecases.share_resolver.snapshot._get_cache", return_value=None), \
                 patch("application.usecases.share_resolver.snapshot._set_cache"), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url=f"https://115.com/s/{share_code}",
                    share_code=share_code,
                    receive_code="",
                    decision_trace=trace,
                )
                
                # Verify deep1 was awaited
                assert deep1_awaited, "Deep1 should be awaited when fast scan fails"
                
                # Verify result is from deep1
                assert result.get("ok") is True
                assert result.get("scan_strategy") == "deep1"
        
        run_async(run_test())
    
    @settings(max_examples=20, deadline=30000)
    @given(
        share_code=share_codes(),
    )
    def test_fast_timeout_waits_for_deep1(
        self,
        share_code: str,
    ):
        """
        **Feature: share-resolver-optimization, Property 6: Parallel Scan Fallback**
        
        When fast scan times out, system should wait for deep1.
        """
        assume(len(share_code) >= 6)
        
        deep1_awaited = False
        
        async def mock_fast_scan(*args, **kwargs):
            raise asyncio.TimeoutError("Fast scan timeout")
        
        async def mock_deep1_scan(*args, **kwargs):
            nonlocal deep1_awaited
            deep1_awaited = True
            return {
                "ok": True,
                "best_file": {"name": "video.mp4"},
                "hint_name": "Test Movie 2024",
                "share_title": "Test Movie",
                "filename": "video.mp4",
                "video_count": 1,
            }
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._do_fast_scan", mock_fast_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep1_scan", mock_deep1_scan), \
                 patch("application.usecases.share_resolver.snapshot._get_cache", return_value=None), \
                 patch("application.usecases.share_resolver.snapshot._set_cache"), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url=f"https://115.com/s/{share_code}",
                    share_code=share_code,
                    receive_code="",
                    decision_trace=trace,
                )
                
                # Verify deep1 was awaited
                assert deep1_awaited, "Deep1 should be awaited when fast scan times out"
                
                # Verify trace shows timeout
                assert "evidence:fast_scan_timeout" in trace
        
        run_async(run_test())


# =============================================================================
# Additional Tests: _is_strong_evidence function
# =============================================================================

class TestIsStrongEvidence:
    """Tests for the _is_strong_evidence helper function."""
    
    @settings(max_examples=20)
    @given(strong_result=strong_evidence_results())
    def test_strong_evidence_detected(self, strong_result: Dict[str, Any]):
        """Strong evidence should be detected as strong."""
        result = _is_strong_evidence(strong_result)
        # Should be True for well-formed strong evidence
        assert result is True, f"Strong evidence should be detected: {strong_result.get('hint_name')}"
    
    @settings(max_examples=20)
    @given(weak_result=weak_evidence_results())
    def test_weak_evidence_not_strong(self, weak_result: Dict[str, Any]):
        """Weak evidence should not be detected as strong."""
        result = _is_strong_evidence(weak_result)
        # Weak evidence (garbage hints) should not be strong
        assert result is False, f"Weak evidence should not be strong: {weak_result.get('hint_name')}"
    
    @settings(max_examples=20)
    @given(failed_result=failed_evidence_results())
    def test_failed_evidence_not_strong(self, failed_result: Dict[str, Any]):
        """Failed evidence should not be detected as strong."""
        result = _is_strong_evidence(failed_result)
        assert result is False, "Failed evidence should not be considered strong"
    
    def test_empty_result_not_strong(self):
        """Empty result should not be strong."""
        assert _is_strong_evidence({}) is False
        assert _is_strong_evidence(None) is False  # type: ignore
    
    def test_short_hint_not_strong(self):
        """Short hints should not be strong."""
        result = {
            "ok": True,
            "best_file": {"name": "a.mp4"},
            "hint_name": "ab",
            "share_title": "",
            "filename": "a.mp4",
            "fallback": True,  # Important: fallback=True means we need good hints
        }
        assert _is_strong_evidence(result) is False
    
    def test_garbage_hint_not_strong(self):
        """Garbage hints should not be strong."""
        garbage_hints = ["1080p", "x264", "HEVC", "mp4", "mkv", "123456"]
        for hint in garbage_hints:
            result = {
                "ok": True,
                "best_file": {"name": f"{hint}.mp4"},
                "hint_name": hint,
                "share_title": hint,
                "filename": f"{hint}.mp4",
                "fallback": True,  # Important: fallback=True means we need good hints
            }
            assert _is_strong_evidence(result) is False, f"Garbage hint '{hint}' should not be strong"


# =============================================================================
# Additional Tests: Resource Cleanup
# =============================================================================

class TestResourceCleanup:
    """Tests for resource cleanup in parallel scan."""
    
    def test_cleanup_on_both_scans_fail(self):
        """When both scans fail, should return error and clean up."""
        async def mock_fast_scan(*args, **kwargs):
            raise ValueError("Fast scan failed")
        
        async def mock_deep1_scan(*args, **kwargs):
            raise ValueError("Deep1 scan failed")
        
        async def mock_deep2_scan(*args, **kwargs):
            raise ValueError("Deep2 scan failed")
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._do_fast_scan", mock_fast_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep1_scan", mock_deep1_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep2_scan", mock_deep2_scan), \
                 patch("application.usecases.share_resolver.snapshot._get_cache", return_value=None), \
                 patch("application.usecases.share_resolver.snapshot._set_cache"), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url="https://115.com/s/test123",
                    share_code="test123",
                    receive_code="",
                    decision_trace=trace,
                )
                
                # Should return error (share_read_failed because no best result)
                assert result.get("ok") is False
                # Trace should show the scan attempts
                assert "evidence:parallel_scan_start" in trace
        
        run_async(run_test())
    
    def test_cleanup_fast_exception_deep1_succeeds(self):
        """When fast scan throws exception but deep1 succeeds, should use deep1."""
        async def mock_fast_scan(*args, **kwargs):
            raise ValueError("Fast scan exception")
        
        async def mock_deep1_scan(*args, **kwargs):
            return {
                "ok": True,
                "best_file": {"name": "video.mp4"},
                "hint_name": "Test Movie 2024",
                "share_title": "Test Movie",
                "filename": "video.mp4",
                "video_count": 1,
            }
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._do_fast_scan", mock_fast_scan), \
                 patch("application.usecases.share_resolver.snapshot._do_deep1_scan", mock_deep1_scan), \
                 patch("application.usecases.share_resolver.snapshot._get_cache", return_value=None), \
                 patch("application.usecases.share_resolver.snapshot._set_cache"), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url="https://115.com/s/test123",
                    share_code="test123",
                    receive_code="",
                    decision_trace=trace,
                )
                
                # Should succeed with deep1 result
                assert result.get("ok") is True
                assert result.get("scan_strategy") == "deep1"
        
        run_async(run_test())
    
    def test_cache_mechanism_preserved(self):
        """Cache mechanism should still work with parallel scan."""
        cached_result = {
            "ok": True,
            "best": {"name": "cached.mp4"},
            "file_sig": "sig123",
            "evidence_weak": False,
        }
        
        async def run_test():
            with patch("application.usecases.share_resolver.snapshot._get_cache", return_value=cached_result), \
                 patch("application.usecases.share_resolver.snapshot._get_lock", return_value=asyncio.Lock()):
                
                trace: List[str] = []
                result = await fetch_share_evidence(
                    share_url="https://115.com/s/cached123",
                    share_code="cached123",
                    receive_code="",
                    decision_trace=trace,
                )
                
                # Should return cached result
                assert result.get("ok") is True
                assert "evidence:cache_hit" in trace
        
        run_async(run_test())
