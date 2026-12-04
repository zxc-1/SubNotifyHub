"""`.env` 加密的后续：范围扩到 Token/Cookie/API Key、后台写入方、单文件挂载、密钥路径、启动报告、配置页提示。

conftest 已把 ENV_PATH 指到每个测试自己的 tmp_path/.env。
"""

from __future__ import annotations

import io
import json
from contextlib import contextmanager

import pytest

import core.env_secrets as env_secrets
from core.env_secrets import SEALED_ENV_KEYS, EnvSecretKeyMissingError, default_key_path
from core.runtime_env import get_env_path
from core.storage import dump_env_file, load_env_file, update_env_file
from settings.runtime import get_settings, reload_settings

TOKEN_KEYS = (
    "EMBY_API_KEY",
    "TMDB_API_KEY",
    "WEBHOOK_SECRET",
    "METRICS_TOKEN",
    "TG_BOT_TOKEN",
    "TG_BOT_WEBHOOK_SECRET",
    "CLOUD115_COOKIE",
    "CLOUD115_OPEN_ACCESS_TOKEN",
    "CLOUD115_OPEN_REFRESH_TOKEN",
    "CRAWLER_DELIVER_CD2_TOKEN",
    "CRAWLER_DELIVER_CD2_WEBHOOK_SECRET",
    "MEDIAHELP_TOKEN",
    "FORWARD_BRIDGE_TOKEN",
)


def _raw_text() -> str:
    return get_env_path().read_text(encoding="utf-8")


class _LogRecorder:
    """替换模块里的 biz，记下记了哪些日志。"""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []

    def ok(self, msg, **kw):
        self.lines.append(("ok", msg))

    def warn(self, msg, **kw):
        self.lines.append(("warn", msg))

    def warn_once(self, msg, **kw):
        self.lines.append(("warn", msg))

    def text(self, level: str) -> str:
        return "\n".join(msg for lv, msg in self.lines if lv == level)


@pytest.mark.parametrize("env_key", TOKEN_KEYS)
def test_tokens_cookies_and_api_keys_are_encrypted_too(env_key: str) -> None:
    assert env_key in SEALED_ENV_KEYS
    update_env_file({env_key: "secret-token-value-1"}, verify=True)
    reload_settings()

    assert "secret-token-value-1" not in _raw_text()
    assert getattr(get_settings(), env_key) == "secret-token-value-1"


def test_background_writers_get_false_instead_of_an_exception_when_the_key_is_lost() -> None:
    # MediaHelp 刷新 Token、TG 扫码登录写 Cookie 只认返回值；密钥丢了不能把它们的流程炸掉
    update_env_file({"HDHIVE_ACCOUNTS": json.dumps([{"username": "a", "password": "p"}])}, verify=True)
    default_key_path().unlink()
    before = _raw_text()

    assert update_env_file({"MEDIAHELP_TOKEN": "new-token"}, verify=True) is False
    assert _raw_text() == before
    # 配置页保存要拿到原因，显式要求抛出
    with pytest.raises(EnvSecretKeyMissingError):
        update_env_file({"MEDIAHELP_TOKEN": "new-token"}, verify=True, raise_secret_errors=True)


def test_115_delivery_sees_an_encrypted_cookie_as_configured() -> None:
    from services.crawler.delivery_availability import read_115_delivery_state

    update_env_file({"CLOUD115_COOKIE": "UID=1;CID=2;SEID=3"}, verify=True)

    assert read_115_delivery_state()[1] is True


def test_115_delivery_treats_an_unreadable_cookie_as_not_configured() -> None:
    # 和 Settings 一致：密钥丢了解不开的 Cookie 按没配置，不能显示能投递、提交时才失败
    from services.crawler.delivery_availability import read_115_delivery_state

    update_env_file({"CLOUD115_COOKIE": "UID=1;CID=2;SEID=3"}, verify=True)
    default_key_path().unlink()

    assert read_115_delivery_state()[1] is False


