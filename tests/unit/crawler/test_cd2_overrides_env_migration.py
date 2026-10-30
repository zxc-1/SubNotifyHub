from __future__ import annotations

import json

import pytest

from core.env_secrets import open_env_values
from core.runtime_env import get_env_path
from core.storage import load_env_file


@pytest.fixture
def _overrides_path(tmp_path, monkeypatch):
    path = tmp_path / "crawler_overrides.json"
    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(path))
    return path


def _write_overrides(path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_overrides(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8") or "{}")


def test_migrate_moves_cd2_overrides_into_env_and_clears_json(_overrides_path):
    from services.crawler.cd2_env_migration import migrate_cd2_overrides_to_env

    _write_overrides(
        _overrides_path,
        {
            "deliver_cd2": {
                "enabled": True,
                "save_path": "/media/cd2",
                "mode": "grpc",
                "base_url": "http://cd2.local:19798",
                "username": "alice",
                "password": "pw-secret",
                "grpc_addr": "cd2.local:19797",
                "token": "tk-secret",
                "cloud_name": "115网盘",
                "cloud_account_id": "acct-1",
                "auto_mkdir": False,
                "webhook_secret": "hook-secret",
            },
            # 非 cd2 块必须原样保留。
            "crawler": {"http_concurrency": 7},
        },
    )

    moved = migrate_cd2_overrides_to_env()

    assert moved > 0
    env = load_env_file(get_env_path())
    assert env["CRAWLER_DELIVER_CD2_ENABLED"] == "1"
    assert env["CRAWLER_SAVE_PATH_CD2"] == "/media/cd2"
    assert env["CRAWLER_DELIVER_CD2_MODE"] == "grpc"
    assert env["CRAWLER_DELIVER_CD2_BASE_URL"] == "http://cd2.local:19798"
    assert env["CRAWLER_DELIVER_CD2_USERNAME"] == "alice"
    # 密码、Token、Webhook 密钥写进 .env 时加密保存（core/env_secrets.py），解密后才是原值
    opened = open_env_values(env, keep_unreadable=False)
    assert env["CRAWLER_DELIVER_CD2_PASSWORD"].startswith("enc:v1:")
    assert opened["CRAWLER_DELIVER_CD2_PASSWORD"] == "pw-secret"
    assert env["CRAWLER_DELIVER_CD2_GRPC_ADDR"] == "cd2.local:19797"
    assert env["CRAWLER_DELIVER_CD2_TOKEN"].startswith("enc:v1:")
    assert opened["CRAWLER_DELIVER_CD2_TOKEN"] == "tk-secret"
    assert env["CRAWLER_DELIVER_CD2_CLOUD_NAME"] == "115网盘"
    assert env["CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID"] == "acct-1"
    assert env["CRAWLER_DELIVER_CD2_AUTO_MKDIR"] == "0"
    assert env["CRAWLER_DELIVER_CD2_WEBHOOK_SECRET"].startswith("enc:v1:")
    assert opened["CRAWLER_DELIVER_CD2_WEBHOOK_SECRET"] == "hook-secret"

    # JSON 的 cd2 块被清除，其它块保留。
    overrides = _read_overrides(_overrides_path)
    assert "deliver_cd2" not in overrides
    assert overrides["crawler"]["http_concurrency"] == 7


def test_migrate_maps_legacy_url_and_api_key_aliases(_overrides_path):
    from services.crawler.cd2_env_migration import migrate_cd2_overrides_to_env

    _write_overrides(
        _overrides_path,
        {
            "deliver_cd2": {
                "url": "http://legacy.local",
                "api_key": "legacy-key",
            }
        },
    )

    migrate_cd2_overrides_to_env()

    env = load_env_file(get_env_path())
    # 废弃别名映射到新键。
    assert env["CRAWLER_DELIVER_CD2_BASE_URL"] == "http://legacy.local"
    assert env["CRAWLER_DELIVER_CD2_TOKEN"].startswith("enc:v1:")
    assert open_env_values(env, keep_unreadable=False)["CRAWLER_DELIVER_CD2_TOKEN"] == "legacy-key"


def test_migrate_does_not_overwrite_existing_env_values(_overrides_path):
    from core.storage import update_env_file
    from services.crawler.cd2_env_migration import migrate_cd2_overrides_to_env

    # .env 已有值，迁移不得覆盖。
    update_env_file({"CRAWLER_SAVE_PATH_CD2": "/already/set"}, verify=True)
    _write_overrides(
        _overrides_path,
        {"deliver_cd2": {"save_path": "/from-json", "mode": "grpc"}},
    )

    migrate_cd2_overrides_to_env()

    env = load_env_file(get_env_path())
    assert env["CRAWLER_SAVE_PATH_CD2"] == "/already/set"
    # 缺失的键仍会补。
    assert env["CRAWLER_DELIVER_CD2_MODE"] == "grpc"


def test_migrate_noop_when_no_cd2_block(_overrides_path):
    from services.crawler.cd2_env_migration import migrate_cd2_overrides_to_env

    _write_overrides(_overrides_path, {"crawler": {"http_concurrency": 5}})

    moved = migrate_cd2_overrides_to_env()

    assert moved == 0
    overrides = _read_overrides(_overrides_path)
    assert overrides == {"crawler": {"http_concurrency": 5}}


def test_migrate_skips_empty_cd2_values(_overrides_path):
    from services.crawler.cd2_env_migration import migrate_cd2_overrides_to_env

    _write_overrides(
        _overrides_path,
        {"deliver_cd2": {"save_path": "", "mode": "  ", "username": "bob"}},
    )

    moved = migrate_cd2_overrides_to_env()

    env = load_env_file(get_env_path())
    assert env.get("CRAWLER_SAVE_PATH_CD2") is None
    assert env.get("CRAWLER_DELIVER_CD2_MODE") is None
    assert env["CRAWLER_DELIVER_CD2_USERNAME"] == "bob"
    assert moved == 1


def test_migrate_is_idempotent(_overrides_path):
    from services.crawler.cd2_env_migration import migrate_cd2_overrides_to_env

    _write_overrides(
        _overrides_path,
        {"deliver_cd2": {"save_path": "/media/cd2", "enabled": True}},
    )

    first = migrate_cd2_overrides_to_env()
    second = migrate_cd2_overrides_to_env()

    assert first > 0
    assert second == 0
