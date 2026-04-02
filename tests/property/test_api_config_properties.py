from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest


def run_async(coro):
    return asyncio.run(coro)


class TestUnifiedConfigFieldCompleteness:
    REQUIRED_FIELDS = {"settings", "notifier", "telegram", "cloud115", "forward", "hdhive"}

    @pytest.fixture
    def mock_settings(self):
        settings = MagicMock()
        settings.EMBY_BASE_URL = "http://emby.local"
        settings.EMBY_API_KEY = "emby_api_key_12345678"
        settings.WEBHOOK_SECRET = "secret_12345678"
        settings.TMDB_API_KEY = "tmdb_api_key_12345678"
        settings.CLOUD115_COOKIE = "cloud115_cookie_12345678"
        settings.MEDIAHELP_BASE = "http://mediahelp.local"
        settings.MEDIAHELP_LOGIN_USERNAME = "admin"
        settings.MEDIAHELP_LOGIN_PASSWORD = "password_12345678"
        settings.HDHIVE_ACCOUNTS = []
        return settings

    def test_unified_config_contains_required_groups(self, mock_settings):
        with patch("admin.routes_config.get_settings", return_value=mock_settings):
            from admin.routes_config import admin_config_all

            result = run_async(admin_config_all(MagicMock(), user="admin"))
            assert result["ok"] is True
            config = result["config"]
            missing = self.REQUIRED_FIELDS - set(config.keys())
            assert not missing, f"Missing config groups: {missing}"

    def test_sensitive_values_masked_in_unified_config(self, mock_settings):
        with patch("admin.routes_config.get_settings", return_value=mock_settings):
            from admin.routes_config import admin_config_all

            result = run_async(admin_config_all(MagicMock(), user="admin"))
            blob = str(result["config"])
            assert "****" in blob


class TestUnifiedConfigStatusShape:
    @pytest.fixture
    def mock_settings(self):
        settings = MagicMock()
        settings.EMBY_BASE_URL = "http://emby.local"
        settings.MEDIAHELP_BASE = "http://mediahelp.local"
        settings.CLOUD115_COOKIE = "cookie"
        settings.HDHIVE_ACCOUNTS = []
        return settings

    def test_unified_status_contains_boolean_flags(self, mock_settings):
        with patch("admin.routes_config.get_settings", return_value=mock_settings):
            from admin.routes_config import admin_config_all

            result = run_async(admin_config_all(MagicMock(), user="admin"))
            status = result["status"]
            for key, value in status.items():
                assert isinstance(value, bool), f"status[{key}] should be bool, got {type(value)}"
