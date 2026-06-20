from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.responses import JSONResponse

import services.dedup as dedup_module
from services.dedup.api.config import get_config, get_integration_status, update_config
from services.dedup.models import DedupConfig
from services.dedup.models.monitor import MonitorConfig
from services.dedup.stores.config_store import ConfigStore, ConfigValidationError


class _Request:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

    async def json(self) -> dict[str, Any]:
        return dict(self._body)


@pytest.mark.asyncio
async def test_get_config_returns_stable_config_load_failed_when_store_read_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        async def get_config(self) -> DedupConfig:
            raise OSError("bad config")

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await get_config(_Request({}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.config.config_load_failed"


@pytest.mark.asyncio
async def test_get_integration_status_returns_stable_error_when_config_provider_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class Bootstrap:
        @staticmethod
        def get_config_provider() -> Any:
            raise RuntimeError("settings provider unavailable")

    monkeypatch.setattr("services.dedup.api.config._bootstrap_module", lambda: Bootstrap)

    response = await get_integration_status(_Request({}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.config.status_failed"


@pytest.mark.asyncio
async def test_update_config_rejects_adult_dirs_when_not_list(monkeypatch: pytest.MonkeyPatch) -> None:
    saved: list[Any] = []

    class Store:
        async def get_config(self) -> DedupConfig:
            return DedupConfig()

        async def save_config(self, config: Any) -> None:
            saved.append(config)

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(_Request({"adult_dirs": "/AV"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert saved == []


@pytest.mark.asyncio
async def test_update_config_returns_stable_config_load_failed_when_existing_config_read_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def get_config(self) -> DedupConfig:
            raise OSError("bad config")

        async def save_config(self, config: DedupConfig) -> None:  # noqa: ARG002
            raise AssertionError("save_config must not be called when existing config cannot be read")

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(_Request({"adult_dirs": ["/patched"]}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.config.config_load_failed"


@pytest.mark.asyncio
async def test_update_config_rejects_non_string_clean_target_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    saved: list[DedupConfig] = []

    class Store:
        async def get_config(self) -> DedupConfig:
            return DedupConfig()

        async def save_config(self, config: DedupConfig) -> None:
            saved.append(config)

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(_Request({"clean_target_dir": ["/tmp"]}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["error"]["code"] == "dedup.config.invalid_clean_target_dir"
    assert saved == []


@pytest.mark.asyncio
async def test_update_config_rejects_non_numeric_clean_target_dir_when_move_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dedup_module, "get_config_store", lambda: ConfigStore())

    response = await update_config(_Request({"clean_mode": "move", "clean_target_dir": "/待清理"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["error"]["code"] == "dedup.config.invalid_config"
    assert "clean_target_dir" in payload["error"]["message"]


@pytest.mark.asyncio
async def test_update_config_preserves_existing_fields_when_body_omits_them(monkeypatch: pytest.MonkeyPatch) -> None:
    existing = DedupConfig(
        adult_dirs=["/custom"],
        clean_mode="trash",
        clean_target_dir="/trash-target",
        monitor_config=MonitorConfig(enabled=True, strategy="merge", score_threshold=0.91),
    )
    saved: list[DedupConfig] = []

    class Store:
        async def get_config(self) -> DedupConfig:
            return existing

        async def save_config(self, config: DedupConfig) -> None:
            saved.append(config)

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(_Request({"adult_dirs": ["/patched"]}), user="admin")

    assert response["success"] is True
    assert len(saved) == 1
    assert saved[0].adult_dirs == ["/patched"]
    assert saved[0].clean_mode == "trash"
    assert saved[0].clean_target_dir == "/trash-target"
    assert saved[0].monitor_config.enabled is True
    assert saved[0].monitor_config.strategy == "merge"
    assert saved[0].monitor_config.score_threshold == 0.91


@pytest.mark.asyncio
async def test_update_config_maps_validation_errors_to_bad_request(monkeypatch: pytest.MonkeyPatch) -> None:
    class Store:
        async def get_config(self) -> DedupConfig:
            return DedupConfig()

        async def save_config(self, config: DedupConfig) -> None:  # noqa: ARG002
            raise ConfigValidationError("无效的清理模式: oops")

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(_Request({"clean_mode": "oops"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_update_config_returns_stable_persist_failed_when_save_config_raises_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Store:
        async def get_config(self) -> DedupConfig:
            return DedupConfig()

        async def save_config(self, config: DedupConfig) -> None:  # noqa: ARG002
            raise OSError("disk full")

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(_Request({"adult_dirs": ["/patched"]}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.config.persist_failed"


@pytest.mark.asyncio
async def test_update_config_rejects_non_integer_scoring_weight(monkeypatch: pytest.MonkeyPatch) -> None:
    saved: list[DedupConfig] = []

    class Store:
        async def get_config(self) -> DedupConfig:
            return DedupConfig()

        async def save_config(self, config: DedupConfig) -> None:
            saved.append(config)

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(
        _Request({"scoring_config": {"normal_weights": {"resolution": "30"}}}),
        user="admin",
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert saved == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"scoring_config": []},
        {"scoring_config": {"normal_weights": []}},
        {"scoring_config": {"adult_weights": "oops"}},
    ],
)
async def test_update_config_rejects_non_object_scoring_groups(
    monkeypatch: pytest.MonkeyPatch,
    body: dict[str, Any],
) -> None:
    saved: list[DedupConfig] = []

    class Store:
        async def get_config(self) -> DedupConfig:
            return DedupConfig()

        async def save_config(self, config: DedupConfig) -> None:
            saved.append(config)

    monkeypatch.setattr(dedup_module, "get_config_store", lambda: Store())

    response = await update_config(_Request(body), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    assert saved == []
