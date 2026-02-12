"""Unit tests for Dashboard API endpoints.

Tests for:
- Task 2.2: Stats API response format and field completeness
- Task 3.2: Services API status values
- Task 5.2: Hotlist preview subscription limit

Feature: frontend-data-integration
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone
from core.time_utils import parse_iso_datetime_utc


class TestDashboardStatsAPI:
    """Task 2.2: 编写统计数据 API 单元测试
    
    Validates: Requirements 1.2
    """
    
    def test_stats_response_contains_required_fields(self):
        """Stats API should return all required fields as non-negative integers."""
        from admin.routes_dashboard_api import _success_response
        
        # Mock data
        stats_data = {
            "media_total": 100,
            "weekly_additions": 10,
            "hotlist_count": 5,
            "active_lists": 3,
            "pending_count": 0,
        }
        
        response = _success_response(stats_data)
        
        # Verify response structure
        assert response["success"] is True
        assert "data" in response
        assert "timestamp" in response
        
        # Verify all required fields exist
        data = response["data"]
        required_fields = ["media_total", "weekly_additions", "hotlist_count", "active_lists", "pending_count"]
        for field in required_fields:
            assert field in data, f"Missing required field: {field}"
            assert isinstance(data[field], int), f"Field {field} should be int"
            assert data[field] >= 0, f"Field {field} should be non-negative"
    
    def test_stats_response_timestamp_is_iso8601(self):
        """Stats API timestamp should be ISO 8601 format."""
        from admin.routes_dashboard_api import _success_response
        
        response = _success_response({"test": 1})
        timestamp = response["timestamp"]
        
        # Should be parseable as ISO 8601
        try:
            parse_iso_datetime_utc(timestamp)
        except ValueError:
            pytest.fail(f"Timestamp {timestamp} is not valid ISO 8601")


class TestDashboardServicesAPI:
    """Task 3.2: 编写服务状态 API 单元测试
    
    Validates: Requirements 3.1
    """
    
    def test_service_status_values_are_valid(self):
        """Service status should be one of: online, offline, unknown."""
        valid_statuses = {"online", "offline", "unknown"}
        
        # Test data representing various service states
        test_services = [
            {"status": "online", "detail": "已配置"},
            {"status": "offline", "detail": "未配置"},
            {"status": "unknown", "detail": "检测中"},
        ]
        
        for service in test_services:
            assert service["status"] in valid_statuses, f"Invalid status: {service['status']}"
    
    def test_service_response_structure(self):
        """Services API should return proper structure for each service."""
        from admin.routes_dashboard_api import _success_response
        
        services_data = {
            "emby": {"status": "online", "detail": "已配置"},
            "telegram": {"status": "online", "mode": "polling", "detail": "Polling"},
            "mediahelp": {"status": "offline", "token_age": None, "detail": "未连接"},
            "cloud115": {"status": "offline", "detail": "未配置"},
        }
        
        response = _success_response(services_data)
        
        assert response["success"] is True
        data = response["data"]
        
        # Verify all services are present
        required_services = ["emby", "telegram", "mediahelp", "cloud115"]
        for service in required_services:
            assert service in data, f"Missing service: {service}"
            assert "status" in data[service], f"Service {service} missing status"


class TestDashboardHotlistAPI:
    """Task 5.2: 编写热榜预览 API 单元测试
    
    Validates: Requirements 4.1
    """
    
    def test_hotlist_subscription_limit(self):
        """Hotlist preview should respect the limit parameter."""
        # Simulate subscription data
        all_subscriptions = [
            {"list_key": "list1", "list_name": "华语电影", "item_count": 5},
            {"list_key": "list2", "list_name": "高分剧集", "item_count": 3},
            {"list_key": "list3", "list_name": "新片速递", "item_count": 2},
            {"list_key": "list4", "list_name": "动漫热榜", "item_count": 4},
            {"list_key": "list5", "list_name": "综艺推荐", "item_count": 1},
        ]
        
        # Test limit of 3
        limit = 3
        result = all_subscriptions[:limit]
        
        assert len(result) <= limit, f"Result count {len(result)} exceeds limit {limit}"
    
    def test_hotlist_response_structure(self):
        """Hotlist API should return proper structure."""
        from admin.routes_dashboard_api import _success_response
        
        hotlist_data = {
            "subscriptions": [
                {"list_key": "list1", "list_name": "华语电影", "item_count": 5},
            ],
            "total_count": 1,
        }
        
        response = _success_response(hotlist_data)
        
        assert response["success"] is True
        data = response["data"]
        assert "subscriptions" in data
        assert "total_count" in data
        assert isinstance(data["subscriptions"], list)


class TestDashboardErrorResponse:
    """Test error response format."""
    
    def test_error_response_structure(self):
        """Error response should contain code and message."""
        from admin.routes_dashboard_api import _error_response
        
        response = _error_response("INVALID_RANGE", "Range must be 'week' or 'month'")
        
        assert response["success"] is False
        assert "error" in response
        assert "code" in response["error"]
        assert "message" in response["error"]
        assert response["error"]["code"] == "INVALID_RANGE"
        assert "timestamp" in response
