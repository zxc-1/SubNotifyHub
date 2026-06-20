from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core import webhook_security


def _request(
    *,
    peer: str,
    headers: dict[str, str] | None = None,
    query: dict[str, str] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        client=SimpleNamespace(host=peer),
        headers=headers or {},
        query_params=query or {},
    )


def _settings(**overrides: object) -> SimpleNamespace:
    values = {
        "WEBHOOK_TRUST_PROXY_HEADERS": False,
        "WEBHOOK_TRUSTED_PROXY_IPS": [],
        "WEBHOOK_ALLOWED_IPS": [],
        "WEBHOOK_SECRET": "",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_get_remote_ip_trusts_xff_only_from_configured_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"],
        ),
    )

    request = _request(
        peer="10.0.0.1",
        headers={"X-Forwarded-For": "203.0.113.8, 10.0.0.1"},
    )

    assert webhook_security.get_remote_ip(request) == "203.0.113.8"


def test_get_remote_ip_ignores_spoofed_xff_from_untrusted_peer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"],
        ),
    )

    request = _request(
        peer="198.51.100.9",
        headers={"X-Forwarded-For": "203.0.113.8"},
    )

    assert webhook_security.get_remote_ip(request) == "198.51.100.9"


def test_verify_emby_webhook_allows_xff_client_when_trusted_proxy_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"],
            WEBHOOK_ALLOWED_IPS=["203.0.113.0/24"],
        ),
    )

    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": "203.0.113.8"})

    webhook_security.verify_emby_webhook(request)


def test_verify_emby_webhook_rejects_spoofed_xff_from_untrusted_peer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"],
            WEBHOOK_ALLOWED_IPS=["203.0.113.0/24"],
        ),
    )

    request = _request(peer="198.51.100.9", headers={"X-Forwarded-For": "203.0.113.8"})

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(request)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "IP_NOT_ALLOWED"


def test_verify_emby_webhook_rejects_when_allowed_ip_list_misses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_ALLOWED_IPS=["203.0.113.0/24"]),
    )

    request = _request(peer="198.51.100.9")

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(request)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "IP_NOT_ALLOWED"
