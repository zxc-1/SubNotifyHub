"""`.env` 里的账号密码加密保存：格式、写入、密钥丢失时拒绝写入、启动迁移。

conftest 已把 ENV_PATH 指到每个测试自己的 tmp_path/.env。
"""

from __future__ import annotations

import base64
import hashlib
import json
import stat

import pytest

from core.env_secrets import (
    SEALED_ENV_KEYS,
    EnvSecretKeyInvalidError,
    EnvSecretKeyMissingError,
    default_key_path,
    is_sealed,
    open_env_values,
)
from core.runtime_env import get_env_path
from core.storage import dump_env_file, load_env_file, update_env_file

ACCOUNTS = json.dumps([{"username": "alice", "password": "hd-secret-1", "remark": "主号"}], ensure_ascii=False)


def _raw_text() -> str:
    return get_env_path().read_text(encoding="utf-8")


def _opened() -> dict[str, str]:
    return open_env_values(load_env_file(get_env_path()), keep_unreadable=False)


def test_encrypted_keys_are_credentials_tokens_and_api_keys() -> None:
    # 拿到就能登录或调用对应服务的值；地址、开关、用户名这类不加密
    assert set(SEALED_ENV_KEYS) == {
        "HDHIVE_ACCOUNTS",
        "HDHIVE_PASSWORD",
        "MEDIAHELP_LOGIN_PASSWORD",
        "MEDIAHELP_TOKEN",
        "CRAWLER_DELIVER_CD2_PASSWORD",
        "CRAWLER_DELIVER_CD2_TOKEN",
        "CRAWLER_DELIVER_CD2_WEBHOOK_SECRET",
        "EMBY_API_KEY",
        "TMDB_API_KEY",
        "WEBHOOK_SECRET",
        "METRICS_TOKEN",
        "TG_BOT_TOKEN",
        "TG_BOT_WEBHOOK_SECRET",
        "CLOUD115_COOKIE",
        "CLOUD115_OPEN_ACCESS_TOKEN",
        "CLOUD115_OPEN_REFRESH_TOKEN",
        "FORWARD_BRIDGE_TOKEN",
    }


def test_written_account_passwords_are_encrypted_on_disk() -> None:
    assert update_env_file(
        {"HDHIVE_ACCOUNTS": ACCOUNTS, "MEDIAHELP_LOGIN_PASSWORD": "mh-secret", "EMBY_BASE_URL": "http://emby.local"},
        verify=True,
    )

    raw = load_env_file(get_env_path())
    text = _raw_text()
    assert "hd-secret-1" not in text and "alice" not in text and "mh-secret" not in text
    assert raw["HDHIVE_ACCOUNTS"].startswith("enc:v1:")
    assert raw["MEDIAHELP_LOGIN_PASSWORD"].startswith("enc:v1:")
    # 不在范围内的照旧明文
    assert raw["EMBY_BASE_URL"] == "http://emby.local"
    assert _opened()["HDHIVE_ACCOUNTS"] == ACCOUNTS
    assert _opened()["MEDIAHELP_LOGIN_PASSWORD"] == "mh-secret"
    assert stat.S_IMODE(default_key_path().stat().st_mode) == 0o600


def test_ciphertext_is_bound_to_its_key_name() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    token = load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"]

    moved = {"CRAWLER_DELIVER_CD2_PASSWORD": token}
    assert open_env_values(moved, keep_unreadable=False) == {}
    assert open_env_values(moved, keep_unreadable=True) == moved


def test_tampered_ciphertext_is_not_opened() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    token = load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"]
    head, body = token.rsplit(":", 1)
    flipped = ("B" if body[0] != "B" else "C") + body[1:]

    assert is_sealed(f"{head}:{flipped}")
    assert open_env_values({"MEDIAHELP_LOGIN_PASSWORD": f"{head}:{flipped}"}, keep_unreadable=False) == {}


def test_lost_key_refuses_write_while_other_ciphertext_depends_on_it() -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS, "MEDIAHELP_LOGIN_PASSWORD": "mh-old"}, verify=True)
    before = _raw_text()
    default_key_path().unlink()

    with pytest.raises(EnvSecretKeyMissingError) as excinfo:
        update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True, raise_secret_errors=True)

    # 报错点名还依赖旧密钥的键；不换新密钥，.env 不动
    assert "HDHIVE_ACCOUNTS" in str(excinfo.value)
    assert not default_key_path().exists()
    assert _raw_text() == before


