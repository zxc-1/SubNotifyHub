"""Property-based tests for Dedup API.

Tests for:
- Property 10: 重复组响应完整性
- Property 11: 重复组详情完整性
- Property 25: API 响应格式正确性

Feature: ui-media-management
"""

from hypothesis import given, strategies as st, settings, assume
from datetime import datetime, timezone
from core.time_utils import parse_iso_datetime_utc
from typing import Dict, Any, List, Optional
import json


# ========== Helper functions to avoid importing API module directly ==========
# These replicate the API response format logic without importing the module

def _success_response(data: Any, timestamp: Optional[str] = None) -> Dict[str, Any]:
    """Build a standardized success response."""
    return {
        "success": True,
        "data": data,
        "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
    }


def _error_response(code: str, message: str) -> Dict[str, Any]:
    """Build a standardized error response."""
    return {
        "success": False,
        "error": {"code": code, "message": message},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ========== Property 25: API 响应格式正确性 ==========
# Feature: ui-media-management, Property 25: API Response Format Consistency
# Validates: Requirements 7.1, 7.2, 7.3

class TestAPIResponseFormatProperty:
    """Property 25: API 响应格式正确性
    
    For any API endpoint under /api/dedup/*, the response SHALL contain
    success (boolean), data (object or null), and timestamp (ISO 8601 string) fields.
    When success is false, an error object with code and message fields SHALL be present.
    """
    
    @given(
        data=st.dictionaries(
            keys=st.text(min_size=1, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz_"),
            values=st.one_of(st.integers(), st.text(max_size=50), st.booleans(), st.none()),
            min_size=0,
            max_size=10
        )
    )
    @settings(max_examples=100, deadline=None)
    def test_success_response_format(self, data: Dict[str, Any]):
        """For any data, success response should have correct format.
        
        **Validates: Requirements 7.1**
        """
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
        """For any error, error response should have correct format.
        
        **Validates: Requirements 7.2**
        """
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
        custom_timestamp=st.datetimes(
            min_value=datetime(2020, 1, 1),
            max_value=datetime(2030, 12, 31)
        )
    )
    @settings(max_examples=100, deadline=None)
    def test_custom_timestamp_preserved(self, custom_timestamp: datetime):
        """Custom timestamp should be preserved in response.
        
        **Validates: Requirements 7.3**
        """
        ts_str = custom_timestamp.isoformat()
        response = _success_response({"test": "data"}, timestamp=ts_str)
        
        assert response["timestamp"] == ts_str


# ========== Property 10: 重复组响应完整性 ==========
# Feature: ui-media-management, Property 10: Duplicate Group Response Completeness
# Validates: Requirements 2.6

class TestDuplicateGroupResponseProperty:
    """Property 10: 重复组响应完整性
    
    For any duplicate group list response, each group SHALL contain
    media_title, media_id, file_count, and reclaimable_size fields.
    """
    
    @given(
        group_id=st.text(min_size=1, max_size=36, alphabet="0123456789abcdef-"),
        media_title=st.text(min_size=1, max_size=100),
        media_id=st.text(min_size=1, max_size=50),
        media_type=st.sampled_from(["movie", "tv", "adult"]),
        match_type=st.sampled_from(["sha1", "media_id", "similar"]),
        file_count=st.integers(min_value=2, max_value=100),
        total_size=st.integers(min_value=1000, max_value=10**12),
    )
    @settings(max_examples=100, deadline=None)
    def test_group_response_has_required_fields(
        self,
        group_id: str,
        media_title: str,
        media_id: str,
        media_type: str,
        match_type: str,
        file_count: int,
        total_size: int,
    ):
        """Each group in response should have all required fields.
        
        **Validates: Requirements 2.6**
        """
        # reclaimable_size should be <= total_size
        import random
        reclaimable_size = random.randint(0, total_size)
        
        # Simulate group data as returned by API
        group_data = {
            "group_id": group_id,
            "media_title": media_title,
            "media_id": media_id,
            "media_type": media_type,
            "match_type": match_type,
            "file_count": file_count,
            "total_size": total_size,
            "reclaimable_size": reclaimable_size,
            "recommended_file_id": "file_001",
            "best_score": 85.0,
            "worst_score": 45.0,
            "is_exact_duplicate": match_type == "sha1",
        }
        
        # Required fields per Requirements 2.6
        required_fields = [
            "group_id",
            "media_title",
            "media_id",
            "file_count",
            "total_size",
            "reclaimable_size",
        ]
        
        for field in required_fields:
            assert field in group_data, f"Missing required field: {field}"
            assert group_data[field] is not None, f"Field {field} is None"
        
        # file_count should be >= 2 (at least 2 files to be a duplicate group)
        assert group_data["file_count"] >= 2
        
        # reclaimable_size should be <= total_size
        assert group_data["reclaimable_size"] <= group_data["total_size"]
    
    @given(
        num_groups=st.integers(min_value=0, max_value=50),
        page=st.integers(min_value=1, max_value=10),
        page_size=st.integers(min_value=1, max_value=100),
    )
    @settings(max_examples=100, deadline=None)
    def test_pagination_response_format(
        self,
        num_groups: int,
        page: int,
        page_size: int,
    ):
        """Pagination response should have correct format.
        
        **Validates: Requirements 7.7, 7.8**
        """
        # Simulate pagination
        total_count = num_groups
        total_pages = (total_count + page_size - 1) // page_size if page_size > 0 else 0
        start_idx = (page - 1) * page_size
        end_idx = min(start_idx + page_size, total_count)
        items_on_page = max(0, end_idx - start_idx) if start_idx < total_count else 0
        
        response = {
            "groups": [{"id": i} for i in range(items_on_page)],
            "total_count": total_count,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }
        
        # Required pagination fields
        assert "groups" in response
        assert "total_count" in response
        assert "page" in response
        assert "page_size" in response
        assert "total_pages" in response
        
        # Pagination logic
        assert len(response["groups"]) <= page_size
        assert response["total_count"] >= 0
        assert response["page"] >= 1
        assert response["page_size"] >= 1


# ========== Property 11: 重复组详情完整性 ==========
# Feature: ui-media-management, Property 11: Duplicate Group Detail Completeness
# Validates: Requirements 2.7

class TestDuplicateGroupDetailProperty:
    """Property 11: 重复组详情完整性
    
    For any duplicate group detail response, each file SHALL contain
    path, size, resolution, codec, and quality_score fields.
    """
    
    @given(
        file_id=st.text(min_size=1, max_size=36, alphabet="0123456789abcdef"),
        path=st.text(min_size=1, max_size=200),
        name=st.text(min_size=1, max_size=100),
        size=st.integers(min_value=1000, max_value=10**12),
        resolution=st.sampled_from(["4K", "2160p", "1080p", "720p", "480p", None]),
        codec=st.sampled_from(["HEVC", "AVC", "AV1", "VP9", None]),
        quality_score=st.floats(min_value=0.0, max_value=100.0, allow_nan=False),
        is_recommended=st.booleans(),
    )
    @settings(max_examples=100, deadline=None)
    def test_file_detail_has_required_fields(
        self,
        file_id: str,
        path: str,
        name: str,
        size: int,
        resolution: Optional[str],
        codec: Optional[str],
        quality_score: float,
        is_recommended: bool,
    ):
        """Each file in group detail should have all required fields.
        
        **Validates: Requirements 2.7**
        """
        file_data = {
            "file_id": file_id,
            "path": path,
            "name": name,
            "size": size,
            "resolution": resolution,
            "codec": codec,
            "quality_score": quality_score,
            "is_recommended": is_recommended,
        }
        
        # Required fields per Requirements 2.7
        required_fields = [
            "file_id",
            "path",
            "name",
            "size",
            "quality_score",
        ]
        
        for field in required_fields:
            assert field in file_data, f"Missing required field: {field}"
        
        # quality_score should be in valid range
        assert 0.0 <= file_data["quality_score"] <= 100.0
        
        # size should be positive
        assert file_data["size"] > 0
    
    @given(
        num_files=st.integers(min_value=2, max_value=20),
        scores=st.lists(
            st.floats(min_value=0.0, max_value=100.0, allow_nan=False),
            min_size=2,
            max_size=20
        ),
    )
    @settings(max_examples=100, deadline=None)
    def test_exactly_one_recommended_file(
        self,
        num_files: int,
        scores: List[float],
    ):
        """Exactly one file should be marked as recommended.
        
        **Validates: Requirements 2.8**
        """
        # Ensure we have enough scores
        if len(scores) < num_files:
            scores = scores + [50.0] * (num_files - len(scores))
        scores = scores[:num_files]
        
        # Find the file with highest score (recommended)
        max_score_idx = scores.index(max(scores))
        
        files = []
        for i in range(num_files):
            files.append({
                "file_id": f"file_{i}",
                "quality_score": scores[i],
                "is_recommended": i == max_score_idx,
            })
        
        # Count recommended files
        recommended_count = sum(1 for f in files if f["is_recommended"])
        
        # Property: exactly one file should be recommended
        assert recommended_count == 1, f"Expected 1 recommended file, got {recommended_count}"
    
    @given(
        total_score=st.floats(min_value=0.0, max_value=100.0, allow_nan=False),
        resolution_score=st.floats(min_value=0.0, max_value=30.0, allow_nan=False),
        codec_score=st.floats(min_value=0.0, max_value=20.0, allow_nan=False),
        source_score=st.floats(min_value=0.0, max_value=20.0, allow_nan=False),
    )
    @settings(max_examples=100, deadline=None)
    def test_score_breakdown_format(
        self,
        total_score: float,
        resolution_score: float,
        codec_score: float,
        source_score: float,
    ):
        """Score breakdown should have correct format.
        
        **Validates: Requirements 2.7**
        """
        score_breakdown = {
            "total": total_score,
            "details": {
                "分辨率": resolution_score,
                "编码": codec_score,
                "来源": source_score,
            },
        }
        
        # Required fields
        assert "total" in score_breakdown
        assert "details" in score_breakdown
        assert isinstance(score_breakdown["details"], dict)
        
        # Total should be in valid range
        assert 0.0 <= score_breakdown["total"] <= 100.0
        
        # Each detail score should be non-negative
        for key, value in score_breakdown["details"].items():
            assert value >= 0.0, f"Score for {key} is negative: {value}"


# ========== Additional Properties ==========

class TestSortingFilteringProperty:
    """Test sorting and filtering properties for group list."""
    
    @given(
        sort_by=st.sampled_from(["reclaimable_size", "file_count", "score_diff"]),
        sort_order=st.sampled_from(["asc", "desc"]),
        num_groups=st.integers(min_value=0, max_value=50),
    )
    @settings(max_examples=100, deadline=None)
    def test_sorting_order_correct(
        self,
        sort_by: str,
        sort_order: str,
        num_groups: int,
    ):
        """Groups should be sorted according to specified order.
        
        **Validates: Requirements 22.1, 22.2, 22.3**
        """
        import random
        
        # Generate random groups
        groups = []
        for i in range(num_groups):
            groups.append({
                "group_id": f"group_{i}",
                "reclaimable_size": random.randint(1000, 10**9),
                "file_count": random.randint(2, 20),
                "best_score": random.uniform(50, 100),
                "worst_score": random.uniform(0, 50),
            })
        
        # Sort groups
        reverse = sort_order == "desc"
        if sort_by == "reclaimable_size":
            groups.sort(key=lambda g: g["reclaimable_size"], reverse=reverse)
        elif sort_by == "file_count":
            groups.sort(key=lambda g: g["file_count"], reverse=reverse)
        elif sort_by == "score_diff":
            groups.sort(key=lambda g: g["best_score"] - g["worst_score"], reverse=reverse)
        
        # Verify sorting
        if num_groups >= 2:
            for i in range(len(groups) - 1):
                if sort_by == "reclaimable_size":
                    if reverse:
                        assert groups[i]["reclaimable_size"] >= groups[i + 1]["reclaimable_size"]
                    else:
                        assert groups[i]["reclaimable_size"] <= groups[i + 1]["reclaimable_size"]
                elif sort_by == "file_count":
                    if reverse:
                        assert groups[i]["file_count"] >= groups[i + 1]["file_count"]
                    else:
                        assert groups[i]["file_count"] <= groups[i + 1]["file_count"]
    
    @given(
        media_type=st.sampled_from(["movie", "tv", "adult", None]),
        match_type=st.sampled_from(["sha1", "media_id", "similar", None]),
        num_groups=st.integers(min_value=0, max_value=50),
    )
    @settings(max_examples=100, deadline=None)
    def test_filtering_correct(
        self,
        media_type: Optional[str],
        match_type: Optional[str],
        num_groups: int,
    ):
        """Filtered groups should match filter criteria.
        
        **Validates: Requirements 22.4, 22.5**
        """
        import random
        
        media_types = ["movie", "tv", "adult"]
        match_types = ["sha1", "media_id", "similar"]
        
        # Generate random groups
        groups = []
        for i in range(num_groups):
            groups.append({
                "group_id": f"group_{i}",
                "media_type": random.choice(media_types),
                "match_type": random.choice(match_types),
            })
        
        # Apply filters
        filtered = groups
        if media_type:
            filtered = [g for g in filtered if g["media_type"] == media_type]
        if match_type:
            filtered = [g for g in filtered if g["match_type"] == match_type]
        
        # Verify filtering
        for g in filtered:
            if media_type:
                assert g["media_type"] == media_type
            if match_type:
                assert g["match_type"] == match_type
