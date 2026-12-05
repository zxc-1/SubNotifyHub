"""运维工具 python -m tools.env_secrets：status / decrypt / drop-unreadable / seal-value。"""

from __future__ import annotations

import json

import pytest

from core.env_secrets import EnvSecretKeyMissingError, default_key_path, open_env_values
from core.runtime_env import get_env_path
from core.storage import load_env_file, update_env_file
from tools import env_secrets as tool

ACCOUNTS = json.dumps([{"username": "alice", "password": "hd-secret-1", "remark": "主号"}], ensure_ascii=False)


def _raw_text() -> str:
    return get_env_path().read_text(encoding="utf-8")


def test_status_lists_states_without_printing_values(capsys) -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS}, verify=True)
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-plain"}, verify=True, seal_secrets=False)

    assert tool.main(["status"]) == 0

    out = capsys.readouterr().out
    assert "HDHIVE_ACCOUNTS" in out and "已加密" in out
    assert "MEDIAHELP_LOGIN_PASSWORD" in out and "明文" in out
    assert "hd-secret-1" not in out and "mh-plain" not in out and "enc:v1:" not in out


def test_decrypt_previews_by_default_and_writes_plaintext_with_apply(capsys) -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS, "MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    before = _raw_text()

    assert tool.main(["decrypt"]) == 0
    assert _raw_text() == before

    assert tool.main(["decrypt", "--apply"]) == 0
    raw = load_env_file(get_env_path())
    assert raw["HDHIVE_ACCOUNTS"] == ACCOUNTS
    assert raw["MEDIAHELP_LOGIN_PASSWORD"] == "mh-secret"
    assert "mh-secret" not in capsys.readouterr().out


def test_decrypt_refuses_when_something_cannot_be_opened() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    default_key_path().unlink()
    before = _raw_text()

    assert tool.main(["decrypt", "--apply"]) == 2
    assert _raw_text() == before


def test_drop_unreadable_clears_values_so_a_new_key_can_be_created() -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS, "MEDIAHELP_LOGIN_PASSWORD": "mh-old"}, verify=True)
    default_key_path().unlink()
    with pytest.raises(EnvSecretKeyMissingError):
        update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True, raise_secret_errors=True)

    assert tool.main(["drop-unreadable"]) == 0
    assert "HDHIVE_ACCOUNTS" in load_env_file(get_env_path())

    assert tool.main(["drop-unreadable", "--apply"]) == 0
    raw = load_env_file(get_env_path())
    assert "HDHIVE_ACCOUNTS" not in raw and "MEDIAHELP_LOGIN_PASSWORD" not in raw

    assert update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-new"}, verify=True)
    assert open_env_values(load_env_file(get_env_path()), keep_unreadable=False)["MEDIAHELP_LOGIN_PASSWORD"] == "mh-new"


def test_apply_refuses_when_not_running_as_the_env_file_owner(monkeypatch) -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    before = _raw_text()
    owner = get_env_path().stat().st_uid
    monkeypatch.setattr(tool.os, "geteuid", lambda: owner + 1)

    assert tool.main(["decrypt", "--apply"]) == 2
    assert _raw_text() == before


def test_apply_reports_a_failed_write_and_leaves_env_unchanged(capsys, monkeypatch) -> None:
    import core.storage.fs as fs

    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    before = _raw_text()

    def _disk_full(path, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(fs, "dump_env_file", _disk_full)

    assert tool.main(["decrypt", "--apply"]) == 2
    assert "写入 .env 失败" in capsys.readouterr().out
    assert _raw_text() == before


def test_apply_reports_when_env_cannot_be_read(capsys, monkeypatch) -> None:
    import core.storage.fs as fs

    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)

    def _no_permission(path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(fs, "load_env_file", _no_permission)

    assert tool.main(["drop-unreadable", "--apply"]) == 2
    assert "读不了 .env" in capsys.readouterr().out
