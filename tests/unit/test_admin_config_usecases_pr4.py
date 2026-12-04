from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import build_env_key_mapping, resolve_restart_required_keys
from services.admin_config.usecases import AdminConfigUsecase


def test_routes_config_no_longer_owns_hdhive_account_merge_logic() -> None:
    source = Path("admin/routes_config.py").read_text(encoding="utf-8")

    assert "def _parse_hdhive_accounts_raw(" not in source
    assert "def _hdhive_accounts_for_ui(" not in source
    assert "def _merge_hdhive_accounts(" not in source


def test_admin_config_schema_exposes_hdhive_projection_fields() -> None:
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    assert "hdhive" in DEFAULT_PUBLIC_CONFIG_FIELDS
    assert "hdhive_accounts" in DEFAULT_PUBLIC_CONFIG_FIELDS["hdhive"]
    assert "checkin_cron" in DEFAULT_PUBLIC_CONFIG_FIELDS["hdhive"]


def test_admin_config_usecase_exposes_pr4_methods() -> None:
    assert callable(getattr(AdminConfigUsecase, "build_unified_config", None))
    assert callable(getattr(AdminConfigUsecase, "save_unified_config", None))


def test_env_codec_reads_telegram_outbox_enabled_from_runtime_key() -> None:
    config = AdminConfigEnvCodec().build_public_config(SimpleNamespace(TG_OUTBOX_ENABLED=False))

    assert config["telegram"]["outbox_enabled"] is False


@pytest.mark.asyncio
async def test_save_unified_config_writes_telegram_outbox_runtime_key() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: {"TG_OUTBOX_ENABLED": "0"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        config_key_mapping=build_env_key_mapping(),
        codec=AdminConfigEnvCodec(),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"telegram": {"outbox_enabled": True}}, app=object(), user="admin")

    assert result["ok"] is True
    assert calls == [
        ({"TG_OUTBOX_ENABLED": "1"}, True),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_never_persists_masked_secret_placeholder() -> None:
    # 回归：前端把 GET 返回的脱敏占位符（mask 的不动点，如 "UID=****abcd"）原样回填提交时，
    # 即便该密钥此前从未存过（old_value is None），也绝不能把脱敏值当真值写入 .env，
    # 否则 115 凭据会被假密钥覆盖 → 运行时 401/传输未配置。
    persisted: dict[str, str | None] = {}
    uc = AdminConfigUsecase(
        env_loader=lambda: {},  # Cookie 此前不存在
        env_updater=lambda changes, verify: persisted.update(changes) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=lambda *_a, **_k: None,
        config_key_mapping=build_env_key_mapping(),
        codec=AdminConfigEnvCodec(),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    masked = await uc.save_unified_config({"cloud115": {"cookie": "UID=****abcd"}}, app=object(), user="admin")
    assert masked["ok"] is True
    assert "CLOUD115_COOKIE" not in persisted  # 脱敏占位符被跳过

    real = "UID=synthetic-user; CID=synthetic-client; SEID=synthetic-session"
    ok = await uc.save_unified_config({"cloud115": {"cookie": real}}, app=object(), user="admin")
    assert ok["ok"] is True
    assert persisted["CLOUD115_COOKIE"] == real  # 真值正常写入


@pytest.mark.asyncio
async def test_save_unified_config_rejects_invalid_forward_allow_no_token_string() -> None:
    updates: list[tuple[dict[str, str | None], bool]] = []
    uc = AdminConfigUsecase(
        env_loader=lambda: {},
        env_updater=lambda changes, verify=True: updates.append((dict(changes), verify)) or True,
        strict_reload_settings_fn=lambda: None,
        config_key_mapping=build_env_key_mapping(),
    )

    result = await uc.save_unified_config({"forward": {"allow_no_token": "maybe"}}, app=None, user="admin")

    assert result["ok"] is False
    assert "forward.allow_no_token" in str(result.get("detail") or "")
    assert updates == []


@pytest.mark.asyncio
async def test_save_unified_config_rejects_invalid_webhook_allowed_ips() -> None:
    updates: list[tuple[dict[str, str | None], bool]] = []
    uc = AdminConfigUsecase(
        env_loader=lambda: {},
        env_updater=lambda changes, verify=True: updates.append((dict(changes), verify)) or True,
        strict_reload_settings_fn=lambda: None,
        config_key_mapping=build_env_key_mapping(),
    )

    result = await uc.save_unified_config({"settings": {"webhook_allowed_ips": ["not-a-cidr"]}}, app=None, user="admin")

    assert result["ok"] is False
    assert "settings.webhook_allowed_ips" in str(result.get("detail") or "")
    assert updates == []


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["not-a-chat-id", "()"])
async def test_save_unified_config_rejects_invalid_telegram_allowed_chat_ids_string(raw: str) -> None:
    updates: list[tuple[dict[str, str | None], bool]] = []
    uc = AdminConfigUsecase(
        env_loader=lambda: {},
        env_updater=lambda changes, verify=True: updates.append((dict(changes), verify)) or True,
        strict_reload_settings_fn=lambda: None,
        config_key_mapping=build_env_key_mapping(),
    )

    result = await uc.save_unified_config({"telegram": {"allowed_chat_ids": raw}}, app=None, user="admin")

    assert result["ok"] is False
    assert "telegram.allowed_chat_ids" in str(result.get("detail") or "")
    assert updates == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload_value", "expected_env"),
    [
        (["127.0.0.1", "10.0.0.0/24"], '["127.0.0.1", "10.0.0.0/24"]'),
        ("127.0.0.1,10.0.0.0/24", '["127.0.0.1", "10.0.0.0/24"]'),
    ],
)
async def test_save_unified_config_accepts_valid_webhook_allowed_ips(payload_value: object, expected_env: str) -> None:
    updates: list[tuple[dict[str, str | None], bool]] = []
    uc = AdminConfigUsecase(
        env_loader=lambda: {},
        env_updater=lambda changes, verify=True: updates.append((dict(changes), verify)) or True,
        strict_reload_settings_fn=lambda: None,
        config_key_mapping=build_env_key_mapping(),
    )

    result = await uc.save_unified_config({"settings": {"webhook_allowed_ips": payload_value}}, app=None, user="admin")

    assert result["ok"] is True
    assert updates == [({"WEBHOOK_ALLOWED_IPS": expected_env}, True)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload_value", "expected_env"),
    [
        (["10.0.0.1/32"], '["10.0.0.1/32"]'),
        ("10.0.0.1/32,10.0.0.2", '["10.0.0.1/32", "10.0.0.2"]'),
    ],
)
async def test_save_unified_config_accepts_valid_webhook_trusted_proxy_ips(payload_value: object, expected_env: str) -> None:
    updates: list[tuple[dict[str, str | None], bool]] = []
    uc = AdminConfigUsecase(
        env_loader=lambda: {},
        env_updater=lambda changes, verify=True: updates.append((dict(changes), verify)) or True,
        strict_reload_settings_fn=lambda: None,
        config_key_mapping=build_env_key_mapping(),
    )

    result = await uc.save_unified_config({"settings": {"webhook_trusted_proxy_ips": payload_value}}, app=None, user="admin")

    assert result["ok"] is True
    assert updates == [({"WEBHOOK_TRUSTED_PROXY_IPS": expected_env}, True)]


