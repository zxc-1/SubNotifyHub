from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from core import webhook_security


def _request(
    *,
    peer: str,
    headers: dict[str, str] | list[tuple[str, str]] | None = None,
    query: dict[str, str] | None = None,
) -> Request:
    header_items = headers.items() if isinstance(headers, dict) else headers or []
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/emby/webhook",
            "client": (peer, 12345),
            "headers": [(key.lower().encode("ascii"), value.encode("latin-1")) for key, value in header_items],
            "query_string": urlencode(query or {}).encode("ascii"),
        }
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


@pytest.mark.parametrize(
    ("peer", "trusted", "forwarded", "expected"),
    [
        ("10.0.0.1", ["10.0.0.0/24"], "203.0.113.8, 198.51.100.9", "198.51.100.9"),
        ("10.0.0.1", ["10.0.0.0/24"], "203.0.113.8, 198.51.100.9, 10.0.0.2, 10.0.0.3", "198.51.100.9"),
        ("10.0.0.1", ["10.0.0.0/24"], "203.0.113.8, 10.0.0.2, 10.0.0.3", "203.0.113.8"),
        (
            "2001:db8:10::1",
            ["2001:db8:10::/64"],
            "2001:db8:30::8, 2001:db8:20::9, 2001:db8:10::2",
            "2001:db8:20::9",
        ),
        ("2001:db8:10::1", ["2001:db8:10::/64"], "2001:db8:20::9", "2001:db8:20::9"),
    ],
)
def test_get_remote_ip_stops_at_first_untrusted_forwarder(
    monkeypatch: pytest.MonkeyPatch, peer: str, trusted: list[str], forwarded: str, expected: str
) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=trusted),
    )

    request = _request(peer=peer, headers={"X-Forwarded-For": forwarded})

    assert webhook_security.get_remote_ip(request) == expected


def test_verify_emby_webhook_rejects_spoofed_prefix_behind_trusted_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"],
            WEBHOOK_ALLOWED_IPS=["203.0.113.8/32"],
        ),
    )
    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": "203.0.113.8, 198.51.100.9"})

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(request)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "IP_NOT_ALLOWED"


@pytest.mark.parametrize(
    "forwarded",
    ["203.0.113.8, invalid, 10.0.0.2", "203.0.113.8,,10.0.0.2", "203.0.113.8,", ",203.0.113.8", "", "   "],
)
def test_get_remote_ip_marks_malformed_chain_unknown(monkeypatch: pytest.MonkeyPatch, forwarded: str) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.0/24"]),
    )
    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": forwarded, "X-Real-IP": "203.0.113.8"})

    assert webhook_security.get_remote_ip(request) == "unknown"


@pytest.mark.parametrize(("forwarded", "expected"), [("203.0.113.8", "203.0.113.8"), ("203.0.113.8, 10.0.0.2", "unknown")])
def test_get_remote_ip_accepts_only_single_x_real_ip(monkeypatch: pytest.MonkeyPatch, forwarded: str, expected: str) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.0/24"]),
    )
    request = _request(peer="10.0.0.1", headers={"X-Real-IP": forwarded})

    assert webhook_security.get_remote_ip(request) == expected


@pytest.mark.parametrize(("trust_headers", "trusted"), [(False, ["10.0.0.0/24"]), (True, [])])
def test_get_remote_ip_requires_explicit_proxy_trust(monkeypatch: pytest.MonkeyPatch, trust_headers: bool, trusted: list[str]) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_TRUST_PROXY_HEADERS=trust_headers, WEBHOOK_TRUSTED_PROXY_IPS=trusted),
    )
    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": "203.0.113.8"})

    assert webhook_security.get_remote_ip(request) == "10.0.0.1"


@pytest.mark.parametrize(("token", "error"), [(None, "MISSING_TOKEN"), ("wrong-test-token", "INVALID_TOKEN"), ("test-webhook-token", None)])
def test_verify_emby_webhook_preserves_token_check_after_trusted_proxy(monkeypatch: pytest.MonkeyPatch, token: str | None, error: str | None) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.0/24"],
            WEBHOOK_ALLOWED_IPS=["203.0.113.8/32"],
            WEBHOOK_SECRET="test-webhook-token",
        ),
    )
    request = _request(
        peer="10.0.0.1",
        headers={"X-Forwarded-For": "203.0.113.8, 10.0.0.2"},
        query={"token": token} if token is not None else {},
    )

    if error is None:
        webhook_security.verify_emby_webhook(request)
    else:
        with pytest.raises(HTTPException) as exc_info:
            webhook_security.verify_emby_webhook(request)
        assert exc_info.value.status_code == 403
        assert exc_info.value.detail == error


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-For": "invalid, 198.51.100.9"},
        {"X-Forwarded-For": "198.51.100.9,"},
        {"X-Forwarded-For": "10.0.0.2, 10.0.0.3"},
        {"X-Forwarded-For": "", "X-Real-IP": "10.0.0.2"},
        {"X-Real-IP": "203.0.113.8, 10.0.0.2"},
    ],
)
def test_verify_emby_webhook_rejects_unknown_client_even_if_proxy_is_allowlisted(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.0/24"],
            WEBHOOK_ALLOWED_IPS=["10.0.0.0/8"],
        ),
    )
    request = _request(peer="10.0.0.1", headers=headers)

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(request)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "INVALID_REMOTE_IP"


