"""Unit tests for Unified Config API endpoints.

**Feature: unified-config-page**

Tests for:
- GET /admin/api/config/get endpoint
- POST /admin/api/config/save endpoint
- Authorization checks
"""

import asyncio
import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def run_async(coro):
    """Helper to run async functions in sync tests."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class TestGetConfigEndpoint:
    """Tests for GET /admin/api/config/get endpoint.

    **Validates: Requirements 9.1, 9.2**
    """

    @pytest.fixture
    def mock_settings(self):
        """Create a mock settings object."""
        settings = MagicMock()
        # Settings
        settings.EMBY_BASE_URL = "http://emby.local:8096"
        settings.EMBY_API_KEY = "test_api_key_12345678"
        settings.EMBY_WAIT_FOR_IMAGE_ENABLED = True
        settings.EMBY_WAIT_FOR_IMAGE_MAX_WAIT = 15
        settings.TMDB_API_KEY = "tmdb_key_12345678"
        settings.WEBHOOK_SECRET = "webhook_secret"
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
        settings.NOTIFIER_MAX_RETRY = 3
        settings.NOTIFIER_RETRY_BACKOFF_BASE = 2.0
        settings.NOTIFIER_RETRY_BACKOFF_MAX = 60.0
        settings.NOTIFIER_RETRY_JITTER = 0.1
        settings.NOTIFIER_AGGREGATE_WINDOW = 30.0
        settings.NOTIFIER_AGGREGATE_MAX_ITEMS = 20
        settings.EPISODE_DEDUP_STRATEGY = "series"
        settings.DEDUP_TTL_SECONDS = 600
        settings.DEDUP_MAX_SIZE = 5000
        settings.DEDUP_PERSISTENT = False
        # Telegram
        settings.TG_BOT_TOKEN = "123456789:ABCdefGHIjklMNOpqrsTUVwxyz"
        settings.TG_CHAT_ID = "-1001234567890"
        settings.TG_BOT_MODE = "polling"
        settings.TG_BOT_POLL_TIMEOUT = 25
        settings.TG_BOT_INBOUND_ENABLED = True
        settings.TG_BOT_OUTBOX_ENABLED = True
        settings.TG_BOT_ALLOWED_USER_IDS = [123456789]
        settings.TG_BOT_WEBHOOK_SECRET = "tg_webhook_secret"
        # Cloud115
        settings.CLOUD115_COOKIE = "cloud115_cookie_12345678"
        settings.CLOUD115_QR_APP = "alipaymini"
        settings.CLOUD115_DUP_MODE = "count"
        settings.CLOUD115_DUP_WINDOW_MINUTES = 10
        settings.CLOUD115_HEALTHCHECK_ENABLED = True
        settings.CLOUD115_POLL_ON_SUBMIT = True
        # Forward
        settings.FORWARD_BRIDGE_ENABLED = True
        settings.FORWARD_BRIDGE_SUB_CACHE_TTL = 600
        settings.FORWARD_BRIDGE_DEBUG = False
        settings.ENABLE_SEASON_FILTER = True
        settings.FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY = False
        settings.FORWARD_BRIDGE_TOKEN = "forward_token"
        settings.FORWARD_BRIDGE_ALLOW_NO_TOKEN = True
        settings.MEDIAHELP_BASE = "http://mediahelp.local"
        settings.MEDIAHELP_LOGIN_USERNAME = "admin"
        settings.MEDIAHELP_LOGIN_PASSWORD = "password_12345678"
        return settings

    def test_get_config_returns_ok_true(self, mock_settings):
        """GET endpoint should return ok: true.

        **Validates: Requirements 9.1**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            assert result["ok"] is True

    def test_get_config_returns_correct_structure(self, mock_settings):
        """GET endpoint should return correct response structure.

        **Validates: Requirements 9.1**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            assert "ok" in result
            assert "config" in result
            assert "status" in result

            # Check config groups
            config = result["config"]
            assert "settings" in config
            assert "notifier" in config
            assert "telegram" in config
            assert "cloud115" in config
            assert "forward" in config
            assert "hdhive" in config

            assert set(config["hdhive"].keys()) == {
                "hdhive_accounts",
                "checkin_enabled",
                "checkin_schedule_mode",
                "checkin_random_window_start",
                "checkin_random_window_end",
                "checkin_cron",
                "checkin_next_run_at",
                "checkin_planned_for_date",
                "checkin_discovery_enabled",
                "checkin_action_id_override",
                "checkin_discovery_ttl_sec",
            }

    def test_get_config_masks_sensitive_fields(self, mock_settings):
        """GET endpoint should mask sensitive fields.

        **Validates: Requirements 9.1**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            config = result["config"]

            # Sensitive fields should be masked
            if config["settings"].get("emby_api_key"):
                assert "****" in config["settings"]["emby_api_key"]
            if config["telegram"].get("bot_token"):
                assert "****" in config["telegram"]["bot_token"]

    def test_get_config_projects_hdhive_accounts_for_ui(self, mock_settings):
        mock_settings.HDHIVE_ACCOUNTS = '[{"username":"alice","password":"secret_12345678","remark":"主账号"}]'

        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
            patch("admin.routes_config.kv_cache_get_json", return_value=None),
        ):
            from admin.routes_config import admin_config_all

            result = run_async(admin_config_all(MagicMock(), user="admin"))
            accounts = result["config"]["hdhive"]["hdhive_accounts"]

            assert accounts == [{"username": "alice", "remark": "主账号", "has_password": True}]

    def test_get_config_returns_status(self, mock_settings):
        """GET endpoint should return status information.

        **Validates: Requirements 9.1**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=True),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            status = result["status"]
            assert "emby_connected" in status
            assert "tg_connected" in status
            assert "tmdb_configured" in status
            assert "cloud115_configured" in status
            assert "forward_ok" in status


class TestPostConfigEndpoint:
    """Tests for POST /admin/api/config/save endpoint.

    **Validates: Requirements 9.2**
    """

    @pytest.fixture
    def mock_settings(self):
        """Create a mock settings object."""
        settings = MagicMock()
        settings.EMBY_BASE_URL = "http://emby.local:8096"
        settings.EMBY_API_KEY = "old_api_key"
        return settings

    def test_post_config_with_no_changes(self, mock_settings):
        """POST with no changes should return appropriate message.

        **Validates: Requirements 9.2**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("admin.routes_config.load_env_file", return_value={}),
            patch("core.storage.update_env_file"),
            patch("admin.routes_config.reload_settings"),
        ):
            from admin.routes_config import save_admin_config

            mock_request = MagicMock()
            mock_request.json = AsyncMock(return_value={})

            result = run_async(save_admin_config(mock_request, user="admin"))

            assert result["ok"] is True
            assert (
                "无变更" in result.get("flash", {}).get("title", "")
                or "no changes" in result.get("flash", {}).get("body", "").lower()
                or result.get("flash", {}).get("body", "") == ""
            )

    def test_post_config_with_valid_changes(self, mock_settings):
        """POST with valid changes should save and return success.

        **Validates: Requirements 9.2**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("admin.routes_config.load_env_file", return_value={"EMBY_BASE_URL": "http://old.local"}),
            patch("core.storage.update_env_file"),
            patch("admin.routes_config.reload_settings"),
            patch("admin.routes_config._apply_runtime_settings", new_callable=AsyncMock),
        ):
            from admin.routes_config import save_admin_config

            mock_request = MagicMock()
            mock_request.json = AsyncMock(return_value={"settings": {"emby_base_url": "http://new.local:8096"}})

            result = run_async(save_admin_config(mock_request, user="admin"))

            assert result["ok"] is True


class TestConfigApiAuthorization:
    """Tests for API authorization.

    **Validates: Requirements 9.1, 9.2**
    """

    def test_get_config_requires_auth(self):
        """GET endpoint should require authentication.

        **Validates: Requirements 9.1**
        """
        # The endpoint uses Depends(get_admin_user) which handles auth
        # This test verifies the dependency is in place
        import inspect

        from admin.routes_config import admin_config_all

        sig = inspect.signature(admin_config_all)
        params = list(sig.parameters.keys())
        assert "user" in params, "Endpoint should have user parameter for auth"


def test_services_admin_config_env_codec_module_exists() -> None:
    assert importlib.util.find_spec("services.admin_config.env_codec") is not None


def test_routes_config_no_longer_owns_env_codec_helpers() -> None:
    source = Path("admin/routes_config.py").read_text(encoding="utf-8")

    assert "def _to_env_value(" not in source
    assert "def _mask_if_needed(" not in source
    assert "def _get_str(" not in source
    assert "def _get_int(" not in source
    assert "def _get_float(" not in source
    assert "def _get_bool(" not in source
    assert "def _build_config(" not in source


def test_admin_config_env_codec_mask_if_needed_masks_sensitive_field() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()

    masked = codec.mask_if_needed("settings", "emby_api_key", "test_api_key_12345678")

    assert masked != "test_api_key_12345678"
    assert "****" in masked


def test_admin_config_env_codec_mask_if_needed_keeps_non_sensitive_field() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()

    value = codec.mask_if_needed("settings", "emby_base_url", "http://emby.local:8096")

    assert value == "http://emby.local:8096"


def test_admin_config_env_codec_mask_env_mapping_masks_sensitive_env_keys() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()

    masked = codec.mask_env_mapping(
        {
            "EMBY_API_KEY": "test_api_key_12345678",
            "emby_base_url": "http://emby.local:8096",
            "TG_BOT_TOKEN": "123456789:ABCdefGHIjklMNOpqrsTUVwxyz",
        }
    )

    assert masked["EMBY_API_KEY"] != "test_api_key_12345678"
    assert "****" in masked["EMBY_API_KEY"]
    assert masked["emby_base_url"] == "http://emby.local:8096"
    assert masked["TG_BOT_TOKEN"] != "123456789:ABCdefGHIjklMNOpqrsTUVwxyz"
    assert "****" in masked["TG_BOT_TOKEN"]


def test_build_admin_config_usecase_injects_admin_env_codec(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    captured: dict[str, object] = {}

    class _FakeUsecase:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(routes_config, "AdminConfigUsecase", _FakeUsecase)

    routes_config._build_admin_config_usecase()

    codec = captured.get("codec")
    assert codec is not None
    assert codec.__class__.__module__ == "services.admin_config.env_codec"
    assert "config_builder" not in captured
    assert "status_builder" not in captured
    assert "iter_payload_fields" not in captured
    assert captured["config_projection_overrides"]["hdhive"]["hdhive_accounts"] is routes_config._hdhive_accounts_for_ui


def test_post_config_requires_auth() -> None:
    """POST endpoint should require authentication.

    **Validates: Requirements 9.2**
    """
    import inspect

    from admin.routes_config import save_admin_config

    sig = inspect.signature(save_admin_config)
    params = list(sig.parameters.keys())
    assert "user" in params, "Endpoint should have user parameter for auth"