def test_a_new_key_is_not_created_while_container_env_still_holds_ciphertext(monkeypatch) -> None:
    from core.env_secrets import seal_value

    token = seal_value("TG_BOT_TOKEN", "tg-secret", current={}, key_file=default_key_path())
    monkeypatch.setenv("TG_BOT_TOKEN", token)
    default_key_path().unlink()

    # 换了新密钥，compose 里这条密文就永远解不开了
    with pytest.raises(EnvSecretKeyMissingError, match="TG_BOT_TOKEN"):
        update_env_file({"EMBY_API_KEY": "emby-key"}, verify=True, raise_secret_errors=True)
    assert update_env_file({"EMBY_API_KEY": "emby-key"}, verify=True) is False
    assert not default_key_path().exists()


def test_decrypt_tool_reads_and_writes_under_the_env_lock(monkeypatch) -> None:
    from core.storage import env_store
    from tools import env_secrets as tool

    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    held = {"value": False}
    real_lock = env_store._file_lock
    real_describe = tool.describe_env_values

    def _lock(path, **kw):
        class _Ctx:
            def __enter__(self):
                self._inner = real_lock(path, **kw)
                self._inner.__enter__()
                held["value"] = True

            def __exit__(self, *exc):
                held["value"] = False
                return self._inner.__exit__(*exc)

        return _Ctx()

    def _describe(values, **kw):
        # 读到的状态必须是加锁之后的：中间有人改了也不会被工具用旧值覆盖
        assert held["value"], "decrypt 在锁外读取 .env"
        return real_describe(values, **kw)

    monkeypatch.setattr(env_store, "_file_lock", _lock)
    monkeypatch.setattr(tool, "describe_env_values", _describe)

    assert tool.main(["decrypt", "--apply"]) == 0
    assert load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"] == "mh-secret"


def test_key_file_location_can_be_overridden(tmp_path, monkeypatch) -> None:
    key_file = tmp_path / "secrets" / "env.key"
    monkeypatch.setenv("ENV_SECRETS_KEY_FILE", str(key_file))

    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    reload_settings()

    assert key_file.exists()
    assert not (get_env_path().parent / ".env.key").exists()
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == "mh-secret"


def test_single_file_mounted_env_is_not_encrypted(monkeypatch) -> None:
    # .env 单独挂载成一个文件时，旁边的 .env.key 在容器重建后会丢：这种情况不加密，免得以后解不开
    from core.legacy_migrations import seal_plaintext_env_secrets

    dump_env_file(get_env_path(), {"MEDIAHELP_LOGIN_PASSWORD": "mh-plain"})
    monkeypatch.setattr(env_secrets, "_same_filesystem", lambda a, b: False)

    assert env_secrets.env_seal_blocked_reason(get_env_path())
    assert update_env_file({"CRAWLER_DELIVER_CD2_PASSWORD": "cd2-plain"}, verify=True)
    assert seal_plaintext_env_secrets() == []
    raw = load_env_file(get_env_path())
    assert raw["MEDIAHELP_LOGIN_PASSWORD"] == "mh-plain"
    assert raw["CRAWLER_DELIVER_CD2_PASSWORD"] == "cd2-plain"
    assert not default_key_path().exists()


def test_startup_report_covers_every_migration(tmp_path, monkeypatch) -> None:
    from bootstrap.bootstrap_app_factory import _run_startup_env_migrations

    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(tmp_path / "crawler_overrides.json"))
    (tmp_path / "crawler_overrides.json").write_text(json.dumps({"deliver_cd2": {"save_path": "/media/cd2"}}), encoding="utf-8")
    legacy = get_env_path().parent / ".env.local"
    dump_env_file(legacy, {"MEDIAHELP_LOGIN_PASSWORD": "mh-legacy", "EMBY_BASE_URL": "http://emby.local"})
    monkeypatch.setenv("TMDB_API_KEY", "plain-in-process-env")

    report = _run_startup_env_migrations()

    assert report.env_local_copied == 2
    assert report.cd2_moved == 1
    assert report.sealed_keys == ["MEDIAHELP_LOGIN_PASSWORD"]
    # 已迁进 .env 的账号密码从 .env.local 删掉；别的键不动
    assert report.env_local_scrubbed == ["MEDIAHELP_LOGIN_PASSWORD"]
    assert load_env_file(legacy) == {"EMBY_BASE_URL": "http://emby.local"}
    # 进程环境变量里的明文没法加密，只能提醒；.env 里的不算
    assert "TMDB_API_KEY" in report.process_env_plaintext
    assert "MEDIAHELP_LOGIN_PASSWORD" not in report.process_env_plaintext