@pytest.mark.asyncio
async def test_save_unified_config_rejects_invalid_webhook_trusted_proxy_ips() -> None:
    updates: list[tuple[dict[str, str | None], bool]] = []
    uc = AdminConfigUsecase(
        env_loader=lambda: {},
        env_updater=lambda changes, verify=True: updates.append((dict(changes), verify)) or True,
        strict_reload_settings_fn=lambda: None,
        config_key_mapping=build_env_key_mapping(),
    )

    result = await uc.save_unified_config({"settings": {"webhook_trusted_proxy_ips": ["not-a-cidr"]}}, app=None, user="admin")

    assert result["ok"] is False
    assert "settings.webhook_trusted_proxy_ips" in str(result.get("detail") or "")
    assert updates == []


@pytest.mark.parametrize("raw", ["false", "0", "no", "off", False])
def test_env_codec_reads_string_false_bool_field_as_false(raw: object) -> None:
    settings = SimpleNamespace(FORWARD_BRIDGE_ALLOW_NO_TOKEN=raw)

    value = AdminConfigEnvCodec().read_field_value(settings, section="forward", field_name="allow_no_token")

    assert value is False


@pytest.mark.parametrize(
    ("section", "field_name", "env_key", "raw", "expected"),
    [
        # 未设置按「不允许」显示，和 forward_bridge 的默认拒绝一致
        ("forward", "allow_no_token", "FORWARD_BRIDGE_ALLOW_NO_TOKEN", "", False),
        ("forward", "allow_no_token", "FORWARD_BRIDGE_ALLOW_NO_TOKEN", "maybe", False),
        ("forward", "allow_no_token", "FORWARD_BRIDGE_ALLOW_NO_TOKEN", None, False),
        ("forward", "allow_public_notify", "FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY", "", False),
        ("forward", "allow_public_notify", "FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY", "maybe", False),
        ("forward", "allow_public_notify", "FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY", None, False),
    ],
)
def test_env_codec_bool_field_falls_back_to_field_default(
    section: str,
    field_name: str,
    env_key: str,
    raw: object,
    expected: bool,
) -> None:
    settings = SimpleNamespace() if raw is None else SimpleNamespace(**{env_key: raw})

    value = AdminConfigEnvCodec().read_field_value(settings, section=section, field_name=field_name)

    assert value is expected


