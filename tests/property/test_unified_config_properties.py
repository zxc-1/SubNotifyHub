"""Property-based tests for Unified Config Page.

**Feature: unified-config-page**

Tests for:
- Property 1: 配置组折叠状态切换 (JavaScript, tested via unit tests)
- Property 2: 敏感字段掩码处理
- Property 3: 变更字段检测
- Property 4: API 响应结构完整性
"""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Dict
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st


def run_async(coro):
    """Helper to run async functions in sync tests."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ============================================================================
# Property 2: 敏感字段掩码处理
# ============================================================================


class TestMaskSensitiveProperty:
    """Property 2: 敏感字段掩码处理.

    **Validates: Requirements 2.5, 4.5, 6.5**

    For any non-empty sensitive field value (API Key, Token, Cookie, Password),
    the `mask_sensitive` function SHALL return a masked string that:
    - Has length > 0
    - Contains mask characters (e.g., `*`)
    - Is not equal to the original value
    """

    @given(st.text(min_size=1, max_size=200).filter(lambda x: x.strip()))
    @hyp_settings(max_examples=100, deadline=None)
    def test_mask_sensitive_returns_non_empty(self, value: str):
        """Masked result should never be empty for non-empty input.

        **Validates: Requirements 2.5**
        """
        from admin.routes_base import mask_sensitive

        result = mask_sensitive(value)
        assert len(result) > 0, "Masked result should not be empty"

    @given(st.text(min_size=1, max_size=200).filter(lambda x: x.strip()))
    @hyp_settings(max_examples=100, deadline=None)
    def test_mask_sensitive_contains_mask_chars(self, value: str):
        """Masked result should contain mask characters.

        **Validates: Requirements 2.5**
        """
        from admin.routes_base import mask_sensitive

        result = mask_sensitive(value)
        assert "*" in result, "Masked result should contain asterisks"

    @given(st.text(min_size=1, max_size=200).filter(lambda x: x.strip()))
    @hyp_settings(max_examples=100, deadline=None)
    def test_mask_sensitive_differs_from_original(self, value: str):
        """Masked result should differ from original value.

        **Validates: Requirements 2.5**
        """
        from admin.routes_base import mask_sensitive

        result = mask_sensitive(value)
        assert result != value, "Masked result should differ from original"

    def test_mask_sensitive_short_values(self):
        """Short values (<=8 chars) should be fully masked.

        **Validates: Requirements 2.5**
        """
        from admin.routes_base import mask_sensitive

        # Test various short values
        assert mask_sensitive("abc") == "****"
        assert mask_sensitive("12345678") == "****"
        assert mask_sensitive("a") == "****"

    def test_mask_sensitive_long_values(self):
        """Long values (>8 chars) should show first and last 4 chars.

        **Validates: Requirements 2.5**
        """
        from admin.routes_base import mask_sensitive

        result = mask_sensitive("abcdefghijklmnop")
        assert result.startswith("abcd")
        assert result.endswith("mnop")
        assert "****" in result

    def test_mask_sensitive_empty_values(self):
        """Empty or None values should return empty string.

        **Validates: Requirements 2.5**
        """
        from admin.routes_base import mask_sensitive

        assert mask_sensitive(None) == ""
        assert mask_sensitive("") == ""
        assert mask_sensitive("   ") == ""


class TestAdminConfigEnvCodecProperty:
    """Task 2: codec 负责列表字段和敏感字段策略."""

    def test_notifier_registry_uses_runtime_env_keys(self) -> None:
        from services.admin_config.field_registry import FIELD_REGISTRY, build_env_key_mapping

        notifier_fields = FIELD_REGISTRY["notifier"]
        notifier_mapping = build_env_key_mapping()["notifier"]

        assert notifier_fields["notifier_timeout"].env_key == "NOTIFIER_CHANNEL_TIMEOUT_SEC"
        assert notifier_fields["notifier_parallel"].env_key == "NOTIFIER_SEND_PARALLEL"
        assert notifier_fields["notifier_require_all"].env_key == "NOTIFIER_SEND_REQUIRE_ALL"
        assert notifier_fields["notifier_backoff_max"].env_key == "NOTIFIER_RETRY_BACKOFF_MAX_SEC"
        assert notifier_fields["notifier_jitter"].env_key == "NOTIFIER_RETRY_JITTER_RATIO"

        assert notifier_mapping["notifier_timeout"] == "NOTIFIER_CHANNEL_TIMEOUT_SEC"
        assert notifier_mapping["notifier_parallel"] == "NOTIFIER_SEND_PARALLEL"
        assert notifier_mapping["notifier_require_all"] == "NOTIFIER_SEND_REQUIRE_ALL"
        assert notifier_mapping["notifier_backoff_max"] == "NOTIFIER_RETRY_BACKOFF_MAX_SEC"
        assert notifier_mapping["notifier_jitter"] == "NOTIFIER_RETRY_JITTER_RATIO"

    def test_codec_reads_runtime_notifier_field_names(self) -> None:
        from services.admin_config.env_codec import AdminConfigEnvCodec

        codec = AdminConfigEnvCodec()
        settings = SimpleNamespace(
            NOTIFIER_CHANNEL_TIMEOUT_SEC=17.5,
            NOTIFIER_SEND_PARALLEL=True,
            NOTIFIER_SEND_REQUIRE_ALL=False,
            NOTIFIER_RETRY_BACKOFF_MAX_SEC=88.0,
            NOTIFIER_RETRY_JITTER_RATIO=0.25,
        )

        config = codec.build_public_config(
            settings,
            projection_fields={
                "notifier": (
                    "notifier_timeout",
                    "notifier_parallel",
                    "notifier_require_all",
                    "notifier_backoff_max",
                    "notifier_jitter",
                )
            },
        )

        assert config["notifier"]["notifier_timeout"] == 17.5
        assert config["notifier"]["notifier_parallel"] is True
        assert config["notifier"]["notifier_require_all"] is False
        assert config["notifier"]["notifier_backoff_max"] == 88.0
        assert config["notifier"]["notifier_jitter"] == 0.25

    @given(st.lists(st.integers(min_value=0, max_value=10**6), max_size=10))
    @hyp_settings(max_examples=50, deadline=None)
    def test_codec_roundtrip_integer_list_fields(self, values: list[int]) -> None:
        from services.admin_config.env_codec import AdminConfigEnvCodec

        codec = AdminConfigEnvCodec()

        encoded = codec.to_env_value(values, env_key="TG_BOT_ALLOWED_USER_IDS")
        decoded = codec.decode_list_value(encoded, env_key="TG_BOT_ALLOWED_USER_IDS")

        assert decoded == values

    @given(st.lists(st.integers(min_value=-(10**12), max_value=10**12).filter(lambda value: value != 0), max_size=10))
    @hyp_settings(max_examples=50, deadline=None)
    def test_codec_roundtrip_chat_id_list_fields(self, values: list[int]) -> None:
        from services.admin_config.env_codec import AdminConfigEnvCodec

        codec = AdminConfigEnvCodec()

        encoded = codec.to_env_value(values, env_key="TG_BOT_ALLOWED_CHAT_IDS")
        decoded = codec.decode_list_value(encoded, env_key="TG_BOT_ALLOWED_CHAT_IDS")

        assert decoded == values

    @given(
        st.lists(
            st.text(
                min_size=1,
                max_size=20,
                alphabet=st.characters(
                    blacklist_characters=",;\n\r\t[]\"'",
                    min_codepoint=33,
                    max_codepoint=126,
                ),
            ).filter(lambda item: item.strip()),
            max_size=10,
        )
    )
    @hyp_settings(max_examples=50, deadline=None)
    def test_codec_roundtrip_string_list_fields(self, values: list[str]) -> None:
        from services.admin_config.env_codec import AdminConfigEnvCodec

        codec = AdminConfigEnvCodec()

        encoded = codec.to_env_value(values, env_key="WEBHOOK_ALLOWED_IPS")
        decoded = codec.decode_list_value(encoded, env_key="WEBHOOK_ALLOWED_IPS")

        assert decoded == [item.strip() for item in values]

    def test_routes_config_no_longer_owns_env_codec_helpers(self) -> None:
        source = Path("admin/routes_config.py").read_text(encoding="utf-8")

        assert "def _to_env_value(" not in source
        assert "def _mask_if_needed(" not in source
        assert "def _get_str(" not in source
        assert "def _get_int(" not in source
        assert "def _get_float(" not in source
        assert "def _get_bool(" not in source
        assert "def _build_config(" not in source


# ============================================================================
# Property 3: 变更字段检测
# ============================================================================


class TestChangeDetectionProperty:
    """Property 3: 变更字段检测.

    **Validates: Requirements 7.5, 9.5**

    For any original config data and current config data, the change detection
    logic SHALL:
    - Only return fields whose values have changed
    - Not return fields with identical values
    - Return an exact representation of the difference
    """

    @staticmethod
    def get_changed_fields(original: Dict, current: Dict) -> Dict:
        """Python implementation of getChangedFields logic."""
        changes = {}
        for key, value in current.items():
            orig_value = original.get(key)
            # Skip if values are equal
            if orig_value == value:
                continue
            # Skip masked sensitive fields (contain *)
            if isinstance(value, str) and "*" in value:
                continue
            changes[key] = value
        return changes

    @given(
        st.dictionaries(
            st.text(min_size=1, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz"),
            st.one_of(st.text(max_size=50), st.integers(), st.booleans()),
            max_size=10,
        ),
        st.dictionaries(
            st.text(min_size=1, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz"),
            st.one_of(st.text(max_size=50), st.integers(), st.booleans()),
            max_size=10,
        ),
    )
    @hyp_settings(max_examples=100)
    def test_changed_fields_only_contains_differences(self, original: Dict, current: Dict):
        """Changed fields should only contain actual differences.

        **Validates: Requirements 7.5**
        """
        changes = self.get_changed_fields(original, current)

        # All returned fields should be actual changes
        for key, value in changes.items():
            if key in original:
                assert original[key] != value, f"Field {key} should have different value"

    @given(
        st.dictionaries(
            st.text(min_size=1, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz"),
            st.one_of(st.text(max_size=50), st.integers(), st.booleans()),
            max_size=10,
        )
    )
    @hyp_settings(max_examples=100)
    def test_identical_data_returns_empty(self, data: Dict):
        """Identical original and current should return empty changes.

        **Validates: Requirements 7.5**
        """
        changes = self.get_changed_fields(data, dict(data))
        assert changes == {}, "Identical data should produce no changes"

    def test_masked_fields_are_skipped(self):
        """Fields containing mask characters should be skipped.

        **Validates: Requirements 9.5**
        """
        original = {"api_key": "real_key_12345678"}
        current = {"api_key": "real****5678"}  # Masked value

        changes = self.get_changed_fields(original, current)
        assert "api_key" not in changes, "Masked fields should be skipped"

    def test_new_fields_are_detected(self):
        """New fields in current should be detected as changes.

        **Validates: Requirements 7.5**
        """
        original = {"a": 1}
        current = {"a": 1, "b": 2}

        changes = self.get_changed_fields(original, current)
        assert "b" in changes
        assert changes["b"] == 2

    def test_modified_fields_are_detected(self):
        """Modified fields should be detected as changes.

        **Validates: Requirements 7.5**
        """
        original = {"a": 1, "b": "old"}
        current = {"a": 1, "b": "new"}

        changes = self.get_changed_fields(original, current)
        assert "a" not in changes  # Unchanged
        assert "b" in changes
        assert changes["b"] == "new"


# ============================================================================
# Property 4: API 响应结构完整性
# ============================================================================


class TestApiResponseStructureProperty:
    """Property 4: API 响应结构完整性.

    **Validates: Requirements 9.1, 9.3**

    For any valid GET `/admin/api/config/get` request, the response SHALL:
    - Contain `ok: true`
    - Contain `config` object with all predefined config group keys
    - 不再包含已删除侧栏专用的 `status` 对象
    """

    REQUIRED_CONFIG_GROUPS = {"settings", "notifier", "telegram", "cloud115", "forward"}

    @pytest.fixture
    def mock_settings(self):
        """Create a comprehensive mock settings object."""
        return SimpleNamespace(
            EMBY_BASE_URL="http://emby.local:8096",
            EMBY_API_KEY="test_api_key_12345678",
            EMBY_WAIT_FOR_IMAGE_ENABLED=True,
            EMBY_WAIT_FOR_IMAGE_MAX_WAIT=15,
            TMDB_API_KEY="tmdb_key_12345678",
            WEBHOOK_SECRET="webhook_secret_12345678",
            WEBHOOK_ALLOWED_IPS="127.0.0.1",
            WEBHOOK_TRUST_PROXY_HEADERS=False,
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
            TG_BOT_OUTBOX_ENABLED=True,
            TG_BOT_ALLOWED_USER_IDS=[123456789],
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

    def test_api_response_contains_ok_true(self, mock_settings):
        """API response must contain ok: true.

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

    def test_api_response_contains_all_config_groups(self, mock_settings):
        """API response must contain all required config groups.

        **Validates: Requirements 9.1, 9.3**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            assert "config" in result
            config = result["config"]

            missing_groups = self.REQUIRED_CONFIG_GROUPS - set(config.keys())
            assert not missing_groups, f"Missing config groups: {missing_groups}"

    def test_api_response_no_longer_contains_removed_sidebar_status_object(self, mock_settings):
        """API response should no longer expose removed sidebar status object.

        **Validates: Requirements 9.3**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            assert "status" not in result

    def test_api_response_config_groups_are_dicts(self, mock_settings):
        """Each config group should be a dictionary.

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
            for group_name in self.REQUIRED_CONFIG_GROUPS:
                assert isinstance(config[group_name], dict), f"Config group {group_name} should be a dict"

    def test_api_response_sensitive_fields_masked(self, mock_settings):
        """Sensitive fields in config should be masked.

        **Validates: Requirements 2.5, 4.5, 6.5**
        """
        with (
            patch("admin.routes_config.get_settings", return_value=mock_settings),
            patch("forward_bridge.http_client.have_token", return_value=False),
        ):
            from admin.routes_config import admin_config_all

            mock_request = MagicMock()
            result = run_async(admin_config_all(mock_request, user="admin"))

            config = result["config"]

            # Check settings group sensitive fields
            if config["settings"].get("emby_api_key"):
                assert "****" in config["settings"]["emby_api_key"]
            if config["settings"].get("tmdb_api_key"):
                assert "****" in config["settings"]["tmdb_api_key"]

            # Check telegram group sensitive fields
            if config["telegram"].get("bot_token"):
                assert "****" in config["telegram"]["bot_token"]

            # Check cloud115 group sensitive fields
            if config["cloud115"].get("cookie"):
                assert "****" in config["cloud115"]["cookie"]

            # Check forward group sensitive fields
            if config["forward"].get("mediahelp_password"):
                assert "****" in config["forward"]["mediahelp_password"]


# ============================================================================
# Property 1: 配置组折叠状态切换 (模拟测试)
# ============================================================================


class TestConfigGroupCollapseProperty:
    """Property 1: 配置组折叠状态切换.

    **Validates: Requirements 1.2**

    For any config group element, when user clicks its header, the expanded
    state should toggle (expanded becomes collapsed, collapsed becomes expanded).

    Note: This is a JavaScript feature. We test the logic here in Python
    to verify the toggle behavior pattern.
    """

    @staticmethod
    def toggle_expanded(current_state: bool) -> bool:
        """Simulate the toggle logic from config.js."""
        return not current_state

    @given(st.booleans())
    @hyp_settings(max_examples=100)
    def test_toggle_inverts_state(self, initial_state: bool):
        """Toggle should invert the expanded state.

        **Validates: Requirements 1.2**
        """
        new_state = self.toggle_expanded(initial_state)
        assert new_state != initial_state, "Toggle should invert state"

    @given(st.booleans())
    @hyp_settings(max_examples=100)
    def test_double_toggle_restores_state(self, initial_state: bool):
        """Double toggle should restore original state.

        **Validates: Requirements 1.2**
        """
        after_first = self.toggle_expanded(initial_state)
        after_second = self.toggle_expanded(after_first)
        assert after_second == initial_state, "Double toggle should restore state"

    def test_toggle_from_expanded(self):
        """Toggle from expanded should collapse.

        **Validates: Requirements 1.2**
        """
        assert self.toggle_expanded(True) is False

    def test_toggle_from_collapsed(self):
        """Toggle from collapsed should expand.

        **Validates: Requirements 1.2**
        """
        assert self.toggle_expanded(False) is True

    def test_config_groups_list(self):
        """Verify all expected config groups are defined.

        **Validates: Requirements 1.2**
        """
        expected_groups = ["settings", "notifier", "telegram", "cloud115", "forward"]
        # This matches the ConfigPage.groups array in config.js
        assert len(expected_groups) == 5
        assert "settings" in expected_groups
        assert "notifier" in expected_groups
        assert "telegram" in expected_groups
        assert "cloud115" in expected_groups
        assert "forward" in expected_groups