def test_lost_key_is_replaced_when_the_change_rewrites_every_ciphertext() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-old"}, verify=True)
    default_key_path().unlink()

    assert update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True)
    assert default_key_path().exists()
    assert _opened()["MEDIAHELP_LOGIN_PASSWORD"] == "mh-new"


_BAD_KEY_FILES = {
    "not-json": "{broken",
    "key-id-mismatch": json.dumps({"version": 1, "key_id": "0" * 16, "key": base64.b64encode(b"k" * 32).decode()}),
    "short-key": json.dumps({"version": 1, "key_id": hashlib.sha256(b"k" * 16).hexdigest()[:16], "key": base64.b64encode(b"k" * 16).decode()}),
}


@pytest.mark.parametrize("content", list(_BAD_KEY_FILES.values()), ids=list(_BAD_KEY_FILES))
def test_corrupt_key_file_is_kept_while_ciphertext_depends_on_it(content: str) -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS}, verify=True)
    default_key_path().write_text(content, encoding="utf-8")

    with pytest.raises(EnvSecretKeyInvalidError):
        update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True, raise_secret_errors=True)
    assert update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True) is False
    assert default_key_path().read_text(encoding="utf-8") == content


def test_corrupt_key_file_is_replaced_when_nothing_depends_on_it() -> None:
    default_key_path().write_text("{broken", encoding="utf-8")

    assert update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True)
    assert _opened()["MEDIAHELP_LOGIN_PASSWORD"] == "mh-new"


def test_existing_ciphertext_is_written_back_byte_for_byte() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-old"}, verify=True)
    token = load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"]
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True)

    # 回滚写回旧密文：原样保存，不需要密钥
    default_key_path().unlink()
    assert update_env_file({"MEDIAHELP_LOGIN_PASSWORD": token}, verify=True)
    assert load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"] == token


def test_writes_without_account_passwords_never_create_a_key() -> None:
    assert update_env_file({"EMBY_BASE_URL": "http://emby.local", "MEDIAHELP_LOGIN_PASSWORD": "  "}, verify=True)
    assert not default_key_path().exists()


def test_seal_secrets_false_writes_plaintext() -> None:
    assert update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-plain"}, verify=True, seal_secrets=False)
    assert load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"] == "mh-plain"
    assert not default_key_path().exists()


def test_startup_migration_encrypts_existing_plaintext_in_place() -> None:
    from core.legacy_migrations import seal_plaintext_env_secrets

    dump_env_file(get_env_path(), {"HDHIVE_ACCOUNTS": ACCOUNTS, "CRAWLER_DELIVER_CD2_PASSWORD": "cd2-secret", "EMBY_BASE_URL": "http://emby.local"})

    # 返回这次加密了哪些键，启动时等日志初始化后再记（迁移跑在 init_logging 之前，INFO 会被丢掉）
    assert seal_plaintext_env_secrets() == ["HDHIVE_ACCOUNTS", "CRAWLER_DELIVER_CD2_PASSWORD"]

    text = _raw_text()
    assert "hd-secret-1" not in text and "cd2-secret" not in text
    assert load_env_file(get_env_path())["EMBY_BASE_URL"] == "http://emby.local"
    assert _opened()["HDHIVE_ACCOUNTS"] == ACCOUNTS
    assert _opened()["CRAWLER_DELIVER_CD2_PASSWORD"] == "cd2-secret"

    # 再跑一次不改任何东西
    sealed = _raw_text()
    assert seal_plaintext_env_secrets() == []
    assert _raw_text() == sealed


def test_startup_migration_without_plaintext_creates_nothing() -> None:
    from core.legacy_migrations import seal_plaintext_env_secrets

    seal_plaintext_env_secrets()
    assert not get_env_path().exists()

    dump_env_file(get_env_path(), {"EMBY_BASE_URL": "http://emby.local"})
    seal_plaintext_env_secrets()
    assert not default_key_path().exists()


def test_startup_encrypts_plaintext_brought_in_by_earlier_migrations(tmp_path, monkeypatch) -> None:
    from bootstrap.bootstrap_app_factory import _run_startup_env_migrations
    from settings.runtime import get_settings

    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(tmp_path / "crawler_overrides.json"))
    dump_env_file(get_env_path().parent / ".env.local", {"MEDIAHELP_LOGIN_PASSWORD": "mh-legacy"})

    assert _run_startup_env_migrations().sealed_keys == ["MEDIAHELP_LOGIN_PASSWORD"]

    assert "mh-legacy" not in _raw_text()
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == "mh-legacy"
