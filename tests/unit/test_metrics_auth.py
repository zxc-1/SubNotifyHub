"""/metrics* 需要 METRICS_TOKEN：没配置时一律 403，配置后要 Authorization: Bearer <token>。"""

from __future__ import annotations

import contextlib
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import scripts.runtime_baseline as runtime_baseline
from api import metrics as metrics_api
from core.logging import bizlog
from settings.runtime import reload_settings

_PATHS = ["/metrics", "/metrics/exceptions", "/metrics/exceptions/counts", "/metrics/db-pools"]
_TOKEN = "unit-metrics-token"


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


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(metrics_api.router)
    return TestClient(app, raise_server_exceptions=False)


def _set_token(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv("METRICS_TOKEN", raising=False)
    else:
        monkeypatch.setenv("METRICS_TOKEN", value)
    reload_settings()


@pytest.mark.parametrize("path", _PATHS)
@pytest.mark.parametrize("value", [None, "", "   "])
def test_unconfigured_token_denies_every_metrics_route(monkeypatch: pytest.MonkeyPatch, path: str, value: str | None) -> None:
    _set_token(monkeypatch, value)

    response = _client().get(path, headers={"Authorization": "Bearer anything"})

    assert response.status_code == 403
    assert "# TYPE" not in response.text


@pytest.mark.parametrize("path", _PATHS)
@pytest.mark.parametrize("authorization", [None, "", "Bearer", "Bearer wrong-token", f"Basic {_TOKEN}", _TOKEN])
def test_configured_token_requires_matching_bearer(monkeypatch: pytest.MonkeyPatch, path: str, authorization: str | None) -> None:
    _set_token(monkeypatch, _TOKEN)
    headers = {} if authorization is None else {"Authorization": authorization}

    response = _client().get(path, headers=headers)

    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"
    assert "# TYPE" not in response.text


@pytest.mark.parametrize("path", _PATHS)
def test_matching_bearer_is_served(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    _set_token(monkeypatch, _TOKEN)

    response = _client().get(path, headers={"Authorization": f"bearer  {_TOKEN} "})

    assert response.status_code == 200


def test_prometheus_text_format_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_token(monkeypatch, _TOKEN)

    response = _client().get("/metrics", headers={"Authorization": f"Bearer {_TOKEN}"})

    assert response.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"


def test_unconfigured_rejection_is_logged_once_with_next_step(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bizlog, "_WARN_ONCE_KEYS", set())
    _set_token(monkeypatch, None)
    client = _client()

    with _capture("api.metrics") as records:
        for _ in range(3):
            assert client.get("/metrics").status_code == 403

    warnings = [r for r in records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "METRICS_TOKEN" in warnings[0].getMessage()
    assert "建议" in warnings[0].getMessage()


def test_auth_does_not_change_the_openapi_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_token(monkeypatch, _TOKEN)

    schema = _client().get("/openapi.json").json()

    for path in _PATHS:
        operation = schema["paths"][path]["get"]
        assert "parameters" not in operation
        assert "security" not in operation


@pytest.mark.parametrize(
    "item,reachable",
    [
        ({"status_code": 200}, True),
        ({"status_code": 401}, True),
        ({"status_code": 403}, True),
        ({"status_code": 404}, False),
        ({"status_code": 503}, False),
        ({"status_code": None}, False),
        (None, False),
    ],
)
def test_runtime_baseline_counts_auth_rejection_as_reachable(item: dict | None, reachable: bool) -> None:
    snapshot = {} if item is None else {"/metrics": item}

    assert runtime_baseline._metrics_reachable(snapshot) is reachable
