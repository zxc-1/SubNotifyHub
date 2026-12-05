from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal

MaskMode = Literal["partial", "full"]


@dataclass(frozen=True, slots=True)
class AdminConfigField:
    env_key: str
    sensitive: bool = False
    default: Any = None
    restart_required: bool = False
    # 只对 sensitive 字段生效。partial：首尾各留 4 位（token、API key、cookie，方便核对是哪一个）；
    # full：整串 "****"（账号密码，不透露任何字符和长度）。
    mask: MaskMode = "partial"


def _field(
    env_key: str,
    *,
    sensitive: bool = False,
    default: Any = None,
    restart_required: bool = False,
    mask: MaskMode = "partial",
) -> AdminConfigField:
    return AdminConfigField(
        env_key=env_key,
        sensitive=sensitive,
        default=default,
        restart_required=restart_required,
        mask=mask,
    )


# restart_required 只用于保存后提示「建议重启」，不影响是否生效：
# - False：读取方每次调 get_settings()，或保存流程（services/runtime/usecases.py apply_runtime_settings）会就地重建对应组件；
# - True：只在启动时读一次，或要等后台循环的下一轮才重读（例如 HDHive 的调度 planner）。
# default 只在 settings 取不到值时用来显示，必须和 Settings 的默认值一致（test_registry_defaults_match_settings_defaults）。
FIELD_REGISTRY: dict[str, dict[str, AdminConfigField]] = {
    "settings": {
        "emby_base_url": _field("EMBY_BASE_URL", default="", restart_required=False),
        "emby_api_key": _field("EMBY_API_KEY", sensitive=True, default="", restart_required=False),
        "emby_wait_image": _field("EMBY_WAIT_FOR_IMAGE_ENABLED", default=True, restart_required=False),
        "emby_wait_image_max": _field("EMBY_WAIT_FOR_IMAGE_MAX_WAIT", default=15, restart_required=False),
        "emby_wait_image_interval": _field("EMBY_WAIT_FOR_IMAGE_INTERVAL", default=3, restart_required=False),
        "emby_cover_probe_images": _field(
            "EMBY_COVER_PROBE_IMAGES_ENABLED",
            default=True,
            restart_required=False,
        ),
        "covers_fast_probe": _field("COVERS_FAST_PROBE_ENABLED", default=True, restart_required=False),
        "covers_fast_probe_budget_ms": _field("COVERS_FAST_PROBE_BUDGET_MS", default=350, restart_required=False),
        "tmdb_api_key": _field("TMDB_API_KEY", sensitive=True, default="", restart_required=False),
        "tmdb_safe_early_stop": _field("TMDB_SAFE_EARLY_STOP", default=True, restart_required=False),
        "tmdb_enable_external_id_recall": _field("TMDB_ENABLE_EXTERNAL_ID_RECALL", default=True, restart_required=False),
        "tmdb_external_id_recall_timeout_sec": _field("TMDB_EXTERNAL_ID_RECALL_TIMEOUT_SEC", default=6.0, restart_required=False),
        "tmdb_external_id_recall_providers": _field(
            "TMDB_EXTERNAL_ID_RECALL_PROVIDERS",
            default="imdb_suggest,douban_suggest",
            restart_required=False,
        ),
        "webhook_secret": _field("WEBHOOK_SECRET", sensitive=True, default="", restart_required=False),
        "webhook_allowed_ips": _field("WEBHOOK_ALLOWED_IPS", default=(), restart_required=False),
        "webhook_trust_proxy": _field("WEBHOOK_TRUST_PROXY_HEADERS", default=False, restart_required=False),
        "webhook_trusted_proxy_ips": _field("WEBHOOK_TRUSTED_PROXY_IPS", default=(), restart_required=False),
        # api/metrics.py 每次请求都调 get_settings() 取 token，保存热重载后立即生效
        "metrics_token": _field("METRICS_TOKEN", sensitive=True, default="", restart_required=False),
    },
    "media_workflows": {
        "enabled": _field("MEDIA_WORKFLOWS_ENABLED", default=False, restart_required=True),
        "subscription_backend": _field("MEDIA_SUBSCRIPTION_BACKEND", default="mediahelp", restart_required=True),
        "db_path": _field("MEDIA_WORKFLOWS_DB_PATH", default="/data/media_workflows/runtime.db", restart_required=True),
        "strm_allowed_roots": _field("MEDIA_STRM_ALLOWED_ROOTS", default=(), restart_required=True),
    },
    "notifier": {
        "notifier_types": _field("NOTIFIER_TYPES", default="", restart_required=False),
        "notifier_queue_size": _field("NOTIFIER_MAX_QUEUE_SIZE", default=800, restart_required=False),
        "notifier_concurrency": _field("NOTIFIER_WORKER_CONCURRENCY", default=3, restart_required=False),
        "notifier_timeout": _field("NOTIFIER_CHANNEL_TIMEOUT_SEC", default=15.0, restart_required=False),
        "notifier_enqueue_timeout": _field("NOTIFIER_ENQUEUE_TIMEOUT", default=2.0, restart_required=False),
        "notifier_parallel": _field("NOTIFIER_SEND_PARALLEL", default=False, restart_required=False),
        "notifier_require_all": _field("NOTIFIER_SEND_REQUIRE_ALL", default=True, restart_required=False),
        "notifier_dry_run": _field("NOTIFIER_DRY_RUN", default=False, restart_required=False),
        "notifier_max_retry": _field("NOTIFIER_MAX_RETRY", default=3, restart_required=False),
        "notifier_backoff_base": _field("NOTIFIER_RETRY_BACKOFF_BASE", default=2.0, restart_required=False),
        "notifier_backoff_max": _field("NOTIFIER_RETRY_BACKOFF_MAX_SEC", default=60.0, restart_required=False),
        "notifier_jitter": _field("NOTIFIER_RETRY_JITTER_RATIO", default=0.1, restart_required=False),
        "notifier_agg_window": _field("NOTIFIER_AGGREGATE_WINDOW", default=30.0, restart_required=False),
        "notifier_agg_max": _field("NOTIFIER_AGGREGATE_MAX_ITEMS", default=20, restart_required=False),
        "episode_dedup_strategy": _field("EPISODE_DEDUP_STRATEGY", default="series", restart_required=False),
        "dedup_ttl": _field("DEDUP_TTL_SECONDS", default=600, restart_required=False),
        "dedup_max_size": _field("DEDUP_MAX_SIZE", default=5000, restart_required=False),
        "dedup_persistent": _field("DEDUP_PERSISTENT", default=False, restart_required=False),
    },
    "telegram": {
        "bot_token": _field("TG_BOT_TOKEN", sensitive=True, default="", restart_required=False),
        "chat_id": _field("TG_CHAT_ID", default="", restart_required=False),
        "bot_mode": _field("TG_BOT_MODE", default="polling", restart_required=False),
        "poll_timeout": _field("TG_BOT_POLL_TIMEOUT", default=25, restart_required=False),
        "inbound_enabled": _field("TG_BOT_INBOUND_ENABLED", default=True, restart_required=False),
        "outbox_enabled": _field("TG_OUTBOX_ENABLED", default=True, restart_required=False),
        "allowed_user_ids": _field("TG_BOT_ALLOWED_USER_IDS", default=(), restart_required=False),
        "allowed_chat_ids": _field("TG_BOT_ALLOWED_CHAT_IDS", default=(), restart_required=False),
        "webhook_secret": _field("TG_BOT_WEBHOOK_SECRET", sensitive=True, default="", restart_required=False),
    },
    "cloud115": {
        "cookie": _field("CLOUD115_COOKIE", sensitive=True, default="", restart_required=False),
        "open_access_token": _field("CLOUD115_OPEN_ACCESS_TOKEN", sensitive=True, default="", restart_required=False),
        "open_refresh_token": _field("CLOUD115_OPEN_REFRESH_TOKEN", sensitive=True, default="", restart_required=False),
        "qr_app": _field("CLOUD115_QR_APP", default="alipaymini", restart_required=False),
        "dup_mode": _field("CLOUD115_DUP_MODE", default="", restart_required=False),
        "dup_window": _field("CLOUD115_DUP_WINDOW_MINUTES", default=10, restart_required=False),
        "health_enabled": _field("CLOUD115_HEALTHCHECK_ENABLED", default=True, restart_required=True),
        "poll_on_submit": _field("CLOUD115_POLL_ON_SUBMIT", default=True, restart_required=False),
        # netdisk-rapid 字段：保存后由 services.runtime._rebuild_netdisk_rapid_if_needed
        # 就地重建运行时（tear down + startup），OpenList/115 新配置立即生效，无需重启。
        "rapid_enabled": _field("NETDISK_RAPID_ENABLED", default=True, restart_required=False),
        "rapid_batch_max_concurrency": _field("NETDISK_RAPID_BATCH_MAX_CONCURRENCY", default=2, restart_required=False),
        "rapid_temp_resource_ttl_seconds": _field("NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS", default=3600, restart_required=False),
        "rapid_cleanup_interval_seconds": _field("NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS", default=300, restart_required=False),
        "rapid_cleanup_batch_size": _field("NETDISK_RAPID_CLEANUP_BATCH_SIZE", default=20, restart_required=False),
        "rapid_spool_max_bytes": _field("NETDISK_RAPID_SPOOL_MAX_BYTES", default=100 * 1024**3, restart_required=False),
        "rapid_spool_min_free_bytes": _field("NETDISK_RAPID_SPOOL_MIN_FREE_BYTES", default=1024**3, restart_required=False),
    },
    "crawler_cd2": {
        "enabled": _field("CRAWLER_DELIVER_CD2_ENABLED", default=False, restart_required=False),
        "save_path": _field("CRAWLER_SAVE_PATH_CD2", default="", restart_required=False),
        "mode": _field("CRAWLER_DELIVER_CD2_MODE", default="cloudapi", restart_required=False),
        "base_url": _field("CRAWLER_DELIVER_CD2_BASE_URL", default="", restart_required=False),
        "username": _field("CRAWLER_DELIVER_CD2_USERNAME", default="", restart_required=False),
        "password": _field("CRAWLER_DELIVER_CD2_PASSWORD", sensitive=True, default="", restart_required=False, mask="full"),
        "grpc_addr": _field("CRAWLER_DELIVER_CD2_GRPC_ADDR", default="", restart_required=False),
        "token": _field("CRAWLER_DELIVER_CD2_TOKEN", sensitive=True, default="", restart_required=False),
        "cloud_name": _field("CRAWLER_DELIVER_CD2_CLOUD_NAME", default="", restart_required=False),
        "cloud_account_id": _field("CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID", default="", restart_required=False),
        "auto_mkdir": _field("CRAWLER_DELIVER_CD2_AUTO_MKDIR", default=True, restart_required=False),
        "webhook_secret": _field("CRAWLER_DELIVER_CD2_WEBHOOK_SECRET", sensitive=True, default="", restart_required=False),
    },
    "forward": {
        "enabled": _field("FORWARD_BRIDGE_ENABLED", default=True, restart_required=False),
        "debug": _field("FORWARD_BRIDGE_DEBUG", default=False, restart_required=False),
        "season_filter": _field("ENABLE_SEASON_FILTER", default=False, restart_required=False),
        "sub_cache_ttl": _field("FORWARD_BRIDGE_SUB_CACHE_TTL", default=600, restart_required=False),
        "rex_session_ttl_days": _field("REX_SESSION_TTL_DAYS", default=30, restart_required=False),
        "rex_session_auto_renew": _field("REX_SESSION_AUTO_RENEW", default=True, restart_required=False),
        "mediahelp_base": _field("MEDIAHELP_BASE", default="", restart_required=False),
        "mediahelp_username": _field("MEDIAHELP_LOGIN_USERNAME", default="", restart_required=True),
        "mediahelp_password": _field("MEDIAHELP_LOGIN_PASSWORD", sensitive=True, default="", restart_required=True, mask="full"),
        "token": _field("FORWARD_BRIDGE_TOKEN", sensitive=True, default="", restart_required=False),
        "allow_no_token": _field("FORWARD_BRIDGE_ALLOW_NO_TOKEN", default=False, restart_required=False),
        "allow_public_notify": _field("FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY", default=False, restart_required=False),
    },
    "hdhive": {
        # 签到现读；TG 解锁的登录缓存由保存流程清掉（services/runtime/usecases.py _reset_hdhive_login_cache）。
        "hdhive_accounts": _field("HDHIVE_ACCOUNTS", sensitive=True, default=(), restart_required=False),
        "login_discovery_enabled": _field("HDHIVE_LOGIN_DISCOVERY_ENABLED", default=True, restart_required=False),
        "login_action_id_override": _field("HDHIVE_LOGIN_ACTION_ID_OVERRIDE", default="", restart_required=False),
        "login_discovery_ttl_sec": _field("HDHIVE_LOGIN_DISCOVERY_TTL_SEC", default=30 * 86400, restart_required=False),
        "resource_unlock_discovery_enabled": _field(
            "HDHIVE_RESOURCE_UNLOCK_DISCOVERY_ENABLED",
            default=True,
            restart_required=False,
        ),
        "resource_unlock_action_id_override": _field(
            "HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE",
            default="",
            restart_required=False,
        ),
        "resource_unlock_discovery_ttl_sec": _field(
            "HDHIVE_RESOURCE_UNLOCK_DISCOVERY_TTL_SEC",
            default=30 * 86400,
            restart_required=False,
        ),
        "resource_url_discovery_enabled": _field(
            "HDHIVE_RESOURCE_URL_DISCOVERY_ENABLED",
            default=True,
            restart_required=False,
        ),
        "resource_url_action_id_override": _field(
            "HDHIVE_RESOURCE_URL_ACTION_ID_OVERRIDE",
            default="",
            restart_required=False,
        ),
        "resource_url_discovery_ttl_sec": _field(
            "HDHIVE_RESOURCE_URL_DISCOVERY_TTL_SEC",
            default=30 * 86400,
            restart_required=False,
        ),
        "encrypt_discovery_enabled": _field("HDHIVE_ENCRYPT_DISCOVERY_ENABLED", default=True, restart_required=False),
        "encrypt_action_id_override": _field("HDHIVE_ENCRYPT_ACTION_ID_OVERRIDE", default="", restart_required=False),
        "encrypt_discovery_ttl_sec": _field("HDHIVE_ENCRYPT_DISCOVERY_TTL_SEC", default=30 * 86400, restart_required=False),
        "decrypt_discovery_enabled": _field("HDHIVE_DECRYPT_DISCOVERY_ENABLED", default=True, restart_required=False),
        "decrypt_action_id_override": _field("HDHIVE_DECRYPT_ACTION_ID_OVERRIDE", default="", restart_required=False),
        "decrypt_discovery_ttl_sec": _field("HDHIVE_DECRYPT_DISCOVERY_TTL_SEC", default=30 * 86400, restart_required=False),
        "checkin_enabled": _field("HDHIVE_CHECKIN_ENABLED", default=False, restart_required=True),
        "checkin_schedule_mode": _field("HDHIVE_CHECKIN_SCHEDULE_MODE", default="random", restart_required=True),
        "checkin_random_window_start": _field(
            "HDHIVE_CHECKIN_RANDOM_WINDOW_START",
            default="08:00",
            restart_required=True,
        ),
        "checkin_random_window_end": _field(
            "HDHIVE_CHECKIN_RANDOM_WINDOW_END",
            default="22:00",
            restart_required=True,
        ),
        "checkin_cron": _field("HDHIVE_CHECKIN_CRON", default="5 9 * * *", restart_required=True),
        "checkin_discovery_enabled": _field("HDHIVE_CHECKIN_DISCOVERY_ENABLED", default=True, restart_required=False),
        "checkin_action_id_override": _field("HDHIVE_CHECKIN_ACTION_ID_OVERRIDE", default="", restart_required=False),
        "checkin_discovery_ttl_sec": _field("HDHIVE_CHECKIN_DISCOVERY_TTL_SEC", default=30 * 86400, restart_required=False),
    },
}