def test_seal_value_prints_an_envelope_that_settings_can_open(capsys, monkeypatch) -> None:
    from tools import env_secrets as tool

    monkeypatch.setattr("sys.stdin", io.StringIO("tg-token-from-compose\n"))
    assert tool.main(["seal-value", "TG_BOT_TOKEN"]) == 0
    token = capsys.readouterr().out.strip().splitlines()[-1]

    assert token.startswith("enc:v1:")
    monkeypatch.setenv("TG_BOT_TOKEN", token)
    reload_settings()
    assert get_settings().TG_BOT_TOKEN == "tg-token-from-compose"


@pytest.mark.asyncio
async def test_config_page_reports_values_that_cannot_be_opened() -> None:
    from services.admin_config.field_registry import build_env_key_mapping
    from services.admin_config.usecases import AdminConfigUsecase

    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret", "MEDIAHELP_TOKEN": "mh-token"}, verify=True)
    default_key_path().unlink()
    reload_settings()
    usecase = AdminConfigUsecase(
        settings_provider=get_settings,
        env_loader=lambda: load_env_file(get_env_path()),
        config_key_mapping=build_env_key_mapping(),
        env_path=get_env_path(),
    )

    data = await usecase.build_unified_config()

    entries = {item["env_key"]: item for item in data["unreadable_secrets"]}
    assert entries["MEDIAHELP_LOGIN_PASSWORD"]["group"] == "forward"
    assert entries["MEDIAHELP_LOGIN_PASSWORD"]["field"] == "mediahelp_password"
    assert "密钥文件不存在" in entries["MEDIAHELP_LOGIN_PASSWORD"]["reason"]
    # 不在配置页上的键也列出来，group/field 为空
    assert entries["MEDIAHELP_TOKEN"]["group"] is None
    assert "mh-secret" not in json.dumps(data, ensure_ascii=False)


@pytest.mark.asyncio
async def test_config_page_still_loads_when_the_secret_check_cannot_read_env() -> None:
    from services.admin_config.usecases import AdminConfigUsecase

    def _unreadable_env():
        raise PermissionError("/data/.env")

    usecase = AdminConfigUsecase(settings_provider=get_settings, config_builder=lambda settings: {"forward": {}}, env_loader=_unreadable_env)

    data = await usecase.build_unified_config()

    # 检查本身失败只是少一条提示，配置页照常打开
    assert data == {"config": {"forward": {}}, "unreadable_secrets": []}


def test_legacy_copy_is_kept_while_the_env_value_cannot_be_opened() -> None:
    from core.legacy_migrations import scrub_legacy_env_local_secrets

    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    default_key_path().unlink()
    legacy = get_env_path().parent / ".env.local"
    dump_env_file(legacy, {"MEDIAHELP_LOGIN_PASSWORD": "mh-legacy"})

    # .env 里那份解不开，旧文件可能是唯一能用的一份
    assert scrub_legacy_env_local_secrets() == []
    assert load_env_file(legacy) == {"MEDIAHELP_LOGIN_PASSWORD": "mh-legacy"}


@pytest.mark.parametrize("variant", ["env-local-path-is-env", "env-local-symlinks-to-env"])
def test_scrub_never_touches_env_when_the_legacy_path_is_env_itself(variant: str, monkeypatch) -> None:
    from core.legacy_migrations import scrub_legacy_env_local_secrets

    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    before = _raw_text()
    if variant == "env-local-path-is-env":
        monkeypatch.setenv("ENV_LOCAL_PATH", str(get_env_path()))
    else:
        (get_env_path().parent / ".env.local").symlink_to(get_env_path())

    assert scrub_legacy_env_local_secrets() == []
    assert _raw_text() == before
    if variant == "env-local-symlinks-to-env":
        # 软链接没被换成一份删过键的普通文件
        assert (get_env_path().parent / ".env.local").is_symlink()


