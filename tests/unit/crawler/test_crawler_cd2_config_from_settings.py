from __future__ import annotations

import contextlib

from crawler.config import load_crawler_config
from settings.all import Settings
from settings.runtime_binding import bind_settings, reset_settings


@contextlib.contextmanager
def _settings_from_env_file(env_path):
    """构造一个绑定到指定 .env 文件的真实 Settings 实例并注入。

    这是本次迁移的根因回归：cd2 的真相来源必须是统一配置中心
    （pydantic Settings 读 .env 文件），而非 crawler 自己的 os.getenv。
    .env 文件写入不会进 os.environ，旧的 os.getenv 路径看不到这些值。
    通过注入一个由 .env 文件构建的 Settings，验证 load_crawler_config
    的 deliver_cd2_* 确实经由 settings 读取。
    """
    settings = Settings(_env_file=str(env_path))  # type: ignore[call-arg]
    token = bind_settings(settings)
    try:
        yield settings
    finally:
        reset_settings(token)


def _write_env(env_path, lines: dict[str, str]) -> None:
    env_path.write_text(
        "\n".join(f"{key}={value}" for key, value in lines.items()) + "\n",
        encoding="utf-8",
    )


def test_load_crawler_config_reads_cd2_from_env_file_via_settings(tmp_path, monkeypatch):
    # 确保 os.environ 中没有这些键，证明值只能来自 .env 文件 → settings。
    for key in (
        "CRAWLER_DELIVER_CD2_ENABLED",
        "CRAWLER_SAVE_PATH_CD2",
        "CRAWLER_DELIVER_CD2_MODE",
        "CRAWLER_DELIVER_CD2_BASE_URL",
        "CRAWLER_DELIVER_CD2_USERNAME",
        "CRAWLER_DELIVER_CD2_PASSWORD",
        "CRAWLER_DELIVER_CD2_GRPC_ADDR",
        "CRAWLER_DELIVER_CD2_TOKEN",
        "CRAWLER_DELIVER_CD2_CLOUD_NAME",
        "CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID",
        "CRAWLER_DELIVER_CD2_AUTO_MKDIR",
        "CRAWLER_DELIVER_CD2_WEBHOOK_SECRET",
    ):
        monkeypatch.delenv(key, raising=False)

    env_path = tmp_path / ".env"
    _write_env(
        env_path,
        {
            "CRAWLER_DELIVER_CD2_ENABLED": "1",
            "CRAWLER_SAVE_PATH_CD2": "/media/cd2",
            "CRAWLER_DELIVER_CD2_MODE": "grpc",
            "CRAWLER_DELIVER_CD2_BASE_URL": "http://cd2.local:19798",
            "CRAWLER_DELIVER_CD2_USERNAME": "alice",
            "CRAWLER_DELIVER_CD2_PASSWORD": "pw-secret",
            "CRAWLER_DELIVER_CD2_GRPC_ADDR": "cd2.local:19797",
            "CRAWLER_DELIVER_CD2_TOKEN": "tk-secret",
            "CRAWLER_DELIVER_CD2_CLOUD_NAME": "115网盘",
            "CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID": "acct-1",
            "CRAWLER_DELIVER_CD2_AUTO_MKDIR": "0",
            "CRAWLER_DELIVER_CD2_WEBHOOK_SECRET": "hook-secret",
        },
    )

    with _settings_from_env_file(env_path):
        cfg = load_crawler_config()

    assert cfg.deliver_cd2_enabled is True
    assert cfg.deliver_cd2_save_path == "/media/cd2"
    assert cfg.deliver_cd2_mode == "grpc"
    assert cfg.deliver_cd2_base_url == "http://cd2.local:19798"
    assert cfg.deliver_cd2_username == "alice"
    assert cfg.deliver_cd2_password == "pw-secret"
    assert cfg.deliver_cd2_grpc_addr == "cd2.local:19797"
    assert cfg.deliver_cd2_token == "tk-secret"
    assert cfg.deliver_cd2_cloud_name == "115网盘"
    assert cfg.deliver_cd2_cloud_account_id == "acct-1"
    assert cfg.deliver_cd2_auto_mkdir is False
    assert cfg.deliver_cd2_webhook_secret == "hook-secret"


def test_load_crawler_config_cd2_defaults_when_env_absent(tmp_path, monkeypatch):
    for key in (
        "CRAWLER_DELIVER_CD2_ENABLED",
        "CRAWLER_DELIVER_CD2_MODE",
        "CRAWLER_DELIVER_CD2_AUTO_MKDIR",
    ):
        monkeypatch.delenv(key, raising=False)

    env_path = tmp_path / ".env"
    _write_env(env_path, {})

    with _settings_from_env_file(env_path):
        cfg = load_crawler_config()

    assert cfg.deliver_cd2_enabled is False
    assert cfg.deliver_cd2_mode == "cloudapi"
    assert cfg.deliver_cd2_auto_mkdir is True


def test_load_crawler_config_cd2_ignores_override_json_block(tmp_path, monkeypatch):
    """迁移后 deliver_cd2 不再从 override JSON 读取。"""
    from crawler import config as crawler_config

    monkeypatch.setattr(
        crawler_config,
        "read_override_file",
        lambda: {"deliver_cd2": {"save_path": "/from-json", "enabled": True}},
    )
    for key in ("CRAWLER_SAVE_PATH_CD2", "CRAWLER_DELIVER_CD2_ENABLED"):
        monkeypatch.delenv(key, raising=False)

    env_path = tmp_path / ".env"
    _write_env(env_path, {})

    with _settings_from_env_file(env_path):
        cfg = load_crawler_config()

    assert cfg.deliver_cd2_save_path == ""
    assert cfg.deliver_cd2_enabled is False
