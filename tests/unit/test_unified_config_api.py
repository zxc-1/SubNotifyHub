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
from types import SimpleNamespace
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
        return SimpleNamespace(
            EMBY_BASE_URL="http://emby.local:8096",
            EMBY_API_KEY="test_api_key_12345678",
            EMBY_WAIT_FOR_IMAGE_ENABLED=True,
            EMBY_WAIT_FOR_IMAGE_MAX_WAIT=15,
            TMDB_API_KEY="tmdb_key_12345678",
            WEBHOOK_SECRET="webhook_secret",
            WEBHOOK_ALLOWED_IPS="127.0.0.1",
            WEBHOOK_TRUST_PROXY_HEADERS=False,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"],
            NOTIFIER_TYPES="telegram",
            NOTIFIER_MAX_QUEUE_SIZE=100,
            NOTIFIER_WORKER_CONCURRENCY=3,
            NOTIFIER_CHANNEL_TIMEOUT_SEC=17.5,
            NOTIFIER_ENQUEUE_TIMEOUT=2.0,
            NOTIFIER_SEND_PARALLEL=True,
            NOTIFIER_SEND_REQUIRE_ALL=False,
            NOTIFIER_DRY_RUN=False,
            NOTIFIER_MAX_RETRY=3,
            NOTIFIER_RETRY_BACKOFF_BASE=2.0,
            NOTIFIER_RETRY_BACKOFF_MAX_SEC=88.0,
            NOTIFIER_RETRY_JITTER_RATIO=0.25,
            NOTIFIER_AGGREGATE_WINDOW=30.0,
            NOTIFIER_AGGREGATE_MAX_ITEMS=20,
            EPISODE_DEDUP_STRATEGY="series",
            DEDUP_TTL_SECONDS=600,
            DEDUP_MAX_SIZE=5000,
            DEDUP_PERSISTENT=False,
            TG_BOT_TOKEN="123456789:ABCdefGHIjklMNOpqrsTUVwxyz",
            TG_CHAT_ID="-1001234567890",
            TG_BOT_MODE="polling",
            TG_BOT_POLL_TIMEOUT=25,
            TG_BOT_INBOUND_ENABLED=True,
            TG_OUTBOX_ENABLED=True,
            TG_BOT_ALLOWED_USER_IDS=[123456789],
            TG_BOT_ALLOWED_CHAT_IDS=[-1001234567890],
            TG_BOT_WEBHOOK_SECRET="tg_webhook_secret",
            CLOUD115_COOKIE="cloud115_cookie_12345678",
            CLOUD115_QR_APP="alipaymini",
            CLOUD115_DUP_MODE="count",
            CLOUD115_DUP_WINDOW_MINUTES=10,
            CLOUD115_HEALTHCHECK_ENABLED=True,
            CLOUD115_POLL_ON_SUBMIT=True,
            FORWARD_BRIDGE_ENABLED=True,
            FORWARD_BRIDGE_SUB_CACHE_TTL=600,
            FORWARD_BRIDGE_DEBUG=False,
            ENABLE_SEASON_FILTER=True,
            FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=False,
            FORWARD_BRIDGE_TOKEN="forward_token",
            FORWARD_BRIDGE_ALLOW_NO_TOKEN=True,
            MEDIAHELP_BASE="http://mediahelp.local",
            MEDIAHELP_LOGIN_USERNAME="admin",
            MEDIAHELP_LOGIN_PASSWORD="password_12345678",
        )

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
            assert "status" not in result

            # Check config groups
            config = result["config"]
            assert "settings" in config
            assert "notifier" in config
            assert "telegram" in config
            assert "cloud115" in config
            assert "forward" in config
            assert "hdhive" in config

            assert config["settings"]["webhook_trusted_proxy_ips"] == ["10.0.0.1/32"]
            assert config["telegram"]["allowed_chat_ids"] == [-1001234567890]
            assert config["forward"]["allow_no_token"] is True

            assert set(config["hdhive"].keys()) == {
                "hdhive_accounts",
                "login_discovery_enabled",
                "login_action_id_override",
                "login_discovery_ttl_sec",
                "resource_unlock_discovery_enabled",
                "resource_unlock_action_id_override",
                "resource_unlock_discovery_ttl_sec",
                "resource_url_discovery_enabled",
                "resource_url_action_id_override",
                "resource_url_discovery_ttl_sec",
                "encrypt_discovery_enabled",
                "encrypt_action_id_override",
                "encrypt_discovery_ttl_sec",
                "decrypt_discovery_enabled",
                "decrypt_action_id_override",
                "decrypt_discovery_ttl_sec",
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
            patch("services.admin_config.hdhive_accounts.kv_cache_get_json", return_value=None),
        ):
            from admin.routes_config import admin_config_all

            result = run_async(admin_config_all(MagicMock(), user="admin"))
            accounts = result["config"]["hdhive"]["hdhive_accounts"]

            assert accounts == [{"username": "alice", "remark": "主账号", "has_password": True}]

    def test_get_config_projects_hdhive_accounts_with_async_cache(self, mock_settings):
        mock_settings.HDHIVE_ACCOUNTS = '[{"username":"alice","password":"secret_12345678","remark":"主账号"}]'

        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
            patch(
                "services.admin_config.hdhive_accounts.kv_cache_get_json",
                side_effect=AssertionError("config/get must not call sync kv_cache_get_json"),
            ) as sync_get,
            patch(
                "services.admin_config.hdhive_accounts.kv_cache_get_json_async",
                new_callable=AsyncMock,
                create=True,
                return_value={"status": "success", "date": "2026-06-28"},
            ) as async_get,
        ):
            from admin.routes_config import admin_config_all

            result = run_async(admin_config_all(MagicMock(), user="admin"))
            accounts = result["config"]["hdhive"]["hdhive_accounts"]

            sync_get.assert_not_called()
            async_get.assert_awaited_once_with("hdhive:checkin:last:alice")
            assert accounts == [
                {
                    "username": "alice",
                    "remark": "主账号",
                    "has_password": True,
                    "last_checkin": {"status": "success", "date": "2026-06-28"},
                }
            ]

    def test_get_config_no_longer_returns_removed_sidebar_status_payload(self, mock_settings):
        """GET endpoint should no longer return removed sidebar status payload.

        **Validates: Requirements 9.1**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=True),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            assert "status" not in result

    def test_get_config_reads_runtime_notifier_field_names(self, mock_settings):
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
        ):
            from admin.routes_config import admin_config_all

            result = run_async(admin_config_all(MagicMock(), user="admin"))

            notifier = result["config"]["notifier"]
            assert notifier["notifier_timeout"] == 17.5
            assert notifier["notifier_parallel"] is True
            assert notifier["notifier_require_all"] is False
            assert notifier["notifier_backoff_max"] == 88.0
            assert notifier["notifier_jitter"] == 0.25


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


def test_admin_config_env_codec_int_list_only_falls_back_for_json_decode_error() -> None:
    import services.admin_config.env_codec as env_codec
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()

    with patch.object(env_codec.json, "loads", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            codec.decode_list_value("[1,2]", env_key="TG_BOT_ALLOWED_USER_IDS")


def test_admin_config_env_codec_chat_id_list_is_integer_list() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()

    assert codec.decode_list_value("[-100123, -42]", env_key="TG_BOT_ALLOWED_CHAT_IDS") == [-100123, -42]


def test_admin_config_env_codec_string_list_only_falls_back_for_json_decode_error() -> None:
    import services.admin_config.env_codec as env_codec
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()

    with patch.object(env_codec.json, "loads", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            codec.decode_list_value('["a","b"]', env_key="WEBHOOK_ALLOWED_IPS")


def test_build_admin_config_usecase_injects_admin_env_codec(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config
    from services.admin_config.hdhive_accounts import hdhive_accounts_for_ui_async, merge_hdhive_accounts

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
    assert "config_projection_overrides" not in captured
    assert captured["async_config_projection_overrides"]["hdhive"]["hdhive_accounts"] is hdhive_accounts_for_ui_async
    assert captured["hdhive_merger"] is merge_hdhive_accounts


def test_post_config_requires_auth() -> None:
    """POST endpoint should require authentication.

    **Validates: Requirements 9.2**
    """
    import inspect

    from admin.routes_config import save_admin_config

    sig = inspect.signature(save_admin_config)
    params = list(sig.parameters.keys())
    assert "user" in params, "Endpoint should have user parameter for auth"