@pytest.mark.parametrize("raw", ["true", "1", "yes", "on", True])
def test_env_codec_reads_string_true_bool_field_as_true(raw: object) -> None:
    settings = SimpleNamespace(FORWARD_BRIDGE_ALLOW_NO_TOKEN=raw)

    value = AdminConfigEnvCodec().read_field_value(settings, section="forward", field_name="allow_no_token")

    assert value is True


def test_resolve_restart_required_keys_excludes_runtime_notifier_retry_tuning() -> None:
    # EPISODE_DEDUP_STRATEGY 每次入库都重新读 get_settings()（application/usecases/ingest_emby_webhook.py），不需要重启。
    assert (
        resolve_restart_required_keys(
            [
                "NOTIFIER_RETRY_BACKOFF_MAX_SEC",
                "NOTIFIER_RETRY_JITTER_RATIO",
                "EPISODE_DEDUP_STRATEGY",
            ]
        )
        == []
    )


# 保存后立即生效的字段：读取方每次都调 get_settings()，或保存流程会就地重建对应组件。
_HOT_READ_ENV_KEYS = [
    "EMBY_BASE_URL",
    "EMBY_API_KEY",
    "EMBY_WAIT_FOR_IMAGE_ENABLED",
    "EMBY_WAIT_FOR_IMAGE_MAX_WAIT",
    "EMBY_COVER_PROBE_IMAGES_ENABLED",
    "COVERS_FAST_PROBE_ENABLED",
    "COVERS_FAST_PROBE_BUDGET_MS",
    "TMDB_API_KEY",
    "TMDB_SAFE_EARLY_STOP",
    "TMDB_ENABLE_EXTERNAL_ID_RECALL",
    "TMDB_EXTERNAL_ID_RECALL_TIMEOUT_SEC",
    "TMDB_EXTERNAL_ID_RECALL_PROVIDERS",
    "WEBHOOK_SECRET",
    "WEBHOOK_ALLOWED_IPS",
    "WEBHOOK_TRUST_PROXY_HEADERS",
    "WEBHOOK_TRUSTED_PROXY_IPS",
    "NOTIFIER_AGGREGATE_WINDOW",
    "NOTIFIER_AGGREGATE_MAX_ITEMS",
    "EPISODE_DEDUP_STRATEGY",
    "TG_CHAT_ID",
    "CLOUD115_COOKIE",
    "CLOUD115_OPEN_ACCESS_TOKEN",
    "CLOUD115_OPEN_REFRESH_TOKEN",
    "CLOUD115_QR_APP",
    "CLOUD115_DUP_MODE",
    "CLOUD115_DUP_WINDOW_MINUTES",
    "CLOUD115_POLL_ON_SUBMIT",
    "FORWARD_BRIDGE_ENABLED",
    "FORWARD_BRIDGE_DEBUG",
    "ENABLE_SEASON_FILTER",
    "FORWARD_BRIDGE_SUB_CACHE_TTL",
    "FORWARD_BRIDGE_TOKEN",
    "FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY",
    "HDHIVE_LOGIN_DISCOVERY_ENABLED",
    "HDHIVE_LOGIN_ACTION_ID_OVERRIDE",
    "HDHIVE_LOGIN_DISCOVERY_TTL_SEC",
    "HDHIVE_RESOURCE_UNLOCK_DISCOVERY_ENABLED",
    "HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE",
    "HDHIVE_RESOURCE_UNLOCK_DISCOVERY_TTL_SEC",
    "HDHIVE_RESOURCE_URL_DISCOVERY_ENABLED",
    "HDHIVE_RESOURCE_URL_ACTION_ID_OVERRIDE",
    "HDHIVE_RESOURCE_URL_DISCOVERY_TTL_SEC",
    "HDHIVE_ENCRYPT_DISCOVERY_ENABLED",
    "HDHIVE_ENCRYPT_ACTION_ID_OVERRIDE",
    "HDHIVE_ENCRYPT_DISCOVERY_TTL_SEC",
    "HDHIVE_DECRYPT_DISCOVERY_ENABLED",
    "HDHIVE_DECRYPT_ACTION_ID_OVERRIDE",
    "HDHIVE_DECRYPT_DISCOVERY_TTL_SEC",
    "HDHIVE_CHECKIN_DISCOVERY_ENABLED",
    "HDHIVE_CHECKIN_ACTION_ID_OVERRIDE",
    "HDHIVE_CHECKIN_DISCOVERY_TTL_SEC",
    # 签到每次都现读账号列表；TG 解锁缓存的登录令牌在保存时清掉（test_runtime_hdhive_accounts_reload.py）。
    "HDHIVE_ACCOUNTS",
]

