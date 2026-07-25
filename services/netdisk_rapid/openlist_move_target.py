from __future__ import annotations

import posixpath
from collections.abc import Callable
from typing import Any

from core.exceptions.base import ConfigurationError
from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError


class Pan115CidPathGateway:
    def __init__(self, sdk_client: object | None = None, *, sdk_client_factory: Callable[[], object] | None = None) -> None:
        self._sdk_client = sdk_client
        self._sdk_client_factory = sdk_client_factory

    async def get_directory_path(self, cid: str) -> str:
        normalized_cid = _normalized_cid(cid)
        if normalized_cid == "0":
            return "/"
        try:
            from p115client.tool.attr import get_path

            sdk_client = self._sdk_client
            if sdk_client is None:
                if self._sdk_client_factory is None:
                    raise ValueError("115 SDK client is not configured")
                sdk_client = self._sdk_client_factory()
                self._sdk_client = sdk_client
            value = await maybe_await(
                get_path(
                    sdk_client,
                    normalized_cid,
                    ensure_file=False,
                    refresh=True,
                    escape=False,
                    async_=True,
                )
            )
        except NetdiskRapidError:
            raise
        except (ConfigurationError, ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "115 target directory lookup failed") from exc
        return _normalized_absolute_path(value, allow_root=True)


class OpenListMoveTargetResolver:
    def __init__(self, *, openlist_api: Any, cid_gateway: Any) -> None:
        self._openlist_api = openlist_api
        self._cid_gateway = cid_gateway

    async def resolve(self, target_cid: str) -> str:
        cid = _normalized_cid(target_cid)
        storages = await maybe_await(self._openlist_api.list_storages())
        candidates = [storage for storage in storages if storage.driver == "115 Open" and storage.status == "work"]
        if not candidates:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_NOT_CONFIGURED", "OpenList 115 target is not configured")
        if len(candidates) != 1:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_AMBIGUOUS", "multiple OpenList 115 targets are active")
        mount_path = _normalized_absolute_path(candidates[0].mount_path, allow_root=False)
        relative_path = await maybe_await(self._cid_gateway.get_directory_path(cid))
        relative_path = _normalized_absolute_path(relative_path, allow_root=True)
        if relative_path == "/":
            destination = mount_path
        else:
            destination = posixpath.join(mount_path, relative_path.lstrip("/"))
        if destination != mount_path and not destination.startswith(f"{mount_path}/"):
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 target escapes its mount")
        try:
            item = await maybe_await(self._openlist_api.get_path_item(destination))
        except NetdiskRapidError as exc:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 target does not exist") from exc
        if not isinstance(item, dict) or item.get("is_dir") is not True:
            raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 target is not a directory")
        return destination


def _normalized_cid(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, str):
        raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "115 target cid is invalid")
    cid = value.strip()
    if not cid or not cid.isdecimal():
        raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "115 target cid is invalid")
    return str(int(cid))


def _normalized_absolute_path(value: object, *, allow_root: bool) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or not value.startswith("/"):
        raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 target path is invalid")
    if value == "/":
        if allow_root:
            return value
        raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 mount cannot be root")
    if value.endswith("/"):
        raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 target path is invalid")
    segments = value.split("/")[1:]
    if any(segment in {"", ".", ".."} for segment in segments) or posixpath.normpath(value) != value:
        raise NetdiskRapidError("OPENLIST_MOVE_TARGET_INVALID", "OpenList 115 target path is invalid")
    return value
