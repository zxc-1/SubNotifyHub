"""Forward 没配 Token 时默认拒绝：只有显式打开 FORWARD_BRIDGE_ALLOW_NO_TOKEN 才放行匿名请求。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from core.logging import bizlog
from forward_bridge import config as forward_config
from services.admin_config.field_registry import FIELD_REGISTRY
from services.forward.usecases import ForwardUsecase


def _request(path: str = "/forward/api/v1/subscribe/user/u") -> Request:
    return Request({"type": "http", "method": "GET", "path": path, "headers": [], "query_string": b"", "client": ("203.0.113.9", 1)})


def _settings(**overrides: object) -> SimpleNamespace:
    return SimpleNamespace(**{"FORWARD_BRIDGE_TOKEN": "", **overrides})


@contextlib.contextmanager
def _records(name: str):
    records: list[logging.LogRecord] = []

    class _Handler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Handler(level=logging.DEBUG)
    logger = logging.getLogger(name)
    old_level, old_propagate = logger.level, logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
        logger.propagate = old_propagate


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_unset_allow_flag_means_deny(monkeypatch: pytest.MonkeyPatch, raw: object) -> None:
    settings = _settings() if raw is None else _settings(FORWARD_BRIDGE_ALLOW_NO_TOKEN=raw)
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: settings)

    assert forward_config.get_forward_allow_no_token() is False


@pytest.mark.parametrize("raw", ["1", "true", " Yes ", "ON", True])
def test_explicit_allow_flag_still_allows_anonymous(monkeypatch: pytest.MonkeyPatch, raw: object) -> None:
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: _settings(FORWARD_BRIDGE_ALLOW_NO_TOKEN=raw))

    assert forward_config.get_forward_allow_no_token() is True
    asyncio.run(forward_config.verify_forward_token(_request(), None))


@pytest.mark.parametrize("raw", ["0", "false", "maybe", False])
def test_explicit_or_unknown_deny_values_deny(monkeypatch: pytest.MonkeyPatch, raw: object) -> None:
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: _settings(FORWARD_BRIDGE_ALLOW_NO_TOKEN=raw))

    assert forward_config.get_forward_allow_no_token() is False


def test_request_without_token_is_rejected_when_nothing_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: _settings())

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(forward_config.verify_forward_token(_request(), None))

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "forward token not configured and no-token access is disabled"


def test_not_configured_rejection_is_logged_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # Forward 客户端会持续轮询；每个请求都记一条会刷屏，进程内只记一次。
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: _settings())
    monkeypatch.setattr(bizlog, "_WARN_ONCE_KEYS", set())

    with _records("forward_bridge") as records:
        for path in ("/forward/a", "/forward/b", "/forward/c"):
            with pytest.raises(HTTPException):
                asyncio.run(forward_config.verify_forward_token(_request(path), None))

    noisy = [r for r in records if r.levelno >= logging.WARNING]
    assert len(noisy) == 1
    message = noisy[0].getMessage()
    assert "FORWARD_BRIDGE_TOKEN" in message
    assert "建议" in message


def test_configured_token_still_required_even_when_anonymous_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: _settings(FORWARD_BRIDGE_TOKEN="fw-secret", FORWARD_BRIDGE_ALLOW_NO_TOKEN="1"))

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(forward_config.verify_forward_token(_request(), None))
    assert exc_info.value.status_code == 401
    asyncio.run(forward_config.verify_forward_token(_request(), "fw-secret"))


def test_admin_projection_defaults_to_deny(monkeypatch: pytest.MonkeyPatch) -> None:
    assert FIELD_REGISTRY["forward"]["allow_no_token"].default is False

    settings = SimpleNamespace(
        FORWARD_BRIDGE_ENABLED=True,
        FORWARD_BRIDGE_TOKEN="",
        MEDIAHELP_BASE="http://mediahelp.local",
        MEDIAHELP_LOGIN_PASSWORD="",
    )
    monkeypatch.setattr("services.forward.usecases.get_settings", lambda: settings)

    assert ForwardUsecase().get_config().allow_no_token is False