# 真的要重启（或要等到下一轮）的字段：
# - CLOUD115_HEALTHCHECK_ENABLED / HDHIVE_CHECKIN_ENABLED 只在服务 start 时读一次；
# - MEDIAHELP_LOGIN_*：401 自动重登用的是初始化时缓存的账号密码；
# - HDHIVE_CHECKIN_SCHEDULE_MODE / 窗口 / Cron：planner 按旧计划睡到下一个时间点才重读。
_RESTART_ENV_KEYS = [
    "CLOUD115_HEALTHCHECK_ENABLED",
    "HDHIVE_CHECKIN_ENABLED",
    "MEDIAHELP_LOGIN_USERNAME",
    "MEDIAHELP_LOGIN_PASSWORD",
    "HDHIVE_CHECKIN_SCHEDULE_MODE",
    "HDHIVE_CHECKIN_RANDOM_WINDOW_START",
    "HDHIVE_CHECKIN_RANDOM_WINDOW_END",
    "HDHIVE_CHECKIN_CRON",
]


@pytest.mark.parametrize("env_key", _HOT_READ_ENV_KEYS)
def test_hot_read_fields_are_not_restart_required(env_key: str) -> None:
    assert resolve_restart_required_keys([env_key]) == []


@pytest.mark.parametrize("env_key", _RESTART_ENV_KEYS)
def test_fields_read_once_still_require_restart(env_key: str) -> None:
    assert resolve_restart_required_keys([env_key]) == [env_key]


@pytest.mark.asyncio
async def test_build_unified_config_includes_hdhive_next_run() -> None:
    settings = SimpleNamespace()

    async def _next_run_fetcher() -> dict[str, str]:
        return {"next_run_at": "2026-03-22T08:00:00+08:00", "planned_for_date": "2026-03-22"}

    uc = AdminConfigUsecase(
        settings_provider=lambda: settings,
        config_builder=lambda current: {"hdhive": {"checkin_enabled": True}},
        next_run_fetcher=_next_run_fetcher,
    )

    result = await uc.build_unified_config()

    assert result["config"]["hdhive"]["checkin_next_run_at"] == "2026-03-22T08:00:00+08:00"
    assert result["config"]["hdhive"]["checkin_planned_for_date"] == "2026-03-22"
    assert "status" not in result


@pytest.mark.asyncio
async def test_build_unified_config_no_longer_exposes_sidebar_status_payload() -> None:
    uc = AdminConfigUsecase(settings_provider=lambda: SimpleNamespace())

    result = await uc.build_unified_config()

    assert "config" in result
    assert "status" not in result


@pytest.mark.asyncio
async def test_save_unified_config_ignores_masked_secret() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_API_KEY": "old-secret"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "emby_api_key", "********")],
        config_key_mapping={"settings": {"emby_api_key": "EMBY_API_KEY"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_api_key": "********"}}, app=None, user="admin")

    assert result["ok"] is True
    assert "无变更" in result["flash"]["title"]
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("old_env", "payload", "unexpected_key"),
    [
        ({"TG_BOT_POLL_TIMEOUT": "20"}, {"telegram": {"poll_timeout": 30}}, "TG_BOT_POLL_TIMEOUT"),
        ({"TG_BOT_ALLOWED_USER_IDS": "[]"}, {"telegram": {"allowed_user_ids": [123]}}, "TG_BOT_ALLOWED_USER_IDS"),
        ({"TG_BOT_ALLOWED_CHAT_IDS": "[]"}, {"telegram": {"allowed_chat_ids": [456]}}, "TG_BOT_ALLOWED_CHAT_IDS"),
        ({"TG_BOT_WEBHOOK_SECRET": "old"}, {"telegram": {"webhook_secret": "new"}}, "TG_BOT_WEBHOOK_SECRET"),
        ({"TG_OUTBOX_ENABLED": "0"}, {"telegram": {"outbox_enabled": True}}, "TG_OUTBOX_ENABLED"),
    ],
)
async def test_save_unified_config_does_not_mark_hot_read_tg_fields_as_restart_required(
    old_env: dict[str, str],
    payload: dict[str, dict[str, object]],
    unexpected_key: str,
) -> None:
    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: dict(old_env),
        env_updater=lambda changes, verify: True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        config_key_mapping=build_env_key_mapping(),
        codec=AdminConfigEnvCodec(),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=resolve_restart_required_keys,
    )

    result = await uc.save_unified_config(payload, app=object(), user="admin")

    assert result["ok"] is True
    assert unexpected_key not in result["restart_required_keys"]


@pytest.mark.asyncio
async def test_save_unified_config_forward_allow_no_token_is_hot_read_and_not_restart_required() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: {"FORWARD_BRIDGE_ALLOW_NO_TOKEN": "1"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        config_key_mapping=build_env_key_mapping(),
        codec=AdminConfigEnvCodec(),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=resolve_restart_required_keys,
    )

    result = await uc.save_unified_config({"forward": {"allow_no_token": False}}, app=object(), user="admin")

    assert result["ok"] is True
    assert calls == [({"FORWARD_BRIDGE_ALLOW_NO_TOKEN": "0"}, True)]
    assert "FORWARD_BRIDGE_ALLOW_NO_TOKEN" not in result["restart_required_keys"]


