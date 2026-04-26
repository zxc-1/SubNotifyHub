from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import tg_bot.app.parse_urls as parse_urls

ROOT = Path(__file__).resolve().parents[2]
PARSE_URLS_PATH = ROOT / "tg_bot/app/parse_urls.py"


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn_once", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def warn(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def detail(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "detail", "msg": msg, "args": args, "key": key, "kwargs": kwargs})


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("tg_bot.app.parse_urls.")
    return f"{owner}:{reason}"


def _owner_key(site: str, reason: str) -> str:
    return f"tg_bot.app.parse_urls:{_owner_reason(site, reason)}"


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
    assert degraded["recovered_by"] == "tg_bot.app.parse_urls.warn_once"
    assert degraded["impact_scope"] == "url_parse_entry"
    json.dumps(event["kwargs"], ensure_ascii=False)


def test_parse_urls_exception_policy_declares_url_entry_policy() -> None:
    source = PARSE_URLS_PATH.read_text(encoding="utf-8")

    assert "def _warn_parse_urls(" in source
    assert "build_degraded_context(" in source
    assert "EXCEPTION_POLICY" in source
    assert "URL 解析入口=degrade-with-log" in source
    assert "telegra helper=degrade-with-log" in source
    assert "share normalize=degrade-with-log" in source


def test_parse_urls_warn_key_and_reason_include_site_to_avoid_dedup_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parse_urls, "biz", recorder)

    parse_urls._warn_parse_urls(
        "⚠️ first telegra helper failed。建议：检查 telegra helper。",
        site="tg_bot.app.parse_urls._resolve_telegra_share_urls.get_http_client",
        reason="telegra_helper_failed",
        exception_policy="degrade-with-log",
    )
    parse_urls._warn_parse_urls(
        "⚠️ second telegra helper failed。建议：检查 telegra helper。",
        site="tg_bot.app.parse_urls._resolve_telegra_share_urls.resolve_page_share_urls",
        reason="telegra_helper_failed",
        exception_policy="degrade-with-log",
    )

    assert [event["key"] for event in recorder.events] == [
        _owner_key("tg_bot.app.parse_urls._resolve_telegra_share_urls.get_http_client", "telegra_helper_failed"),
        _owner_key("tg_bot.app.parse_urls._resolve_telegra_share_urls.resolve_page_share_urls", "telegra_helper_failed"),
    ]
    assert len({event["kwargs"]["reason"] for event in recorder.events}) == 2


def test_parse_urls_warn_helper_enables_exc_info_when_exc_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parse_urls, "biz", recorder)

    parse_urls._warn_parse_urls(
        "⚠️ parse url helper failed。建议：检查 traceback。",
        site="tg_bot.app.parse_urls._resolve_telegra_share_urls.get_http_client",
        reason="telegra_http_client_failed",
        exception_policy="degrade-with-log",
        exc=RuntimeError("client failed"),
    )

    assert recorder.events[0]["kwargs"]["exc_info"] is True


@pytest.mark.asyncio
async def test_telegra_http_client_failure_degrades_with_log(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parse_urls, "biz", recorder)

    async def _get_http_client_boom() -> object:
        raise RuntimeError("client unavailable")

    monkeypatch.setattr(parse_urls, "get_http_client", _get_http_client_boom)

    share, offline, hdhive, stats = await parse_urls._resolve_telegra_share_urls(["https://telegra.ph/demo"])

    assert share == []
    assert offline == []
    assert hdhive == []
    assert stats["client_error"] == 1
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.app.parse_urls._resolve_telegra_share_urls.get_http_client",
        expected_reason="telegra_http_client_failed",
        policy="degrade-with-log",
    )


@pytest.mark.asyncio
async def test_share_normalize_failure_degrades_with_log(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(parse_urls, "biz", recorder)

    async def _resolve_telegra(_urls: list[str]) -> tuple[list[str], list[str], list[str], dict[str, int]]:
        return (
            ["https://115.com/s/resolved-share?password=pppp"],
            ["magnet:?xt=urn:btih:demo"],
            ["https://hdhive.com/tv/demo"],
            {"total": 1, "ok": 1},
        )

    def _normalize_boom(_urls: list[str]) -> list[str]:
        raise ValueError("normalize failed")

    monkeypatch.setattr(parse_urls, "_resolve_telegra_share_urls", _resolve_telegra)
    monkeypatch.setattr(parse_urls, "normalize_share_url_set", _normalize_boom)

    share, offline, hdhive, tip = await parse_urls.resolve_telegra_and_normalize_url_sets(
        share_urls=["https://115.com/s/base-share"],
        telegra_urls=["https://telegra.ph/demo"],
        offline_urls=[],
    )

    assert share == ["https://115.com/s/base-share", "https://115.com/s/resolved-share?password=pppp"]
    assert offline == ["magnet:?xt=urn:btih:demo"]
    assert hdhive == ["https://hdhive.com/tv/demo"]
    assert tip is None
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.app.parse_urls.resolve_telegra_and_normalize_url_sets.normalize_share_url_set",
        expected_reason="share_url_normalize_failed",
        policy="degrade-with-log",
    )
