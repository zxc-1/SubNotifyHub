from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import tg_bot.common.parser_share as parser_share

ROOT = Path(__file__).resolve().parents[2]
PARSER_SHARE_PATH = ROOT / "tg_bot/common/parser_share.py"


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn_once", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def detail(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "detail", "msg": msg, "args": args, "key": key, "kwargs": kwargs})


class _ShareReBoom:
    def findall(self, _text: str) -> list[str]:
        raise RuntimeError("share regex failed")


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("tg_bot.common.parser_share.")
    return f"{owner}:{reason}"


def _owner_key(site: str, reason: str) -> str:
    return f"tg_bot.common.parser_share:{_owner_reason(site, reason)}"


def _assert_warn_event(event: dict[str, Any], *, expected_site: str, expected_reason: str, policy: str) -> None:
    expected_owner_reason = _owner_reason(expected_site, expected_reason)
    assert event["level"] == "warn_once"
    assert event["key"] == _owner_key(expected_site, expected_reason)
    assert event["kwargs"]["site"] == expected_site
    assert event["kwargs"]["reason"] == expected_owner_reason
    assert event["kwargs"]["exception_policy"] == policy
    degraded = event["kwargs"]["degraded"]
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_owner_reason
    assert degraded["recovered_by"] == "tg_bot.common.parser_share.warn_once"
    assert degraded["impact_scope"] == "parser_share"
    json.dumps(event["kwargs"], ensure_ascii=False)


def test_parser_share_exception_policy_declares_parser_compat_policy() -> None:
    source = PARSER_SHARE_PATH.read_text(encoding="utf-8")

    assert "def _warn_parser_share(" in source
    assert "build_degraded_context(" in source
    assert "EXCEPTION_POLICY" in source
    assert "分享链接解析兼容=degrade-with-log" in source
    assert "结构性解析错误不得吞掉" in source


def test_parser_share_warn_key_and_reason_include_site_to_avoid_dedup_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parser_share, "biz", recorder)

    parser_share._warn_parser_share(
        "⚠️ first parser helper failed。建议：检查 parser helper。",
        site="tg_bot.common.parser_share._extract_valid_share_urls.share_re",
        reason="parser_helper_failed",
        exception_policy="degrade-with-log",
    )
    parser_share._warn_parser_share(
        "⚠️ second parser helper failed。建议：检查 parser helper。",
        site="tg_bot.common.parser_share._extract_valid_share_urls.strict_locator",
        reason="parser_helper_failed",
        exception_policy="degrade-with-log",
    )

    assert [event["key"] for event in recorder.events] == [
        _owner_key("tg_bot.common.parser_share._extract_valid_share_urls.share_re", "parser_helper_failed"),
        _owner_key("tg_bot.common.parser_share._extract_valid_share_urls.strict_locator", "parser_helper_failed"),
    ]
    assert len({event["kwargs"]["reason"] for event in recorder.events}) == 2


def test_parser_share_warn_helper_enables_exc_info_when_exc_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parser_share, "biz", recorder)

    parser_share._warn_parser_share(
        "⚠️ parser share helper failed。建议：检查 traceback。",
        site="tg_bot.common.parser_share._extract_valid_share_urls.share_re",
        reason="share_re_match_failed",
        exception_policy="degrade-with-log",
        exc=RuntimeError("regex failed"),
    )

    assert recorder.events[0]["kwargs"]["exc_info"] is True


def test_share_regex_failure_degrades_with_log(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parser_share, "biz", recorder)
    monkeypatch.setattr(parser_share, "_share_re", lambda: _ShareReBoom())

    assert parser_share._extract_valid_share_urls("no share here") == []
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.common.parser_share._extract_valid_share_urls.share_re",
        expected_reason="share_re_match_failed",
        policy="degrade-with-log",
    )


def test_share115_helper_import_failure_degrades_to_unique_strings(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parser_share, "biz", recorder)
    monkeypatch.setattr(
        parser_share,
        "_load_share115_module",
        lambda: (_ for _ in ()).throw(ImportError("share115 unavailable")),
    )

    result = parser_share.normalize_share_url_set(
        [
            "115.com/s/swabcde1",
            "115.com/s/swabcde1",
            "115.com/s/swabcde2",
        ]
    )

    assert result == ["https://115.com/s/swabcde1", "https://115.com/s/swabcde2"]
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.common.parser_share._load_share_url_helpers.import_share115",
        expected_reason="share115_helper_import_failed",
        policy="degrade-with-log",
    )