@pytest.mark.asyncio
async def test_save_unified_config_persists_sensitive_secret_containing_asterisk() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: {"WEBHOOK_SECRET": "old-secret"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "webhook_secret", "ab*cd123")],
        config_key_mapping={"settings": {"webhook_secret": "WEBHOOK_SECRET"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"webhook_secret": "ab*cd123"}}, app=None, user="admin")

    assert result["ok"] is True
    assert result["flash"]["title"] == "已保存"
    assert calls == [
        ({"WEBHOOK_SECRET": "ab*cd123"}, True),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_rejects_invalid_nested_group_payload_instead_of_noop_success() -> None:
    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: True,
        reload_settings_fn=lambda: None,
        runtime_applicator=lambda app, changed_keys=None: None,
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": []}, app=None, user="admin")

    assert result["ok"] is False
    assert "settings" in result["detail"]


@pytest.mark.asyncio
async def test_save_unified_config_rejects_invalid_hdhive_accounts_instead_of_noop_success() -> None:
    from services.admin_config.hdhive_accounts import merge_hdhive_accounts

    old_accounts = '[{"username":"alice","password":"old-secret","remark":"main"}]'
    calls: list[tuple[dict[str, str | None], bool]] = []
    uc = AdminConfigUsecase(
        env_loader=lambda: {"HDHIVE_ACCOUNTS": old_accounts},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=lambda app, changed_keys=None: None,
        config_key_mapping=build_env_key_mapping(),
        codec=AdminConfigEnvCodec(),
        inline_hint_checker=lambda value: False,
        hdhive_merger=merge_hdhive_accounts,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"hdhive": {"hdhive_accounts": "bad-payload"}}, app=None, user="admin")

    assert result["ok"] is False
    assert "hdhive.hdhive_accounts" in result["detail"]
    assert calls == []


@pytest.mark.asyncio
async def test_save_unified_config_rejects_unknown_group_or_field() -> None:
    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: True,
        reload_settings_fn=lambda: None,
        runtime_applicator=lambda app, changed_keys=None: None,
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    unknown_group = await uc.save_unified_config({"unknown": {"field": "value"}}, app=None, user="admin")
    unknown_field = await uc.save_unified_config({"settings": {"typo_field": "value"}}, app=None, user="admin")

    assert unknown_group["ok"] is False
    assert "unknown.field" in unknown_group["detail"]
    assert unknown_field["ok"] is False
    assert "settings.typo_field" in unknown_field["detail"]


@pytest.mark.asyncio
async def test_save_unified_config_persists_non_sensitive_cron_with_asterisks() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: {"HDHIVE_CHECKIN_CRON": "5 9 * * *"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("hdhive", "checkin_cron", "15 6 * * *")],
        config_key_mapping={"hdhive": {"checkin_cron": "HDHIVE_CHECKIN_CRON"}},
        codec=AdminConfigEnvCodec(),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"hdhive": {"checkin_cron": "15 6 * * *"}}, app=None, user="admin")

    assert result["ok"] is True
    assert calls == [
        ({"HDHIVE_CHECKIN_CRON": "15 6 * * *"}, True),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_rolls_back_on_runtime_apply_result_failure() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> SimpleNamespace:
        return SimpleNamespace(ok=False, failures=["worker_start_failed"])

    uc = AdminConfigUsecase(
        env_loader=lambda: {"NOTIFIER_MAX_QUEUE_SIZE": "10"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "notifier_queue_size", 20)],
        config_key_mapping={"settings": {"notifier_queue_size": "NOTIFIER_MAX_QUEUE_SIZE"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"notifier_queue_size": 20}}, app=object(), user="admin")

    assert result["ok"] is False
    assert "worker_start_failed" in result["detail"]
    assert calls == [
        ({"NOTIFIER_MAX_QUEUE_SIZE": "20"}, True),
        ({"NOTIFIER_MAX_QUEUE_SIZE": "10"}, False),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_rolls_back_on_runtime_apply_failure() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        raise RuntimeError("bad config")

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "http://new.local")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "http://new.local"}}, app=object(), user="admin")

    assert result["ok"] is False
    assert "配置校验失败" in result["detail"]
    assert calls == [
        ({"EMBY_BASE_URL": "http://new.local"}, True),
        ({"EMBY_BASE_URL": "http://old.local"}, False),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_aborts_when_env_snapshot_unreadable() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    def _load_env() -> dict[str, str]:
        raise OSError("cannot read env")

    uc = AdminConfigUsecase(
        env_loader=_load_env,
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        strict_reload_settings_fn=lambda: None,
        runtime_applicator=lambda app, changed_keys=None: None,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "http://new.local")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "http://new.local"}}, app=object(), user="admin")

    assert result["ok"] is False
    assert "读取当前配置快照失败" in result["detail"]
    assert calls == []


