from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.responses import JSONResponse

import services.dedup as dedup_module
from services.dedup.api.monitor import batch_process_monitor_logs, update_monitor_config
from services.dedup.models import MonitorConfig


class _Request:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

    async def json(self) -> dict[str, Any]:
        return dict(self._body)


@pytest.mark.asyncio
async def test_update_monitor_config_parses_string_false_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, MonitorConfig] = {}

    class Monitor:
        async def update_config(self, config: MonitorConfig) -> None:
            captured["config"] = config

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: Monitor())

    response = await update_monitor_config(
        _Request(
            {
                "enabled": "false",
                "strategy": "notify",
                "score_threshold": 0.8,
            }
        ),
        user="admin",
    )

    config = captured["config"]
    assert response["success"] is True
    assert config.enabled is False
    assert response["data"]["enabled"] is False


@pytest.mark.asyncio
async def test_update_monitor_config_rejects_invalid_enabled_string(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[MonitorConfig] = []

    class Monitor:
        async def update_config(self, config: MonitorConfig) -> None:
            calls.append(config)

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: Monitor())

    response = await update_monitor_config(
        _Request(
            {
                "enabled": "maybe",
                "strategy": "notify",
                "score_threshold": 0.8,
            }
        ),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.invalid_enabled"
    assert calls == []


@pytest.mark.asyncio
async def test_monitor_config_rejects_invalid_strategy_with_400(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[MonitorConfig] = []

    class Monitor:
        async def update_config(self, config: MonitorConfig) -> None:
            calls.append(config)

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: Monitor())

    response = await update_monitor_config(
        _Request(
            {
                "enabled": True,
                "strategy": "invalid",
                "score_threshold": 0.8,
            }
        ),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.invalid_strategy"
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("score_threshold", ["0.8", [], -0.1, 1.5])
async def test_monitor_config_rejects_invalid_score_threshold_with_400(
    monkeypatch: pytest.MonkeyPatch,
    score_threshold: Any,
) -> None:
    calls: list[MonitorConfig] = []

    class Monitor:
        async def update_config(self, config: MonitorConfig) -> None:
            calls.append(config)

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: Monitor())

    response = await update_monitor_config(
        _Request(
            {
                "enabled": True,
                "strategy": "notify",
                "score_threshold": score_threshold,
            }
        ),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.invalid_score_threshold"
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("log_ids", ["log-1", ["log-1", 123]])
async def test_batch_process_monitor_logs_rejects_non_list_string_log_ids_with_400(
    monkeypatch: pytest.MonkeyPatch,
    log_ids: Any,
) -> None:
    calls: list[Any] = []

    class Result:
        success_count = 0
        failed_count = 0
        results: list[Any] = []

    class Monitor:
        async def batch_process_logs(self, log_ids: Any, action: str) -> Result:
            calls.append((log_ids, action))
            return Result()

    monkeypatch.setattr(dedup_module, "get_ingest_monitor", lambda: Monitor())

    response = await batch_process_monitor_logs(
        _Request({"log_ids": log_ids, "action": "merge"}),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.monitor.invalid_request"
    assert calls == []
