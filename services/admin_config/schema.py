from __future__ import annotations

from typing import Any

from core.webhook_security import get_proxy_header_hint
from services.admin_config.field_registry import FIELD_REGISTRY
from services.admin_config.hdhive_accounts import hdhive_accounts_for_ui, hdhive_accounts_for_ui_async

DEFAULT_PUBLIC_CONFIG_FIELDS: dict[str, tuple[str, ...]] = {
    "settings": (
        "emby_base_url",
        "emby_api_key",
        "emby_wait_image",
        "emby_wait_image_max",
        "emby_wait_image_interval",
        "tmdb_api_key",
        "tmdb_safe_early_stop",
        "tmdb_enable_external_id_recall",
        "tmdb_external_id_recall_timeout_sec",
        "tmdb_external_id_recall_providers",
        "webhook_secret",
        "webhook_allowed_ips",
        "webhook_trust_proxy",
        "webhook_trusted_proxy_ips",
        "metrics_token",
    ),
    "media_workflows": ("enabled", "subscription_backend", "db_path", "strm_allowed_roots"),
    "notifier": (
        "notifier_types",
        "notifier_queue_size",
        "notifier_concurrency",
        "notifier_timeout",
        "notifier_enqueue_timeout",
        "notifier_parallel",
        "notifier_require_all",
        "notifier_dry_run",
        "notifier_max_retry",
        "notifier_backoff_base",
        "notifier_backoff_max",
        "notifier_jitter",
        "notifier_agg_window",
        "notifier_agg_max",
        "episode_dedup_strategy",
        "dedup_ttl",
        "dedup_max_size",
        "dedup_persistent",
    ),
    "telegram": (
        "bot_token",
        "chat_id",
        "bot_mode",
        "poll_timeout",
        "inbound_enabled",
        "outbox_enabled",
        "allowed_user_ids",
        "allowed_chat_ids",
        "webhook_secret",
    ),
    "cloud115": (
        "cookie",
        "qr_app",
        "dup_mode",
        "dup_window",
        "health_enabled",
        "poll_on_submit",
        "rapid_enabled",
        "rapid_batch_max_concurrency",
        "rapid_temp_resource_ttl_seconds",
        "rapid_cleanup_interval_seconds",
        "rapid_cleanup_batch_size",
        "rapid_spool_max_bytes",
        "rapid_spool_min_free_bytes",
    ),
    "forward": (
        "rex_session_ttl_days",
        "rex_session_auto_renew",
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
    ),
    "crawler_cd2": (
        "enabled",
        "save_path",
        "mode",
        "base_url",
        "username",
        "password",
        "grpc_addr",
        "token",
        "cloud_name",
        "cloud_account_id",
        "auto_mkdir",
        "webhook_secret",
    ),
    "hdhive": (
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
        "checkin_discovery_enabled",
        "checkin_action_id_override",
        "checkin_discovery_ttl_sec",
    ),
}

# 导出是完整迁移契约，不能复用 UI 投影的隐藏字段子集。
# 以导入同源的字段注册表生成，保证“可导入”字段都能被导出。
DEFAULT_EXPORT_CONFIG_FIELDS: dict[str, tuple[str, ...]] = {section: tuple(fields) for section, fields in FIELD_REGISTRY.items()}


def build_default_projection_overrides() -> dict[str, dict[str, Any]]:
    return {"hdhive": {"hdhive_accounts": hdhive_accounts_for_ui}}


def build_default_async_projection_overrides() -> dict[str, dict[str, Any]]:
    # webhook_proxy_hint 是运行时观察（core.webhook_security），只读：不在 FIELD_REGISTRY 里，保存会被当成未知字段拒绝，也不进导出。
    return {
        "settings": {"webhook_proxy_hint": get_proxy_header_hint},
        "hdhive": {"hdhive_accounts": hdhive_accounts_for_ui_async},
    }


__all__ = [
    "DEFAULT_EXPORT_CONFIG_FIELDS",
    "DEFAULT_PUBLIC_CONFIG_FIELDS",
    "build_default_async_projection_overrides",
    "build_default_projection_overrides",
]