@pytest.mark.parametrize(
    ("peer", "trusted", "values", "expected"),
    [
        ("10.0.0.1", ["10.0.0.0/24"], ["203.0.113.8", "198.51.100.9, 10.0.0.2"], "198.51.100.9"),
        ("10.0.0.1", ["10.0.0.0/24"], ["203.0.113.8, invalid", "198.51.100.9"], "unknown"),
        ("10.0.0.1", ["10.0.0.0/24"], ["203.0.113.8", ""], "unknown"),
        ("10.0.0.1", ["10.0.0.0/24"], ["10.0.0.2", "10.0.0.3"], "unknown"),
        ("2001:db8:10::1", ["2001:db8:10::/64"], ["2001:db8:30::8", "2001:db8:20::9, 2001:db8:10::2"], "2001:db8:20::9"),
    ],
)
def test_get_remote_ip_validates_repeated_xff_as_one_ordered_chain(
    monkeypatch: pytest.MonkeyPatch, peer: str, trusted: list[str], values: list[str], expected: str
) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=trusted),
    )
    request = _request(peer=peer, headers=[("X-Forwarded-For", value) for value in values])

    assert webhook_security.get_remote_ip(request) == expected


def test_verify_emby_webhook_rejects_spoofed_repeated_xff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"],
            WEBHOOK_ALLOWED_IPS=["203.0.113.8/32"],
        ),
    )
    request = _request(peer="10.0.0.1", headers=[("X-Forwarded-For", "203.0.113.8"), ("X-Forwarded-For", "198.51.100.9")])

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(request)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "IP_NOT_ALLOWED"


@pytest.mark.parametrize(
    "headers",
    [
        [("X-Real-IP", "203.0.113.8"), ("X-Real-IP", "198.51.100.9")],
        [("X-Real-IP", "203.0.113.8"), ("X-Real-IP", "203.0.113.8")],
        [("X-Forwarded-For", "203.0.113.8"), ("X-Real-IP", "203.0.113.8"), ("X-Real-IP", "198.51.100.9")],
    ],
)
def test_verify_emby_webhook_rejects_ambiguous_repeated_x_real_ip(monkeypatch: pytest.MonkeyPatch, headers: list[tuple[str, str]]) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.0/24"],
            WEBHOOK_ALLOWED_IPS=["203.0.113.8/32", "10.0.0.0/8"],
        ),
    )
    request = _request(peer="10.0.0.1", headers=headers)

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_emby_webhook(request)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "INVALID_REMOTE_IP"


@pytest.mark.parametrize(
    ("peer", "trust_headers", "trusted", "headers"),
    [
        ("10.0.0.1", True, ["10.0.0.0/24"], {}),
        ("10.0.0.1", False, ["10.0.0.0/24"], {"X-Forwarded-For": "invalid"}),
        ("10.0.0.1", True, [], {"X-Forwarded-For": "invalid"}),
        ("198.51.100.9", True, ["10.0.0.0/24"], {"X-Forwarded-For": "invalid", "X-Real-IP": "203.0.113.8"}),
    ],
)
def test_verify_emby_webhook_still_accepts_allowlisted_direct_peers(
    monkeypatch: pytest.MonkeyPatch, peer: str, trust_headers: bool, trusted: list[str], headers: dict[str, str]
) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_TRUST_PROXY_HEADERS=trust_headers, WEBHOOK_TRUSTED_PROXY_IPS=trusted, WEBHOOK_ALLOWED_IPS=[peer]),
    )
    request = _request(peer=peer, headers=headers)

    webhook_security.verify_emby_webhook(request)


@pytest.mark.parametrize(("token", "error"), [(None, "MISSING_TOKEN"), ("wrong-test-token", "INVALID_TOKEN"), ("test-webhook-token", None)])
def test_verify_emby_webhook_preserves_token_only_auth_for_unknown_client(monkeypatch: pytest.MonkeyPatch, token: str | None, error: str | None) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(
            WEBHOOK_TRUST_PROXY_HEADERS=True,
            WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.0/24"],
            WEBHOOK_SECRET="test-webhook-token",
        ),
    )
    request = _request(
        peer="10.0.0.1",
        headers={"X-Forwarded-For": "invalid, 198.51.100.9"},
        query={"token": token} if token is not None else {},
    )

    if error is None:
        webhook_security.verify_emby_webhook(request)
    else:
        with pytest.raises(HTTPException) as exc_info:
            webhook_security.verify_emby_webhook(request)
        assert exc_info.value.status_code == 403
        assert exc_info.value.detail == error
