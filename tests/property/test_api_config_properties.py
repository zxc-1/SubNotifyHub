"""Property-based tests for API Config endpoints.

**Feature: missing-api-endpoints**

Tests for:
- Property 2: Settings Config Field Completeness
- Property 3: Forward Config Field Completeness
- Property 4: Forward Status Field Completeness
- Property 5: TgBot Config Field Completeness
- Property 6: TgBot Info Field Completeness
"""

import asyncio
from hypothesis import given, strategies as st, settings as hyp_settings
import pytest
from unittest.mock import MagicMock, patch, AsyncMock
from typing import Any, Dict, List


def run_async(coro):
    """Helper to run async functions in sync tests."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ============================================================================
# Settings Config API Tests
# ============================================================================

class TestSettingsConfigFieldCompleteness:
    """Property 2: Settings Config Field Completeness.
    
    **Validates: Requirements 1.2-1.9**
    
    For any Settings configuration state, the `/admin/settings/config.json` 
    response SHALL contain all required fields.
    """

    REQUIRED_FIELDS = {
        # Emby 配置
        "emby_base_url",
        "emby_api_key",
        "emby_wait_image",
        "emby_wait_image_max",
        # Webhook 配置
        "webhook_secret",
        "webhook_allowed_ips",
        "webhook_trust_proxy",
        # 通知器配置
        "notifier_types",
        "notifier_queue_size",
        "notifier_concurrency",
        "notifier_timeout",
        "notifier_enqueue_timeout",
        "notifier_parallel",
        "notifier_require_all",
        "notifier_dry_run",
        # 重试策略
        "notifier_max_retry",
        "notifier_backoff_base",
        "notifier_backoff_max",
        "notifier_jitter",
        # 消息聚合
        "notifier_agg_window",
        "notifier_agg_max",
        # Pipeline 配置
        "pipeline_steps",
        "pipeline_strict",
        # 去重配置
        "episode_dedup_strategy",
        "dedup_ttl",
        "dedup_max_size",
        "dedup_persistent",
        # 高级配置
        "tmdb_api_key",
        "cloud115_cookie",
        "log_level",
        "debug_history_size",
        "debug_enable_api",
    }

    @pytest.fixture
    def mock_settings(self):
        """Create a mock settings object with all required attributes."""
        settings = MagicMock()
        # Emby
        settings.EMBY_BASE_URL = "http://emby.local:8096"
        settings.EMBY_API_KEY = "test_api_key_12345678"
        settings.EMBY_WAIT_FOR_IMAGE_ENABLED = True
        settings.EMBY_WAIT_FOR_IMAGE_MAX_WAIT = 15
        # Webhook
        settings.WEBHOOK_SECRET = "webhook_secret_12345678"
        settings.WEBHOOK_ALLOWED_IPS = "127.0.0.1"
        settings.WEBHOOK_TRUST_PROXY_HEADERS = False
        # Notifier
        settings.NOTIFIER_TYPES = "telegram"
        settings.NOTIFIER_MAX_QUEUE_SIZE = 100
        settings.NOTIFIER_WORKER_CONCURRENCY = 3
        settings.NOTIFIER_TIMEOUT = 15.0
        settings.NOTIFIER_ENQUEUE_TIMEOUT = 2.0
        settings.NOTIFIER_PARALLEL = False
        settings.NOTIFIER_REQUIRE_ALL = True
        settings.NOTIFIER_DRY_RUN = False
        # Retry
        settings.NOTIFIER_MAX_RETRY = 3
        settings.NOTIFIER_RETRY_BACKOFF_BASE = 2.0
        settings.NOTIFIER_RETRY_BACKOFF_MAX = 60.0
        settings.NOTIFIER_RETRY_JITTER = 0.1
        # Aggregation
        settings.NOTIFIER_AGGREGATE_WINDOW = 30.0
        settings.NOTIFIER_AGGREGATE_MAX_ITEMS = 20
        # Pipeline
        settings.PIPELINE_STEPS = "extract,enrich,render,covers,content"
        settings.PIPELINE_STRICT = False
        # Dedup
        settings.EPISODE_DEDUP_STRATEGY = "series"
        settings.DEDUP_TTL_SECONDS = 600
        settings.DEDUP_MAX_SIZE = 5000
        settings.DEDUP_PERSISTENT = False
        # Advanced
        settings.TMDB_API_KEY = "tmdb_api_key_12345678"
        settings.CLOUD115_COOKIE = "cloud115_cookie_12345678"
        settings.LOG_LEVEL = "INFO"
        settings.DEBUG_NOTIFICATION_HISTORY_SIZE = 100
        settings.DEBUG_ENABLE_API = False
        return settings

    def test_settings_config_contains_all_required_fields(self, mock_settings):
        """Settings config response must contain all required fields.
        
        **Validates: Requirements 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9**
        """
        with patch("admin.routes_settings.get_settings", return_value=mock_settings):
            from admin.routes_settings import admin_settings_config
            
            mock_request = MagicMock()
            result = run_async(admin_settings_config(mock_request, user="admin"))
            
            assert result["ok"] is True
            assert "config" in result
            
            config = result["config"]
            missing_fields = self.REQUIRED_FIELDS - set(config.keys())
            assert not missing_fields, f"Missing required fields: {missing_fields}"

    def test_settings_config_sensitive_fields_masked(self, mock_settings):
        """Sensitive fields must be masked in response.
        
        **Validates: Requirements 1.10**
        """
        with patch("admin.routes_settings.get_settings", return_value=mock_settings):
            from admin.routes_settings import admin_settings_config
            
            mock_request = MagicMock()
            result = run_async(admin_settings_config(mock_request, user="admin"))
            
            config = result["config"]
            
            # Sensitive fields should be masked (contain ****)
            sensitive_fields = ["emby_api_key", "webhook_secret", "tmdb_api_key", "cloud115_cookie"]
            for field in sensitive_fields:
                if config.get(field):
                    assert "****" in config[field], f"Field {field} should be masked"


# ============================================================================
# Forward Config API Tests
# ============================================================================

class TestForwardConfigFieldCompleteness:
    """Property 3: Forward Config Field Completeness.
    
    **Validates: Requirements 2.2-2.9**
    
    For any Forward configuration state, the `/admin/forward/config.json` 
    response SHALL contain all required fields.
    """

    REQUIRED_FIELDS = {
        "enabled",
        "sub_cache_ttl",
        "debug",
        "season_filter",
        "allow_public_notify",
        "token",
        "allow_no_token",
        "mediahelp_base",
        "mediahelp_username",
        "mediahelp_password",
    }

    @pytest.fixture
    def mock_settings(self):
        """Create a mock settings object with Forward-related attributes."""
        settings = MagicMock()
        settings.FORWARD_BRIDGE_ENABLED = True
        settings.FORWARD_BRIDGE_SUB_CACHE_TTL = 600
        settings.FORWARD_BRIDGE_DEBUG = False
        settings.ENABLE_SEASON_FILTER = True
        settings.FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY = False
        settings.FORWARD_BRIDGE_TOKEN = "test_token"
        settings.FORWARD_BRIDGE_ALLOW_NO_TOKEN = True
        settings.MEDIAHELP_BASE = "http://mediahelp.local"
        settings.MEDIAHELP_LOGIN_USERNAME = "admin"
        settings.MEDIAHELP_LOGIN_PASSWORD = "password_12345678"
        return settings

    def test_forward_config_contains_all_required_fields(self, mock_settings):
        """Forward config response must contain all required fields.
        
        **Validates: Requirements 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9**
        """
        with patch("admin.routes_forward.get_settings", return_value=mock_settings):
            from admin.routes_forward import admin_forward_config
            
            mock_request = MagicMock()
            result = run_async(admin_forward_config(mock_request, user="admin"))
            
            assert result["ok"] is True
            assert "config" in result
            
            config = result["config"]
            missing_fields = self.REQUIRED_FIELDS - set(config.keys())
            assert not missing_fields, f"Missing required fields: {missing_fields}"

    def test_forward_config_password_masked(self, mock_settings):
        """mediahelp_password must be masked in response.
        
        **Validates: Requirements 2.9**
        """
        with patch("admin.routes_forward.get_settings", return_value=mock_settings):
            from admin.routes_forward import admin_forward_config
            
            mock_request = MagicMock()
            result = run_async(admin_forward_config(mock_request, user="admin"))
            
            config = result["config"]
            if config.get("mediahelp_password"):
                assert "****" in config["mediahelp_password"], \
                    "mediahelp_password should be masked"


# ============================================================================
# Forward Status API Tests
# ============================================================================

class TestForwardStatusFieldCompleteness:
    """Property 4: Forward Status Field Completeness.
    
    **Validates: Requirements 3.2-3.5**
    
    For any Forward status query, the `/admin/forward/status.json` response 
    SHALL contain all required fields.
    """

    REQUIRED_FIELDS = {
        "bridge_ok",
        "mh_connected",
        "token_expires",
        "cached_subs",
    }

    @pytest.fixture
    def mock_settings(self):
        """Create a mock settings object."""
        settings = MagicMock()
        settings.FORWARD_BRIDGE_ENABLED = True
        settings.MEDIAHELP_BASE = "http://mediahelp.local"
        return settings

    def test_forward_status_contains_all_required_fields(self, mock_settings):
        """Forward status response must contain all required fields.
        
        **Validates: Requirements 3.2, 3.3, 3.4, 3.5**
        """
        with patch("admin.routes_forward.get_settings", return_value=mock_settings), \
             patch("forward_bridge.http_client.have_token", return_value=False):
            
            from admin.routes_forward import admin_forward_status
            
            mock_request = MagicMock()
            result = run_async(admin_forward_status(mock_request, user="admin"))
            
            assert result["ok"] is True
            assert "status" in result
            
            status = result["status"]
            missing_fields = self.REQUIRED_FIELDS - set(status.keys())
            assert not missing_fields, f"Missing required fields: {missing_fields}"

    def test_forward_status_bridge_ok_logic(self, mock_settings):
        """bridge_ok should be True when enabled and mediahelp_base configured.
        
        **Validates: Requirements 3.2**
        """
        with patch("admin.routes_forward.get_settings", return_value=mock_settings), \
             patch("forward_bridge.http_client.have_token", return_value=False):
            
            from admin.routes_forward import admin_forward_status
            
            mock_request = MagicMock()
            result = run_async(admin_forward_status(mock_request, user="admin"))
            
            # Should be True because enabled=True and mediahelp_base is set
            assert result["status"]["bridge_ok"] is True


# ============================================================================
# TgBot Config API Tests
# ============================================================================

class TestTgBotConfigFieldCompleteness:
    """Property 5: TgBot Config Field Completeness.
    
    **Validates: Requirements 4.2-4.9**
    
    For any TgBot configuration state, the `/admin/tgbot/config.json` response 
    SHALL contain all required fields.
    """

    REQUIRED_FIELDS = {
        # Bot 凭证
        "bot_token",
        "chat_id",
        # 运行模式
        "bot_mode",
        "poll_timeout",
        "poll_drop_pending",
        # Webhook 配置
        "webhook_url",
        "webhook_secret",
        "webhook_drop_pending",
        "webhook_return_ok",
        # 功能开关
        "job_enabled",
        "inbound_enabled",
        "outbox_enabled",
        # 消息设置
        "parse_mode",
        "rate_limit",
        # 访问控制
        "allowed_user_ids",
        # 115 云盘配置
        "cloud115_cookie",
        "cloud115_qr_app",
        "cloud115_dup_mode",
        "cloud115_dup_window",
        "cloud115_health_enabled",
        "cloud115_poll_on_submit",
        # 功能模块
        "features",
        "features_disabled",
    }

    @pytest.fixture
    def mock_settings(self):
        """Create a mock settings object with TgBot-related attributes."""
        settings = MagicMock()
        # Bot credentials
        settings.TG_BOT_TOKEN = "TEST_TOKEN_DO_NOT_USE"
        settings.TG_CHAT_ID = "-1001234567890"
        # Mode
        settings.TG_BOT_MODE = "polling"
        settings.TG_BOT_POLL_TIMEOUT = 25
        settings.TG_BOT_POLL_DROP_PENDING_UPDATES = False
        # Webhook
        settings.TG_BOT_WEBHOOK_URL = ""
        settings.TG_BOT_WEBHOOK_SECRET = "webhook_secret_12345678"
        settings.TG_BOT_WEBHOOK_DROP_PENDING = False
        settings.TG_BOT_WEBHOOK_RETURN_OK = True
        # Features
        settings.TG_BOT_JOB_ENABLED = False
        settings.TG_BOT_INBOUND_ENABLED = True
        settings.TG_BOT_OUTBOX_ENABLED = True
        # Message
        settings.TG_PARSE_MODE = "Markdown"
        settings.TG_BOT_RATE_LIMIT = 80
        # Access
        settings.TG_BOT_ALLOWED_USER_IDS = [123456789]
        # Cloud115
        settings.CLOUD115_COOKIE = "cloud115_cookie_12345678"
        settings.CLOUD115_QR_APP = "alipaymini"
        settings.CLOUD115_DUP_MODE = "count"
        settings.CLOUD115_DUP_WINDOW_MINUTES = 10
        settings.CLOUD115_HEALTHCHECK_ENABLED = True
        settings.CLOUD115_POLL_ON_SUBMIT = True
        # Features
        settings.TG_BOT_FEATURES = ["share", "search"]
        settings.TG_BOT_FEATURES_DISABLED = []
        return settings

    def test_tgbot_config_contains_all_required_fields(self, mock_settings):
        """TgBot config response must contain all required fields.
        
        **Validates: Requirements 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9**
        """
        with patch("admin.routes_tg_bot.get_settings", return_value=mock_settings):
            from admin.routes_tg_bot import admin_tgbot_config
            
            mock_request = MagicMock()
            result = run_async(admin_tgbot_config(mock_request, user="admin"))
            
            assert result["ok"] is True
            assert "config" in result
            
            config = result["config"]
            missing_fields = self.REQUIRED_FIELDS - set(config.keys())
            assert not missing_fields, f"Missing required fields: {missing_fields}"

    def test_tgbot_config_sensitive_fields_masked(self, mock_settings):
        """Sensitive fields must be masked in response.
        
        **Validates: Requirements 4.2, 4.4, 4.8**
        """
        with patch("admin.routes_tg_bot.get_settings", return_value=mock_settings):
            from admin.routes_tg_bot import admin_tgbot_config
            
            mock_request = MagicMock()
            result = run_async(admin_tgbot_config(mock_request, user="admin"))
            
            config = result["config"]
            
            # Sensitive fields should be masked
            sensitive_fields = ["bot_token", "webhook_secret", "cloud115_cookie"]
            for field in sensitive_fields:
                if config.get(field):
                    assert "****" in config[field], f"Field {field} should be masked"


# ============================================================================
# TgBot Info API Tests
# ============================================================================

class TestTgBotInfoFieldCompleteness:
    """Property 6: TgBot Info Field Completeness.
    
    **Validates: Requirements 5.2-5.5**
    
    For any successful TgBot info query (when bot is configured), the 
    `/admin/tgbot/info.json` response SHALL contain all required fields.
    """

    REQUIRED_FIELDS = {
        "first_name",
        "username",
        "photo_url",
        "mode",
        "queue_size",
    }

    @pytest.fixture
    def mock_settings(self):
        """Create a mock settings object."""
        settings = MagicMock()
        settings.TG_BOT_TOKEN = "TEST_TOKEN_DO_NOT_USE"
        settings.TG_BOT_MODE = "polling"
        return settings

    @pytest.fixture
    def mock_telegram_response(self):
        """Create a mock Telegram API response."""
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "ok": True,
            "result": {
                "id": 123456789,
                "is_bot": True,
                "first_name": "TestBot",
                "username": "test_bot",
            }
        }
        return response

    def test_tgbot_info_contains_all_required_fields(self, mock_settings, mock_telegram_response):
        """TgBot info response must contain all required fields when bot is connected.
        
        **Validates: Requirements 5.2, 5.3, 5.4, 5.5**
        """
        async def mock_get(*args, **kwargs):
            return mock_telegram_response
        
        mock_client = MagicMock()
        mock_client.get = mock_get
        
        async def get_mock_client():
            return mock_client
        
        with patch("admin.routes_tg_bot.get_settings", return_value=mock_settings), \
             patch("admin.routes_tg_bot.get_http_client", side_effect=get_mock_client):
            
            from admin.routes_tg_bot import admin_tgbot_info
            
            mock_request = MagicMock()
            mock_request.app.state = MagicMock()
            mock_request.app.state.notifier_worker = None
            
            result = run_async(admin_tgbot_info(mock_request, user="admin"))
            
            assert result["ok"] is True
            assert "bot" in result
            
            bot = result["bot"]
            missing_fields = self.REQUIRED_FIELDS - set(bot.keys())
            assert not missing_fields, f"Missing required fields: {missing_fields}"

    def test_tgbot_info_returns_error_when_not_configured(self):
        """TgBot info should return error when bot token not configured.
        
        **Validates: Requirements 5.6**
        """
        mock_settings = MagicMock()
        mock_settings.TG_BOT_TOKEN = ""
        
        with patch("admin.routes_tg_bot.get_settings", return_value=mock_settings):
            from admin.routes_tg_bot import admin_tgbot_info
            
            mock_request = MagicMock()
            result = run_async(admin_tgbot_info(mock_request, user="admin"))
            
            assert result["ok"] is False
            assert "detail" in result
            assert "not configured" in result["detail"].lower()

    def test_tgbot_info_returns_error_when_not_connected(self, mock_settings):
        """TgBot info should return error when bot cannot connect.
        
        **Validates: Requirements 5.6**
        """
        mock_response = MagicMock()
        mock_response.status_code = 401
        
        async def mock_get(*args, **kwargs):
            return mock_response
        
        mock_client = MagicMock()
        mock_client.get = mock_get
        
        async def get_mock_client():
            return mock_client
        
        with patch("admin.routes_tg_bot.get_settings", return_value=mock_settings), \
             patch("admin.routes_tg_bot.get_http_client", side_effect=get_mock_client):
            
            from admin.routes_tg_bot import admin_tgbot_info
            
            mock_request = MagicMock()
            result = run_async(admin_tgbot_info(mock_request, user="admin"))
            
            assert result["ok"] is False
            assert "detail" in result
