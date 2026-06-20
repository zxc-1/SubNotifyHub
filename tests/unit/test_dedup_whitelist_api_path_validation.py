from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.responses import JSONResponse

import services.dedup as dedup_module
from services.dedup.api.whitelist import add_directory_to_whitelist, add_file_to_whitelist, get_whitelist, remove_from_whitelist


class _Request:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

    async def json(self) -> dict[str, Any]:
        return dict(self._body)


def _assert_bad_request(response: Any) -> None:
    assert isinstance(response, JSONResponse)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_whitelist_rejects_blank_and_root_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    class Manager:
        async def add_file(self, file_id: str, path: str, reason: str = "") -> Any:  # noqa: ARG002
            calls.append(("file", path))
            return SimpleNamespace(item_id="item-file", item_type="file", path=path, added_at="2026-06-09T00:00:00+00:00")

        async def add_directory(self, path: str, reason: str = "") -> Any:  # noqa: ARG002
            calls.append(("directory", path))
            return SimpleNamespace(item_id="item-dir", item_type="directory", path=path, added_at="2026-06-09T00:00:00+00:00")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    _assert_bad_request(await add_file_to_whitelist(_Request({"path": "   "}), user="admin"))
    _assert_bad_request(await add_directory_to_whitelist(_Request({"path": "   "}), user="admin"))
    _assert_bad_request(await add_directory_to_whitelist(_Request({"path": "/"}), user="admin"))
    _assert_bad_request(await add_directory_to_whitelist(_Request({"path": "///"}), user="admin"))

    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [123, ["/media"]])
async def test_whitelist_rejects_non_string_paths(monkeypatch: pytest.MonkeyPatch, path: Any) -> None:
    calls: list[tuple[str, str]] = []

    class Manager:
        async def add_file(self, file_id: str, path: str, reason: str = "") -> Any:  # noqa: ARG002
            calls.append(("file", path))
            return SimpleNamespace(item_id="item-file", item_type="file", path=path, added_at="2026-06-09T00:00:00+00:00")

        async def add_directory(self, path: str, reason: str = "") -> Any:  # noqa: ARG002
            calls.append(("directory", path))
            return SimpleNamespace(item_id="item-dir", item_type="directory", path=path, added_at="2026-06-09T00:00:00+00:00")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    file_response = await add_file_to_whitelist(_Request({"file_id": "f1", "path": path}), user="admin")
    directory_response = await add_directory_to_whitelist(_Request({"path": path}), user="admin")

    _assert_bad_request(file_response)
    _assert_bad_request(directory_response)
    assert calls == []


@pytest.mark.asyncio
async def test_whitelist_file_add_maps_persistence_failure_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Manager:
        async def add_file(self, file_id: str, path: str, reason: str = "") -> Any:  # noqa: ARG002
            raise OSError("disk full")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await add_file_to_whitelist(_Request({"file_id": "f1", "path": "/media/a.mkv"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.whitelist.persist_failed"


@pytest.mark.asyncio
async def test_whitelist_get_maps_persistence_failure_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Manager:
        async def list_all(self) -> Any:
            raise OSError("disk full")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await get_whitelist(_Request({}), page=1, page_size=20, user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.whitelist.persist_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/", "/media/"])
async def test_whitelist_file_rejects_root_and_directory_like_paths(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    calls: list[str] = []

    class Manager:
        async def add_file(self, file_id: str, path: str, reason: str = "") -> Any:  # noqa: ARG002
            calls.append(path)
            return SimpleNamespace(item_id="item-file", item_type="file", path=path, added_at="2026-06-09T00:00:00+00:00")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await add_file_to_whitelist(_Request({"file_id": "f1", "path": path}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.whitelist.invalid_path"
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["media/a.mkv", "./media/a.mkv", "../media/a.mkv", "/media/../a.mkv"])
async def test_whitelist_file_rejects_relative_or_parent_paths(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    calls: list[str] = []

    class Manager:
        async def add_file(self, file_id: str, path: str, reason: str = "") -> Any:  # noqa: ARG002
            calls.append(path)
            return SimpleNamespace(item_id="item-file", item_type="file", path=path, added_at="2026-06-09T00:00:00+00:00")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await add_file_to_whitelist(_Request({"file_id": "f1", "path": path}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.whitelist.invalid_path"
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["media", "./media", "../media"])
async def test_whitelist_directory_rejects_relative_or_parent_paths(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    calls: list[str] = []

    class Manager:
        async def add_directory(self, path: str, reason: str = "") -> Any:  # noqa: ARG002
            calls.append(path)
            return SimpleNamespace(item_id="item-dir", item_type="directory", path=path, added_at="2026-06-09T00:00:00+00:00")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await add_directory_to_whitelist(_Request({"path": path}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.whitelist.invalid_path"
    assert calls == []


@pytest.mark.asyncio
async def test_whitelist_directory_add_maps_persistence_failure_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Manager:
        async def add_directory(self, path: str, reason: str = "") -> Any:  # noqa: ARG002
            raise OSError("disk full")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await add_directory_to_whitelist(_Request({"path": "/media/"}), user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.whitelist.persist_failed"


@pytest.mark.asyncio
async def test_whitelist_remove_maps_persistence_failure_to_stable_response(monkeypatch: pytest.MonkeyPatch) -> None:
    class Manager:
        async def remove(self, item_id: str) -> bool:  # noqa: ARG002
            raise OSError("disk full")

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await remove_from_whitelist(_Request({}), item_id="item-1", user="admin")

    assert isinstance(response, JSONResponse)
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.whitelist.persist_failed"


@pytest.mark.asyncio
async def test_whitelist_remove_missing_item_is_idempotent_success(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Manager:
        async def remove(self, item_id: str) -> bool:
            calls.append(item_id)
            return False

    monkeypatch.setattr(dedup_module, "get_whitelist_manager", lambda: Manager())

    response = await remove_from_whitelist(_Request({}), item_id="missing-item", user="admin")

    assert not isinstance(response, JSONResponse)
    assert response["success"] is True
    assert response["data"]["item_id"] == "missing-item"
    assert response["data"]["removed"] is False
    assert calls == ["missing-item"]