@pytest.mark.asyncio
async def test_save_unified_config_rejects_invalid_value_when_strict_reload_fails() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []
    strict_calls: list[str] = []

    async def _strict_reload_settings() -> None:
        strict_calls.append("strict")
        raise ValueError("invalid config")

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        strict_reload_settings_fn=_strict_reload_settings,
        runtime_applicator=lambda app, changed_keys=None: None,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "not-a-url")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "not-a-url"}}, app=object(), user="admin")

    assert result["ok"] is False
    assert "配置校验失败" in result["detail"]
    assert strict_calls == ["strict"]
    assert calls == [
        ({"EMBY_BASE_URL": "not-a-url"}, True),
        ({"EMBY_BASE_URL": "http://old.local"}, False),
    ]


def _real_env_usecase() -> AdminConfigUsecase:
    """读写测试自己的 .env、用真的 Settings 严格重载。"""
    from core.runtime_env import get_env_path
    from core.storage import load_env_file, update_env_file
    from ports.settings_provider import get_settings, reload_settings, reload_settings_strict

    return AdminConfigUsecase(
        settings_provider=get_settings,
        env_loader=lambda: load_env_file(get_env_path()),
        env_updater=lambda changes, verify: update_env_file(changes, verify=verify),
        reload_settings_fn=reload_settings,
        strict_reload_settings_fn=reload_settings_strict,
        config_key_mapping=build_env_key_mapping(),
        codec=AdminConfigEnvCodec(),
        restart_keys_resolver=lambda changed_keys: [],
    )


@pytest.mark.asyncio
async def test_save_names_the_field_that_settings_rejected_on_reload() -> None:
    # 单字段校验放过、Settings 严格重载才拒绝的值：报错要点名字段，前端才能切过去聚焦，而不是原样显示 pydantic 报错
    from core.runtime_env import get_env_path
    from core.storage import load_env_file

    uc = _real_env_usecase()
    # 队列容量 Settings 要求 >= 10，单字段校验不管
    assert uc.codec.validate_field_value(section="notifier", field_name="notifier_queue_size", value=1) is None
    result = await uc.save_unified_config({"notifier": {"notifier_queue_size": 1}}, app=None, user="admin")

    assert result == {"ok": False, "detail": "invalid config value: notifier.notifier_queue_size"}
    # 照旧回滚：没写进去
    assert "NOTIFIER_MAX_QUEUE_SIZE" not in load_env_file(get_env_path())


@pytest.mark.asyncio
async def test_save_names_the_changed_field_before_an_old_bad_value() -> None:
    # .env 里原本就有一个坏值（队列容量），这次又改坏了并发数：先点名这次改的
    from core.storage import update_env_file

    update_env_file({"NOTIFIER_MAX_QUEUE_SIZE": "1"}, verify=True)

    result = await _real_env_usecase().save_unified_config({"notifier": {"notifier_concurrency": 0}}, app=None, user="admin")

    assert result == {"ok": False, "detail": "invalid config value: notifier.notifier_concurrency"}


@pytest.mark.asyncio
async def test_save_keeps_the_raw_reason_when_the_rejected_key_is_not_on_the_config_page() -> None:
    from core.storage import update_env_file

    update_env_file({"HOTLIST_POLL_INTERVAL_SEC": "1"}, verify=True)

    result = await _real_env_usecase().save_unified_config({"notifier": {"notifier_concurrency": 2}}, app=None, user="admin")

    # 配置页上没有这一项，没法定位：原样给出原因
    assert result["ok"] is False
    assert "配置校验失败" in result["detail"] and "HOTLIST_POLL_INTERVAL_SEC" in result["detail"]


@pytest.mark.asyncio
async def test_save_unified_config_supports_legacy_runtime_applicator_signature() -> None:
    applied: list[tuple[object, object]] = []

    async def _apply_runtime_settings(app) -> None:
        applied.append((app, None))

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "http://new.local")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: ["EMBY_BASE_URL"],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "http://new.local"}}, app="app", user="admin")

    assert result["ok"] is True
    assert result["restart_required_keys"] == ["EMBY_BASE_URL"]
    assert applied == [("app", None)]