def test_startup_encryption_seals_what_env_holds_when_it_takes_the_lock(monkeypatch) -> None:
    from core.legacy_migrations import seal_plaintext_env_secrets
    from core.storage import env_store

    dump_env_file(get_env_path(), {"MEDIAHELP_LOGIN_PASSWORD": "mh-old", "EMBY_API_KEY": "emby-plain"})
    real_lock = env_store._file_lock

    @contextmanager
    def _lock(path, **kw):
        with real_lock(path, **kw):
            # 启动检查之后、拿到锁之前，配置页刚把密码改成了新的（并且已加密）
            current = load_env_file(get_env_path())
            current["MEDIAHELP_LOGIN_PASSWORD"] = env_secrets.seal_value("MEDIAHELP_LOGIN_PASSWORD", "mh-new", current={}, key_file=default_key_path())
            dump_env_file(get_env_path(), current)
            monkeypatch.setattr(env_store, "_file_lock", real_lock)
            yield

    monkeypatch.setattr(env_store, "_file_lock", _lock)

    assert seal_plaintext_env_secrets() == ["EMBY_API_KEY"]
    reload_settings()
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == "mh-new"
    assert get_settings().EMBY_API_KEY == "emby-plain"


def test_seal_value_refuses_when_the_key_would_not_survive_a_rebuild(capsys, monkeypatch) -> None:
    from tools import env_secrets as tool

    monkeypatch.setattr(env_secrets, "_same_filesystem", lambda a, b: False)
    monkeypatch.setattr("sys.stdin", io.StringIO("tg-token\n"))

    assert tool.main(["seal-value", "TG_BOT_TOKEN"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "单独挂载" in captured.err
    assert not default_key_path().exists()


def test_seal_value_only_creates_the_key_as_the_service_user(monkeypatch) -> None:
    from tools import env_secrets as tool

    owner = get_env_path().parent.stat().st_uid
    monkeypatch.setattr(tool.os, "geteuid", lambda: owner + 1)
    monkeypatch.setattr("sys.stdin", io.StringIO("tg-token\n"))

    # root 建出来的密钥文件服务读不了
    assert tool.main(["seal-value", "TG_BOT_TOKEN"]) == 2
    assert not default_key_path().exists()


def test_startup_report_is_logged_only_after_logging_is_ready(monkeypatch) -> None:
    import bootstrap.bootstrap_app_factory as factory
    from core.legacy_migrations import StartupEnvReport

    calls: list[str] = []
    monkeypatch.setattr(factory, "init_logging", lambda level: calls.append("init_logging"))
    monkeypatch.setattr(factory, "log_startup_env_report", lambda report: calls.append(f"report:{','.join(report.sealed_keys)}"))

    factory._init_logging_after_migrations("INFO", StartupEnvReport(sealed_keys=["TG_BOT_TOKEN"]))

    # 迁移时日志还没就绪，INFO 会被丢；结果要等 init_logging 之后再记
    assert calls == ["init_logging", "report:TG_BOT_TOKEN"]


def test_startup_report_says_what_to_back_up_and_what_to_fix(monkeypatch) -> None:
    import core.legacy_migrations as migrations

    recorder = _LogRecorder()
    monkeypatch.setattr(migrations, "biz", recorder)

    migrations.log_startup_env_report(
        migrations.StartupEnvReport(sealed_keys=["TG_BOT_TOKEN"], env_local_scrubbed=["HDHIVE_PASSWORD"], process_env_plaintext=["TMDB_API_KEY"])
    )

    ok_text = recorder.text("ok")
    assert "TG_BOT_TOKEN" in ok_text and str(default_key_path()) in ok_text and "decrypt --apply" in ok_text
    assert "HDHIVE_PASSWORD" in ok_text
    warn_text = recorder.text("warn")
    assert "TMDB_API_KEY" in warn_text and "seal-value" in warn_text

    # 不能加密、但也没有明文留着时不用提醒
    recorder.lines.clear()
    migrations.log_startup_env_report(migrations.StartupEnvReport(seal_blocked="单独挂载"))
    assert recorder.lines == []


def test_unreadable_ciphertext_from_the_container_env_points_to_compose(monkeypatch) -> None:
    token = env_secrets.seal_value("TG_BOT_TOKEN", "tg-secret", current={}, key_file=default_key_path())
    monkeypatch.setenv("TG_BOT_TOKEN", token)
    default_key_path().unlink()
    recorder = _LogRecorder()
    monkeypatch.setattr(env_secrets, "biz", recorder)

    reload_settings()

    assert get_settings().TG_BOT_TOKEN is None
    # 密文在 compose 里：提示要指向容器环境变量，而不是让人去改 .env
    assert "容器环境变量里的 TG_BOT_TOKEN 解不开" in recorder.text("warn")


def test_tool_points_out_ciphertext_left_in_the_container_env(capsys, monkeypatch) -> None:
    from tools import env_secrets as tool

    token = env_secrets.seal_value("TG_BOT_TOKEN", "tg-secret", current={}, key_file=default_key_path())
    monkeypatch.setenv("TG_BOT_TOKEN", token)

    assert tool.main(["status"]) == 0
    status_out = capsys.readouterr().out
    assert "容器环境变量" in status_out and "TG_BOT_TOKEN：已加密" in status_out
    assert "tg-secret" not in status_out and token not in status_out

    # 换旧镜像前 decrypt 只改得了 .env，compose 里的密文要提醒用户自己换
    assert tool.main(["decrypt", "--apply"]) == 0
    decrypt_out = capsys.readouterr().out
    assert "TG_BOT_TOKEN" in decrypt_out and "compose" in decrypt_out


def test_failed_startup_encryption_names_the_values_left_in_plaintext(monkeypatch) -> None:
    # 密钥丢了、.env 里还有靠它解开的密文：不能换新密钥，明文只能先留着
    import core.legacy_migrations as migrations

    dump_env_file(
        get_env_path(),
        {"TMDB_API_KEY": "enc:v1:broken", "HDHIVE_PASSWORD": "hd-plain", "METRICS_TOKEN": "metrics-plain"},
    )
    recorder = _LogRecorder()
    monkeypatch.setattr(migrations, "biz", recorder)

    assert migrations.seal_plaintext_env_secrets() == []

    warn_text = recorder.text("warn")
    # 这条在日志初始化之前记，字段显示不出来：留成明文的是哪几项要写在正文里，免得看成 TMDB_API_KEY 是明文
    assert "HDHIVE_PASSWORD、METRICS_TOKEN 仍是明文" in warn_text
    assert "TMDB_API_KEY" in warn_text and "。。" not in warn_text
    assert "hd-plain" not in warn_text and "metrics-plain" not in warn_text
    assert load_env_file(get_env_path())["HDHIVE_PASSWORD"] == "hd-plain"

    # 按提示删掉解不开的值之后再启动：剩下的明文照提示说的自动加密
    from tools import env_secrets as tool

    assert tool.main(["drop-unreadable", "--apply"]) == 0
    assert migrations.seal_plaintext_env_secrets() == ["HDHIVE_PASSWORD", "METRICS_TOKEN"]
    reload_settings()
    assert get_settings().HDHIVE_PASSWORD == "hd-plain"


def test_startup_encryption_names_the_plaintext_left_when_writing_fails(monkeypatch) -> None:
    import core.legacy_migrations as migrations

    dump_env_file(get_env_path(), {"HDHIVE_PASSWORD": "hd-plain", "METRICS_TOKEN": "metrics-plain"})
    recorder = _LogRecorder()
    monkeypatch.setattr(migrations, "biz", recorder)

    def _write_fails(compute, **kw):
        compute(load_env_file(get_env_path()))
        return False

    monkeypatch.setattr(migrations, "transform_env_file", _write_fails)
    assert migrations.seal_plaintext_env_secrets() == []
    assert "HDHIVE_PASSWORD、METRICS_TOKEN 仍是明文" in recorder.text("warn")

    # 还没进锁就出错（比如锁文件建不了）：用进锁前看到的明文
    recorder.lines.clear()

    def _lock_fails(compute, **kw):
        raise PermissionError("lock")

    monkeypatch.setattr(migrations, "transform_env_file", _lock_fails)
    assert migrations.seal_plaintext_env_secrets() == []
    assert "HDHIVE_PASSWORD、METRICS_TOKEN 仍是明文" in recorder.text("warn")


def test_unreadable_value_in_env_warning_reads_naturally(monkeypatch) -> None:
    dump_env_file(get_env_path(), {"TMDB_API_KEY": "enc:v1:broken"})
    recorder = _LogRecorder()
    monkeypatch.setattr(env_secrets, "biz", recorder)

    reload_settings()

    assert ".env 里的 TMDB_API_KEY 解不开" in recorder.text("warn")
