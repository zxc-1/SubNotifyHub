"""HDHIVE_ACCOUNTS 解析失败时，日志只记长度/类型，不记原文（原文里有账号密码）。"""

from __future__ import annotations

import contextlib
import logging
import traceback
from types import SimpleNamespace
from typing import Any, Callable

import pytest

import core.logging.bizlog as bizlog_module
import core.logging.bizlogger_adapter as bizlogger_adapter_module
from services.admin_config import hdhive_accounts
from tg_bot.features.hdhive import auth as hdhive_auth
from tg_bot.features.hdhive import checkin as hdhive_checkin

_PASSWORD = "Pw-7f3a-hdhive-leak"
# 末尾缺 "]"：JSON 解析失败；密码落在旧代码截取的前 120/160 字符内
_RAW = '[{"username":"alice","password":"' + _PASSWORD + '","remark":"r"}'
_LOGGERS = ("emby_notifier.admin", "tg_bot.features.hdhive.auth", "tg_bot.features.hdhive.checkin")


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(names: tuple[str, ...]):
    handler = _Capture()
    saved = []
    for name in names:
        base = logging.getLogger(name)
        saved.append((base, base.level, base.propagate))
        base.addHandler(handler)
        base.setLevel(logging.DEBUG)
        base.propagate = False
    try:
        yield handler.records
    finally:
        for base, level, propagate in saved:
            base.removeHandler(handler)
            base.setLevel(level)
            base.propagate = propagate


@pytest.fixture(autouse=True)
def _fresh_warn_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # warn_once 按 key 进程内去重；不清空的话第二次调用不出日志，断言会空过。
    monkeypatch.setattr(bizlog_module, "_WARN_ONCE_KEYS", set())
    monkeypatch.setattr(bizlogger_adapter_module, "_WARN_ONCE_KEYS", set())


def _record_text(record: logging.LogRecord) -> str:
    text = f"{record.getMessage()} {vars(record)!r}"
    if record.exc_info and record.exc_info[1] is not None:
        text += "".join(traceback.format_exception(*record.exc_info))
    return text


def _fields(record: logging.LogRecord) -> dict[str, Any]:
    kv = getattr(record, "kv", None)
    return {**vars(record), **(kv if isinstance(kv, dict) else {})}


def _parse_admin() -> object:
    return hdhive_accounts.parse_hdhive_accounts_raw(_RAW)


def _parse_tg_auth(monkeypatch: pytest.MonkeyPatch) -> object:
    monkeypatch.setattr(hdhive_auth, "get_settings", lambda: SimpleNamespace(HDHIVE_ACCOUNTS=_RAW))
    return hdhive_auth._get_credentials()


def _parse_tg_checkin(monkeypatch: pytest.MonkeyPatch) -> object:
    monkeypatch.setattr(hdhive_checkin, "get_settings", lambda: SimpleNamespace(HDHIVE_ACCOUNTS=_RAW))
    return hdhive_checkin._parse_accounts_from_settings()


_SITES: list[Any] = [
    pytest.param(lambda _mp: _parse_admin(), [], id="admin_config"),
    pytest.param(_parse_tg_auth, (None, None), id="tg_auth"),
    pytest.param(_parse_tg_checkin, [], id="tg_checkin"),
]


@pytest.mark.parametrize(("parse", "expected"), _SITES)
def test_hdhive_accounts_parse_failure_logs_length_not_raw(monkeypatch: pytest.MonkeyPatch, parse: Callable[[Any], object], expected: object) -> None:
    with _capture(_LOGGERS) as records:
        result = parse(monkeypatch)

    assert result == expected
    assert records, "解析失败必须留日志"
    for record in records:
        assert _PASSWORD not in _record_text(record)
        assert "样例" not in _fields(record)
    assert any(_fields(record).get("长度") == len(_RAW) for record in records)