@pytest.mark.asyncio
async def test_save_unified_config_does_not_fallback_on_internal_typeerror_from_runtime_applicator() -> None:
    updates: list[tuple[dict[str, str | None], bool]] = []
    applied: list[tuple[object, list[str] | None]] = []

    async def _apply_runtime_settings(app, changed_keys=None) -> None:
        applied.append((app, None if changed_keys is None else list(changed_keys)))
        if changed_keys is not None:
            raise TypeError("internal bug")

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: updates.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "http://new.local")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "http://new.local"}}, app="app", user="admin")

    assert result["ok"] is False
    assert "配置校验失败" in result["detail"]
    assert applied == [("app", ["EMBY_BASE_URL"])]
    assert updates == [
        ({"EMBY_BASE_URL": "http://new.local"}, True),
        ({"EMBY_BASE_URL": "http://old.local"}, False),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_writes_runtime_notifier_env_keys() -> None:
    codec = AdminConfigEnvCodec()
    updates: list[tuple[dict[str, str | None], bool]] = []
    applied: list[tuple[object, list[str] | None]] = []

    async def _apply_runtime_settings(app, changed_keys=None) -> None:
        applied.append((app, None if changed_keys is None else list(changed_keys)))

    uc = AdminConfigUsecase(
        env_loader=lambda: {
            "NOTIFIER_CHANNEL_TIMEOUT_SEC": "15.0",
            "NOTIFIER_SEND_PARALLEL": "0",
            "NOTIFIER_SEND_REQUIRE_ALL": "1",
            "NOTIFIER_RETRY_BACKOFF_MAX_SEC": "60.0",
            "NOTIFIER_RETRY_JITTER_RATIO": "0.1",
        },
        env_updater=lambda changes, verify: updates.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        config_key_mapping=build_env_key_mapping(),
        codec=codec,
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    payload = {
        "notifier": {
            "notifier_timeout": 17.5,
            "notifier_parallel": True,
            "notifier_require_all": False,
            "notifier_backoff_max": 88.0,
            "notifier_jitter": 0.25,
        }
    }

    result = await uc.save_unified_config(payload, app="app", user="admin")

    assert result["ok"] is True
    assert updates == [
        (
            {
                "NOTIFIER_CHANNEL_TIMEOUT_SEC": "17.5",
                "NOTIFIER_SEND_PARALLEL": "1",
                "NOTIFIER_SEND_REQUIRE_ALL": "0",
                "NOTIFIER_RETRY_BACKOFF_MAX_SEC": "88",
                "NOTIFIER_RETRY_JITTER_RATIO": "0.25",
            },
            True,
        )
    ]
    assert applied == [
        (
            "app",
            [
                "NOTIFIER_CHANNEL_TIMEOUT_SEC",
                "NOTIFIER_SEND_PARALLEL",
                "NOTIFIER_SEND_REQUIRE_ALL",
                "NOTIFIER_RETRY_BACKOFF_MAX_SEC",
                "NOTIFIER_RETRY_JITTER_RATIO",
            ],
        )
    ]


@pytest.mark.asyncio
async def test_save_unified_config_calls_post_apply_hook_after_runtime_apply_success() -> None:
    events: list[tuple[str, list[str]]] = []

    async def _runtime_applicator(_app, changed_keys=None) -> None:
        events.append(("runtime", list(changed_keys or [])))

    async def _post_apply_hook(_app, changed_keys=None) -> None:
        events.append(("post", list(changed_keys or [])))

    uc = AdminConfigUsecase(
        env_loader=lambda: {"CLOUD115_COOKIE": "old"},
        env_updater=lambda changes, verify: True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_runtime_applicator,
        post_apply_hook=_post_apply_hook,
        iter_payload_fields=lambda payload: [("cloud115", "cookie", "new")],
        config_key_mapping={"cloud115": {"cookie": "CLOUD115_COOKIE"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"cloud115": {"cookie": "new"}}, app="app", user="admin")

    assert result["ok"] is True
    assert events == [("runtime", ["CLOUD115_COOKIE"]), ("post", ["CLOUD115_COOKIE"])]


@pytest.mark.asyncio
async def test_save_unified_config_rolls_back_when_post_apply_hook_fails() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _post_apply_hook(_app, _changed_keys=None) -> None:
        raise RuntimeError("reset failed")

    uc = AdminConfigUsecase(
        env_loader=lambda: {"CLOUD115_COOKIE": "old"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=lambda app, changed_keys=None: None,
        post_apply_hook=_post_apply_hook,
        iter_payload_fields=lambda payload: [("cloud115", "cookie", "new")],
        config_key_mapping={"cloud115": {"cookie": "CLOUD115_COOKIE"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"cloud115": {"cookie": "new"}}, app="app", user="admin")

    assert result["ok"] is False
    assert "配置校验失败" in result["detail"]
    assert calls == [({"CLOUD115_COOKIE": "new"}, True), ({"CLOUD115_COOKIE": "old"}, False)]


@pytest.mark.asyncio
async def test_save_admin_config_route_delegates_to_usecase(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    captured: dict[str, object] = {}

    class _FakeUsecase:
        def __init__(self, **kwargs) -> None:
            captured["init_kwargs"] = kwargs

        async def save_unified_config(self, payload, *, app, user):
            captured["payload"] = payload
            captured["app"] = app
            captured["user"] = user
            return {"ok": True, "flash": {"title": "已保存", "body": "done"}, "restart_required_keys": []}

    monkeypatch.setattr(routes_config, "AdminConfigUsecase", _FakeUsecase)

    request = SimpleNamespace(json=AsyncMock(return_value={"settings": {"emby_base_url": "http://new.local"}}), app="app")

    result = await routes_config.save_admin_config(request, user="admin")

    assert result["ok"] is True
    assert captured["payload"] == {"settings": {"emby_base_url": "http://new.local"}}


@pytest.mark.asyncio
async def test_save_admin_config_invalid_json_body_returns_http_400(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    request = SimpleNamespace(json=AsyncMock(side_effect=ValueError("bad json")), app="app")

    with pytest.raises(HTTPException, match="请求体必须是 JSON 对象"):
        await routes_config.save_admin_config(request, user="admin")


@pytest.mark.asyncio
async def test_save_admin_config_non_object_json_body_returns_http_400(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    request = SimpleNamespace(json=AsyncMock(return_value=["not", "object"]), app="app")

    with pytest.raises(HTTPException, match="请求体必须是 JSON 对象"):
        await routes_config.save_admin_config(request, user="admin")


@pytest.mark.asyncio
async def test_test_emby_connection_invalid_json_body_returns_http_400(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    request = SimpleNamespace(json=AsyncMock(side_effect=ValueError("bad json")))

    with pytest.raises(HTTPException, match="请求体必须是 JSON 对象"):
        await routes_config.test_emby_connection(request, user="admin")


def test_build_admin_config_usecase_uses_registry_derived_mapping_and_restart_resolver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import admin.routes_config as routes_config

    captured: dict[str, object] = {}

    class _FakeUsecase:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(routes_config, "AdminConfigUsecase", _FakeUsecase)

    routes_config._build_admin_config_usecase()

    assert captured["config_key_mapping"] == build_env_key_mapping()
    assert captured["restart_keys_resolver"] is resolve_restart_required_keys
    assert captured["post_apply_hook"] is routes_config._post_apply_config_hook
    # FORWARD_BRIDGE_ENABLED 每个请求都重新读（forward_bridge/route_dependencies.py），NOTIFIER_TYPES 保存时重建通知器，都不用重启；
    # HDHIVE_CHECKIN_CRON 要等 planner 下一轮才重读。
    assert captured["restart_keys_resolver"](
        [
            "FORWARD_BRIDGE_ENABLED",
            "NOTIFIER_TYPES",
            "HDHIVE_CHECKIN_CRON",
        ]
    ) == [
        "HDHIVE_CHECKIN_CRON",
    ]


def test_should_reset_dedup_clients_for_cloud115_and_rapid_keys() -> None:
    import admin.routes_config as routes_config

    assert routes_config._should_reset_dedup_clients(["CLOUD115_COOKIE"]) is True
    assert routes_config._should_reset_dedup_clients(["NETDISK_RAPID_ENABLED"]) is True
    assert routes_config._should_reset_dedup_clients(["EMBY_BASE_URL"]) is True
    assert routes_config._should_reset_dedup_clients(["EMBY_API_KEY"]) is True


@pytest.mark.asyncio
async def test_post_apply_config_hook_resets_dedup_clients_for_external_client_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    calls: list[str] = []
    monkeypatch.setattr(routes_config.dedup_bootstrap, "reset_clients", lambda: calls.append("reset"))

    await routes_config._post_apply_config_hook(app=None, changed_keys=["EMBY_BASE_URL"])
    assert calls == ["reset"]

    await routes_config._post_apply_config_hook(app=None, changed_keys=["NETDISK_RAPID_ENABLED"])
    assert calls == ["reset", "reset"]


@pytest.mark.asyncio
async def test_post_apply_config_hook_publishes_rebuilt_dedup_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    rebuilt_runtime = object()
    app = SimpleNamespace(state=SimpleNamespace(dedup_clean_runtime=object()))
    monkeypatch.setattr(routes_config.dedup_bootstrap, "reset_clients", lambda: rebuilt_runtime)

    await routes_config._post_apply_config_hook(app=app, changed_keys=["CLOUD115_COOKIE"])

    assert app.state.dedup_clean_runtime is rebuilt_runtime


def test_legacy_restart_required_keys_alias_follows_registry() -> None:
    # 旧名字 admin.routes_base.restart_required_keys 以前指向 services/runtime 里一份过期的 _HOT_APPLY_KEYS，
    # 会把热生效的 EMBY_BASE_URL 说成要重启；现在必须和 registry 的判断一致。
    import admin.routes_base as routes_base

    assert routes_base.restart_required_keys(["EMBY_BASE_URL", "HDHIVE_CHECKIN_ENABLED"]) == ["HDHIVE_CHECKIN_ENABLED"]
