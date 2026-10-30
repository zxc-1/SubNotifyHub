from __future__ import annotations

from collections.abc import Mapping
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core import webhook_security


def _request(
    *,
    peer: str,
    headers: Mapping[str, str] | None = None,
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


def _trust_proxies(monkeypatch: pytest.MonkeyPatch, *cidrs: str) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: _settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=list(cidrs)),
    )


def test_get_remote_ip_ignores_client_supplied_xff_left_of_proxy_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    # nginx 的 $proxy_add_x_forwarded_for 把真实来源追加在最右边，左边是客户端自己带的头
    _trust_proxies(monkeypatch, "10.0.0.1/32")

    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.9"})

    assert webhook_security.get_remote_ip(request) == "198.51.100.9"


def test_get_remote_ip_skips_every_trusted_hop_from_the_right(monkeypatch: pytest.MonkeyPatch) -> None:
    # CDN -> nginx -> 应用：CDN 节点也填成可信时，取再往左的第一个不可信地址
    _trust_proxies(monkeypatch, "10.0.0.1/32", "172.64.0.0/13")

    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.9, 172.64.1.1"})

    assert webhook_security.get_remote_ip(request) == "198.51.100.9"


def test_get_remote_ip_uses_leftmost_hop_when_every_hop_is_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    _trust_proxies(monkeypatch, "10.0.0.0/24")

    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": "10.0.0.7, 10.0.0.2"})

    assert webhook_security.get_remote_ip(request) == "10.0.0.7"


def test_get_remote_ip_falls_back_to_peer_when_proxy_entry_is_not_an_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    # 最右边那段不是 IP：不能越过它去信左边客户端自己写的值
    _trust_proxies(monkeypatch, "10.0.0.1/32")

    request = _request(peer="10.0.0.1", headers={"X-Forwarded-For": "203.0.113.8, unknown"})

    assert webhook_security.get_remote_ip(request) == "10.0.0.1"


def test_get_remote_ip_reads_every_xff_header_line(monkeypatch: pytest.MonkeyPatch) -> None:
    # 客户端带一行、代理再追加一行：只看第一行就会拿到客户端伪造的值
    from starlette.datastructures import Headers

    _trust_proxies(monkeypatch, "10.0.0.1/32")
    headers = Headers(raw=[(b"x-forwarded-for", b"1.2.3.4"), (b"x-forwarded-for", b"198.51.100.9")])

    request = _request(peer="10.0.0.1", headers=headers)

    assert webhook_security.get_remote_ip(request) == "198.51.100.9"


def test_get_remote_ip_uses_x_real_ip_when_xff_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    _trust_proxies(monkeypatch, "10.0.0.1/32")

    assert webhook_security.get_remote_ip(_request(peer="10.0.0.1", headers={"X-Real-IP": "198.51.100.9"})) == "198.51.100.9"
    assert webhook_security.get_remote_ip(_request(peer="10.0.0.1", headers={"X-Forwarded-For": " , ", "X-Real-IP": "198.51.100.9"})) == "198.51.100.9"
    assert webhook_security.get_remote_ip(_request(peer="10.0.0.1", headers={"X-Real-IP": "bogus"})) == "10.0.0.1"
    assert webhook_security.get_remote_ip(_request(peer="10.0.0.1")) == "10.0.0.1"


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