def build_env_key_mapping() -> dict[str, dict[str, str]]:
    return {section: {field_name: field.env_key for field_name, field in fields.items()} for section, fields in FIELD_REGISTRY.items()}


def build_default_mapping() -> dict[str, dict[str, Any]]:
    return {section: {field_name: field.default for field_name, field in fields.items()} for section, fields in FIELD_REGISTRY.items()}


def build_sensitive_field_pairs() -> set[tuple[str, str]]:
    return {(section, field_name) for section, fields in FIELD_REGISTRY.items() for field_name, field in fields.items() if field.sensitive}


def build_restart_required_env_keys() -> set[str]:
    return {field.env_key for fields in FIELD_REGISTRY.values() for field in fields.values() if field.restart_required}


def resolve_restart_required_keys(changed_keys: Iterable[str]) -> list[str]:
    restart_required_env_keys = build_restart_required_env_keys()
    resolved: list[str] = []
    for key in changed_keys or ():
        env_key = str(key or "").strip().upper()
        if env_key and env_key in restart_required_env_keys:
            resolved.append(env_key)
    return resolved


__all__ = [
    "AdminConfigField",
    "FIELD_REGISTRY",
    "build_default_mapping",
    "build_env_key_mapping",
    "build_restart_required_env_keys",
    "build_sensitive_field_pairs",
    "resolve_restart_required_keys",
]
