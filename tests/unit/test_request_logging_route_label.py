"""/metrics 的 path 标签只能是路由模板或固定占位，不能是带 secret 的原始路径。"""

from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from bootstrap import request_logging
from core.metrics import Metrics

_SECRET = "Zq9-tg-path-secret-7f3a"
_RAW = "rawSegment7c1e"


@pytest.fixture
def fresh_metrics(monkeypatch: pytest.MonkeyPatch) -> Metrics:
    m = Metrics()
    monkeypatch.setattr(request_logging, "metrics", m)
    return m


def _build_client() -> TestClient:
    app = FastAPI()

    @app.post("/tg/webhook/{secret}")
    async def _tg(secret: str) -> dict:
        if secret != _SECRET:
            raise HTTPException(status_code=404, detail="Not found")
        return {"ok": True}

    @app.get("/boom/{item}")
    async def _boom(item: str) -> dict:
        raise RuntimeError(f"boom {item}")

    forward = FastAPI()

    @forward.get("/api/v1/subscribe/user/{user_id}")
    async def _sub(user_id: str) -> dict:
        return {"user": user_id}

    app.mount("/forward", forward)
    request_logging.add_request_logging_middleware(app=app)
    return TestClient(app, raise_server_exceptions=False)


def _counter_keys(m: Metrics) -> list[str]:
    return [key for key in m.snapshot()["counters"] if key.startswith("http_requests")]


def test_tg_webhook_secret_never_reaches_metrics_labels(fresh_metrics: Metrics) -> None:
    client = _build_client()

    assert client.post(f"/tg/webhook/{_SECRET}").status_code == 200
    assert client.post(f"/tg/webhook/{_RAW}").status_code == 404
    assert client.get(f"/tg/webhook/{_SECRET}").status_code == 405

    exported = fresh_metrics.export_prometheus()
    assert _SECRET not in exported
    assert _RAW not in exported
    keys = _counter_keys(fresh_metrics)
    assert 'http_requests{method="POST",path="/tg/webhook/{secret}",status="200"}' in keys
    assert 'http_requests{method="POST",path="/tg/webhook/{secret}",status="404"}' in keys
    assert 'http_requests{method="GET",path="/tg/webhook/{secret}",status="405"}' in keys


def test_unmatched_path_uses_fixed_placeholder(fresh_metrics: Metrics) -> None:
    client = _build_client()

    assert client.post(f"/tg/webhookx/{_SECRET}").status_code == 404
    assert client.get(f"/nope/{_RAW}/").status_code == 404

    exported = fresh_metrics.export_prometheus()
    assert _SECRET not in exported
    assert _RAW not in exported
    keys = _counter_keys(fresh_metrics)
    assert 'http_requests{method="POST",path="<unmatched>",status="404"}' in keys
    assert 'http_requests{method="GET",path="<unmatched>",status="404"}' in keys


def test_crash_label_uses_route_template(fresh_metrics: Metrics) -> None:
    client = _build_client()

    assert client.get(f"/boom/{_RAW}").status_code == 500

    assert _RAW not in fresh_metrics.export_prometheus()
    assert 'http_requests{method="GET",path="/boom/{item}",status="500"}' in _counter_keys(fresh_metrics)


def test_mounted_app_label_keeps_mount_prefix(fresh_metrics: Metrics) -> None:
    client = _build_client()

    assert client.get(f"/forward/api/v1/subscribe/user/{_RAW}").status_code == 200
    assert client.get(f"/forward/{_RAW}").status_code == 404

    assert _RAW not in fresh_metrics.export_prometheus()
    keys = _counter_keys(fresh_metrics)
    assert 'http_requests{method="GET",path="/forward/api/v1/subscribe/user/{user_id}",status="200"}' in keys
    assert 'http_requests{method="GET",path="/forward/*",status="404"}' in keys
