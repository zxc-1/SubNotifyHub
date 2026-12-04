"""Emby Webhook Secret 也可以放在请求头里：X-Webhook-Token 或 Authorization: Bearer，?token= 继续可用。

前面有反向代理时由代理加请求头，URL 里就不用带 Secret（不会进 Emby、代理和访问日志）。
"""

from __future__ import annotations

import hmac
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core import webhook_security

_SECRET = "emby-header-secret"


def _settings(secret: object = _SECRET) -> SimpleNamespace:
    return SimpleNamespace(
        WEBHOOK_TRUST_PROXY_HEADERS=False,
        WEBHOOK_TRUSTED_PROXY_IPS=[],
        WEBHOOK_ALLOWED_IPS=[],
        WEBHOOK_SECRET=secret,
    )


def _request(headers: dict[str, str] | None = None, query: dict[str, str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers=headers or {}, query_params=query or {})


@pytest.mark.parametrize(
    ("headers", "query"),
    [
        pytest.param({"X-Webhook-Token": _SECRET}, None, id="x-webhook-token"),
        pytest.param({"Authorization": f"Bearer {_SECRET}"}, None, id="bearer"),
        pytest.param({"Authorization": f"bearer   {_SECRET} "}, None, id="bearer-case-and-spaces"),
        pytest.param(None, {"token": _SECRET}, id="query-still-works"),
        # 代理给所有上游注入了别的 Authorization 时，Emby 自己带的 ?token= 仍然有效
        pytest.param({"Authorization": "Bearer proxy-injected"}, {"token": _SECRET}, id="unrelated-bearer-plus-query"),
        pytest.param({"Authorization": "Basic dXNlcjpwYXNz"}, {"token": _SECRET}, id="basic-plus-query"),
        pytest.param({"X-Webhook-Token": _SECRET}, {"token": "stale"}, id="header-plus-stale-query"),
    ],
)
def test_matching_token_from_any_supported_place_is_accepted(monkeypatch: pytest.MonkeyPatch, headers, query) -> None:
    monkeypatch.setattr(webhook_security, "get_settings", lambda: _settings())

    webhook_security.verify_emby_webhook(_request(headers, query))


@pytest.mark.parametrize(
    ("headers", "query", "detail"),
    [
        pytest.param(None, None, "MISSING_TOKEN", id="nothing"),
        pytest.param({"X-Webhook-Token": ""}, {"token": ""}, "MISSING_TOKEN", id="empty-values"),
        pytest.param({"Authorization": "Bearer"}, None, "MISSING_TOKEN", id="bearer-without-value"),
        pytest.param({"Authorization": f"Basic {_SECRET}"}, None, "MISSING_TOKEN", id="basic-is-not-a-token"),
        pytest.param({"Authorization": _SECRET}, None, "MISSING_TOKEN", id="raw-authorization-is-not-a-token"),
        pytest.param({"X-Webhook-Token": "wrong"}, None, "INVALID_TOKEN", id="wrong-header"),
        pytest.param({"Authorization": "Bearer wrong"}, None, "INVALID_TOKEN", id="wrong-bearer"),
        pytest.param({"X-Webhook-Token": "wrong"}, {"token": "also-wrong"}, "INVALID_TOKEN", id="all-wrong"),
    ],
)
def test_missing_or_wrong_token_is_403(monkeypatch: pytest.MonkeyPatch, headers, query, detail: str) -> None:
    monkeypatch.setattr(webhook_security, "get_settings", lambda: _settings())

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(_request(headers, query))

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == detail


@pytest.mark.parametrize("secret", [None, ""])
def test_no_secret_configured_still_skips_the_check(monkeypatch: pytest.MonkeyPatch, secret: object) -> None:
    monkeypatch.setattr(webhook_security, "get_settings", lambda: _settings(secret))

    webhook_security.verify_emby_webhook(_request({"X-Webhook-Token": "anything"}))


def test_header_token_is_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def _spy(a, b):  # type: ignore[no-untyped-def]
        calls.append((bytes(a), bytes(b)))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", _spy)
    monkeypatch.setattr(webhook_security, "get_settings", lambda: _settings())

    webhook_security.verify_emby_webhook(_request({"X-Webhook-Token": _SECRET}))

    assert (_SECRET.encode(), _SECRET.encode()) in calls
