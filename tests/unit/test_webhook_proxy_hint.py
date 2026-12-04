"""反向代理没配可信时的提示：私网/本机来源带了代理头，但代理头没被采信。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest
from starlette.datastructures import Headers

from core import webhook_security
from core.runtime_env import get_env_path
from core.storage import load_env_file, update_env_file
from services.admin_config.field_registry import build_env_key_mapping
from services.admin_config.hdhive_accounts import merge_hdhive_accounts
from services.admin_config.schema import build_default_async_projection_overrides
from services.admin_config.usecases import AdminConfigUsecase
from settings.runtime import get_settings

PROXY = "172.18.0.1"
XFF = {"X-Forwarded-For": "203.0.113.8"}


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    handler = _Capture()
    base = logging.getLogger(name)
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield handler.records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


def _request(peer: object, headers: dict[str, str] | None = None) -> SimpleNamespace:
    # 真实请求头是 Starlette 的 Headers：大小写不敏感，重复的 X-Forwarded-For 要用 getlist 读全（#306）
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers=Headers(headers or {}))


def _settings(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {"WEBHOOK_TRUST_PROXY_HEADERS": False, "WEBHOOK_TRUSTED_PROXY_IPS": []}
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture
def current(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    holder = SimpleNamespace(value=_settings())
    monkeypatch.setattr(webhook_security, "get_settings", lambda: holder.value)
    return holder


def _hint(current: SimpleNamespace):
    return webhook_security.get_proxy_header_hint(current.value)


def _usecase() -> AdminConfigUsecase:
    return AdminConfigUsecase(
        settings_provider=get_settings,
        env_loader=lambda: load_env_file(get_env_path()),
        env_updater=lambda changes, verify: update_env_file(changes, verify=verify),
        config_key_mapping=build_env_key_mapping(),
        hdhive_merger=merge_hdhive_accounts,
        async_config_projection_overrides=build_default_async_projection_overrides(),
        env_path=get_env_path(),
    )


def _hint_warnings(records: list[logging.LogRecord]) -> list[logging.LogRecord]:
    return [r for r in records if r.levelno == logging.WARNING and "可信代理" in r.getMessage()]


def test_trust_disabled_private_peer_with_proxy_header_is_recorded_and_warned_once(current: SimpleNamespace) -> None:
    with _capture("core.webhook_security") as records:
        assert [webhook_security.get_remote_ip(_request(PROXY, XFF)) for _ in range(3)] == [PROXY] * 3

    hint = _hint(current)
    assert hint is not None
    assert set(hint) == {"peer", "header", "seen_at", "reason"}
    assert (hint["peer"], hint["header"], hint["reason"]) == (PROXY, "X-Forwarded-For", "trust_disabled")
    seen_at = datetime.fromisoformat(hint["seen_at"])
    assert seen_at.tzinfo is not None
    assert seen_at.microsecond == 0
    assert hint["seen_at"] == seen_at.isoformat(timespec="seconds")
    warnings = _hint_warnings(records)
    assert len(warnings) == 1
    assert PROXY in warnings[0].getMessage()
    assert "建议" in warnings[0].getMessage()


@pytest.mark.parametrize(
    "trusted",
    [[], ["10.0.0.1/32"]],
    ids=["empty_allowlist", "peer_not_in_allowlist"],
)
def test_trust_enabled_but_peer_not_trusted(current: SimpleNamespace, trusted: list[str]) -> None:
    current.value = _settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=trusted)

    assert webhook_security.get_remote_ip(_request(PROXY, XFF)) == PROXY

    assert _hint(current)["reason"] == "peer_not_trusted"


@pytest.mark.parametrize(
    "header,value",
    [("X-Forwarded-For", "203.0.113.8"), ("X-Real-IP", "203.0.113.8"), ("Forwarded", "for=203.0.113.8;proto=https")],
)
def test_each_proxy_header_is_detected(current: SimpleNamespace, header: str, value: str) -> None:
    webhook_security.get_remote_ip(_request(PROXY, {header: value}))

    assert _hint(current)["header"] == header


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1", "10.1.2.3", "192.168.1.20", "::ffff:127.0.0.1", "fd00::5"])
def test_private_and_loopback_peers_count(current: SimpleNamespace, peer: str) -> None:
    webhook_security.get_remote_ip(_request(peer, XFF))

    assert _hint(current)["peer"] == peer


@pytest.mark.parametrize(
    "peer,headers",
    [
        ("8.8.8.8", XFF),
        ("2001:4860:4860::8888", XFF),
        (PROXY, {}),
        ("testclient", XFF),
        ("unknown", XFF),
    ],
    ids=["public_ipv4", "public_ipv6", "no_proxy_header", "testclient", "unknown"],
)
def test_no_hint_without_a_private_peer_sending_proxy_headers(current: SimpleNamespace, peer: str, headers: dict[str, str]) -> None:
    with _capture("core.webhook_security") as records:
        webhook_security.get_remote_ip(_request(peer, headers))

    assert _hint(current) is None
    assert _hint_warnings(records) == []


def test_trusted_proxy_records_nothing(current: SimpleNamespace) -> None:
    current.value = _settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=[f"{PROXY}/32"])

    assert webhook_security.get_remote_ip(_request(PROXY, XFF)) == "203.0.113.8"

    assert _hint(current) is None


def test_latest_observation_wins(current: SimpleNamespace) -> None:
    webhook_security.get_remote_ip(_request(PROXY, XFF))
    webhook_security.get_remote_ip(_request("127.0.0.1", {"X-Real-IP": "203.0.113.9"}))

    hint = _hint(current)
    assert (hint["peer"], hint["header"]) == ("127.0.0.1", "X-Real-IP")


def test_hint_follows_the_current_settings(current: SimpleNamespace) -> None:
    webhook_security.get_remote_ip(_request(PROXY, XFF))

    assert webhook_security.get_proxy_header_hint(_settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=["172.18.0.0/16"])) is None
    still_wrong = webhook_security.get_proxy_header_hint(_settings(WEBHOOK_TRUST_PROXY_HEADERS=True, WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"]))
    assert still_wrong["reason"] == "peer_not_trusted"


def test_each_new_proxy_is_warned_once(current: SimpleNamespace) -> None:
    with _capture("core.webhook_security") as records:
        for peer in (PROXY, PROXY, "10.0.0.9", "10.0.0.9"):
            webhook_security.get_remote_ip(_request(peer, XFF))

    assert len(_hint_warnings(records)) == 2


@pytest.mark.asyncio
async def test_config_get_exposes_the_hint_as_a_read_only_projection() -> None:
    assert (await _usecase().build_unified_config())["config"]["settings"]["webhook_proxy_hint"] is None

    webhook_security.get_remote_ip(_request(PROXY, XFF))
    hint = (await _usecase().build_unified_config())["config"]["settings"]["webhook_proxy_hint"]

    assert (hint["peer"], hint["header"], hint["reason"]) == (PROXY, "X-Forwarded-For", "trust_disabled")


@pytest.mark.asyncio
async def test_hint_cannot_be_saved_or_exported() -> None:
    webhook_security.get_remote_ip(_request(PROXY, XFF))
    before = dict(load_env_file(get_env_path()) or {})

    result = await _usecase().save_unified_config({"settings": {"webhook_proxy_hint": None}}, app=None, user="admin")
    exported = await _usecase().export_config(include_secrets=False)

    assert result["ok"] is False
    assert "webhook_proxy_hint" in result["detail"]
    assert dict(load_env_file(get_env_path()) or {}) == before
    assert "webhook_proxy_hint" not in exported["config"]["settings"]


def test_webhook_self_check_adds_one_issue_line_for_the_hint() -> None:
    from admin import routes_config

    before = asyncio.run(routes_config.config_test_webhook(user="admin"))["issues"]
    webhook_security.get_remote_ip(_request(PROXY, XFF))
    after = asyncio.run(routes_config.config_test_webhook(user="admin"))["issues"]

    added = [issue for issue in after if issue not in before]
    assert len(added) == 1
    assert PROXY in added[0]
    assert "X-Forwarded-For" in added[0]
    assert "可信代理" in added[0]
    # 只是推测：要先确认它是自己的反向代理，不能说成确定在代理后面
    assert "推测" in added[0] and "确认" in added[0]
