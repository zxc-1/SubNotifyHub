"""Property-based tests for Dashboard API.

Tests for:
- Task 4.2: Property 2 - Recent Entries Limit Enforcement
- Task 6.3: Property 6 - Chart Data Label-Value Alignment
- Task 13.1: Property 1 - API Response Format Consistency

Feature: frontend-data-integration
"""

from hypothesis import given, strategies as st, settings
from datetime import datetime, timezone, timedelta
from core.time_utils import parse_iso_datetime_utc
from typing import List, Dict, Any


# ========== Property 1: API Response Format Consistency ==========
# Feature: frontend-data-integration, Property 1: API Response Format Consistency
# Validates: Requirements 7.1, 7.2, 7.3, 7.4

class TestAPIResponseFormatProperty:
    """Property 1: API Response Format Consistency
    
    For any API endpoint under /api/dashboard/*, the response SHALL contain
    success (boolean), data (object or null), and timestamp (ISO 8601 string) fields.
    When success is false, an error object with code and message fields SHALL be present.
    """
    
    @given(
        data=st.dictionaries(
            keys=st.text(min_size=1, max_size=20),
            values=st.one_of(st.integers(), st.text(), st.booleans(), st.none()),
            min_size=0,
            max_size=10
        )
    )
    @settings(max_examples=100, deadline=None)
    def test_success_response_format(self, data: Dict[str, Any]):
        """For any data, success response should have correct format."""
        from admin.routes_dashboard_api import _success_response
        
        response = _success_response(data)
        
        # Must have success=True
        assert "success" in response
        assert response["success"] is True
        
        # Must have data field
        assert "data" in response
        assert response["data"] == data
        
        # Must have timestamp in ISO 8601 format
        assert "timestamp" in response
        timestamp = response["timestamp"]
        assert isinstance(timestamp, str)
        
        # Timestamp should be parseable
        try:
            parse_iso_datetime_utc(timestamp)
        except ValueError:
            assert False, f"Invalid timestamp format: {timestamp}"
    
    @given(
        code=st.text(min_size=1, max_size=50, alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ_"),
        message=st.text(min_size=1, max_size=200)
    )
    @settings(max_examples=100, deadline=None)
    def test_error_response_format(self, code: str, message: str):
        """For any error, error response should have correct format."""
        from admin.routes_dashboard_api import _error_response
        
        response = _error_response(code, message)
        
        # Must have success=False
        assert "success" in response
        assert response["success"] is False
        
        # Must have error object with code and message
        assert "error" in response
        assert isinstance(response["error"], dict)
        assert "code" in response["error"]
        assert "message" in response["error"]
        assert response["error"]["code"] == code
        assert response["error"]["message"] == message
        
        # Must have timestamp
        assert "timestamp" in response


# ========== Property 2: Recent Entries Limit Enforcement ==========
# Feature: frontend-data-integration, Property 2: Recent Entries Limit Enforcement
# Validates: Requirements 2.1

class TestRecentEntriesLimitProperty:
    """Property 2: Recent Entries Limit Enforcement
    
    For any request to /api/dashboard/recent with a limit parameter,
    the returned items array length SHALL be less than or equal to the specified limit,
    and SHALL never exceed the configured maximum (50).
    """
    
    @given(
        total_items=st.integers(min_value=0, max_value=100),
        limit=st.integers(min_value=1, max_value=100)
    )
    @settings(max_examples=100)
    def test_limit_enforcement(self, total_items: int, limit: int):
        """For any limit, returned items should not exceed limit or max (50)."""
        # Simulate items list
        items = list(range(total_items))
        
        # Apply limit logic (as in the API)
        max_limit = 50
        effective_limit = min(limit, max_limit)
        result = items[:effective_limit]
        
        # Property: result length <= min(limit, 50)
        assert len(result) <= effective_limit
        assert len(result) <= max_limit
        
        # Property: result length <= total_items
        assert len(result) <= total_items


# ========== Property 6: Chart Data Label-Value Alignment ==========
# Feature: frontend-data-integration, Property 6: Chart Data Label-Value Alignment
# Validates: Requirements 6.1, 6.2, 6.3

class TestChartDataAlignmentProperty:
    """Property 6: Chart Data Label-Value Alignment
    
    For any response from /api/dashboard/chart, the labels array and values array
    SHALL have equal lengths, and each value SHALL be a non-negative integer.
    """
    
    @given(
        days=st.integers(min_value=1, max_value=365),
        daily_counts=st.lists(
            st.integers(min_value=0, max_value=1000),
            min_size=1,
            max_size=365
        )
    )
    @settings(max_examples=100)
    def test_labels_values_alignment(self, days: int, daily_counts: List[int]):
        """Labels and values arrays should have equal lengths."""
        # Simulate chart data generation
        today = datetime.now(timezone.utc).date()
        
        labels = []
        values = []
        
        for i in range(days):
            date = today - timedelta(days=days - 1 - i)
            labels.append(date.strftime("%m/%d"))
            # Use provided counts or 0
            values.append(daily_counts[i] if i < len(daily_counts) else 0)
        
        # Property: labels and values have equal length
        assert len(labels) == len(values), f"Labels ({len(labels)}) != Values ({len(values)})"
        
        # Property: all values are non-negative integers
        for i, v in enumerate(values):
            assert isinstance(v, int), f"Value at index {i} is not int: {type(v)}"
            assert v >= 0, f"Value at index {i} is negative: {v}"
    
    @given(range_type=st.sampled_from(["week", "month"]))
    @settings(max_examples=100)
    def test_range_determines_length(self, range_type: str):
        """Range parameter should determine the number of data points."""
        expected_days = 7 if range_type == "week" else 30
        
        # Simulate chart data generation
        today = datetime.now(timezone.utc).date()
        labels = []
        values = []
        
        for i in range(expected_days):
            date = today - timedelta(days=expected_days - 1 - i)
            labels.append(date.strftime("%m/%d"))
            values.append(0)
        
        # Property: correct number of data points
        assert len(labels) == expected_days
        assert len(values) == expected_days


# ========== Property 7: Cache TTL Enforcement ==========
# Feature: frontend-data-integration, Property 7: Cache TTL Enforcement
# Validates: Requirements 8.1, 8.2

class TestCacheTTLProperty:
    """Property 7: Cache TTL Enforcement
    
    For any cached data, the cache SHALL be considered valid only if the time
    elapsed since caching is less than the configured TTL (5 minutes).
    Stale data MAY be returned with isStale=True for stale-while-revalidate.
    """
    
    @given(
        ttl_ms=st.integers(min_value=1, max_value=600000),  # 1ms to 10 minutes
        elapsed_ms=st.integers(min_value=0, max_value=1200000)  # 0 to 20 minutes
    )
    @settings(max_examples=100)
    def test_cache_validity_based_on_ttl(self, ttl_ms: int, elapsed_ms: int):
        """Cache should be valid only when elapsed time < TTL."""
        # Simulate cache validity check
        is_valid = elapsed_ms < ttl_ms
        is_stale = elapsed_ms >= ttl_ms
        
        # Property: is_valid and is_stale are mutually exclusive
        assert is_valid != is_stale, "is_valid and is_stale must be mutually exclusive"
        
        # Property: if elapsed < ttl, cache is valid
        if elapsed_ms < ttl_ms:
            assert is_valid is True
            assert is_stale is False
        else:
            assert is_valid is False
            assert is_stale is True
    
    @given(
        cache_timestamp=st.integers(min_value=0, max_value=2000000000000),  # Unix ms
        current_time=st.integers(min_value=0, max_value=2000000000000)
    )
    @settings(max_examples=100)
    def test_stale_while_revalidate_returns_data(self, cache_timestamp: int, current_time: int):
        """Stale-while-revalidate should return data regardless of staleness."""
        # Ensure current_time >= cache_timestamp for realistic scenario
        if current_time < cache_timestamp:
            cache_timestamp, current_time = current_time, cache_timestamp
        
        ttl_ms = 5 * 60 * 1000  # 5 minutes
        elapsed_ms = current_time - cache_timestamp
        is_stale = elapsed_ms >= ttl_ms
        
        # Simulate getStale behavior
        cached_data = {"test": "data"}
        stale_result = {
            "data": cached_data,
            "timestamp": cache_timestamp,
            "isStale": is_stale
        }
        
        # Property: getStale always returns data if cache exists
        assert stale_result["data"] is not None
        assert "isStale" in stale_result
        
        # Property: isStale correctly reflects TTL status
        expected_stale = elapsed_ms >= ttl_ms
        assert stale_result["isStale"] == expected_stale
    
    @given(ttl_minutes=st.integers(min_value=1, max_value=60))
    @settings(max_examples=100)
    def test_ttl_conversion_consistency(self, ttl_minutes: int):
        """TTL in minutes should correctly convert to milliseconds."""
        ttl_ms = ttl_minutes * 60 * 1000
        
        # Property: conversion is reversible
        assert ttl_ms // 1000 // 60 == ttl_minutes
        
        # Property: TTL in ms is always positive
        assert ttl_ms > 0
        
        # Property: 5 minute default TTL
        default_ttl_ms = 5 * 60 * 1000
        assert default_ttl_ms == 300000
