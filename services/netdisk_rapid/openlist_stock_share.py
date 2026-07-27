from __future__ import annotations

import hashlib
import json
import posixpath
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, TemporaryResourceRecord


class StockOpenListApi(Protocol):
    async def create_storage(self, *, mount_path: str, driver: str, addition: str, remark: str, web_proxy: bool = False) -> int: ...

    async def delete_storage(self, storage_id: int) -> None: ...

    async def list_path(self, path: str, *, page: int, per_page: int, refresh: bool = False) -> object: ...

    async def get_path_item(self, path: str) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class StockShareDriverSpec:
    provider: str
    driver: str
    mount_label: str
    display_name: str


_STOCK_SHARE_DRIVERS = (
    StockShareDriverSpec("baidu_share", "BaiduShare2", "Baidu", "百度"),
    StockShareDriverSpec("123_share", "123PanShare", "123", "123云盘"),
    StockShareDriverSpec("189_share", "189Share", "189", "天翼云盘"),
    StockShareDriverSpec("thunder_share", "ThunderShare", "Thunder", "迅雷"),
    StockShareDriverSpec("pikpak_share", "PikPakShare", "PikPak", "PikPak"),
    # 阿里：源用 AliyundriveShare 分享驱动，但挂载需注入 AliyundriveOpen 账号的 refresh_token（账号型判定）。
    StockShareDriverSpec("aliyun_share", "AliyundriveShare", "阿里云盘", "阿里云盘"),
    StockShareDriverSpec("guangya_share", "GuangYaPanShare", "GuangYa", "光鸭网盘"),
)
_BY_PROVIDER = {item.provider: item for item in _STOCK_SHARE_DRIVERS}


def stock_share_driver_specs() -> tuple[StockShareDriverSpec, ...]:
    return _STOCK_SHARE_DRIVERS


class StockOpenListShareStorageGateway:
    def __init__(self, api_client: StockOpenListApi, *, aliyun_credential_gateway: object | None = None) -> None:
        self.api_client = api_client
        # 阿里 refresh_token 从账号存储读取；无凭证网关时阿里源不可用（未配置）。
        self.aliyun_credential_gateway = aliyun_credential_gateway

    async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
        spec = _BY_PROVIDER.get(detected.provider)
        if spec is None:
            raise NetdiskRapidError("OPENLIST_PROVIDER_NOT_CONFIGURED", "OpenList 没有可用的 stock 分享驱动")
        if not isinstance(detected.share_id, str) or not detected.share_id.strip():
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "share id is invalid")
        if detected.password is not None and not isinstance(detected.password, str):
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "share password is invalid")
        share_id = detected.share_id.strip()
        identity_hash = hashlib.sha256(f"{detected.provider}:{share_id}".encode()).hexdigest()[:24]
        mount_path = f"/SubNotifyHub-Rapid-{spec.mount_label}-{identity_hash}"
        addition = await self._addition_for(detected.provider, share_id, detected.password or "")
        storage_id = await self.api_client.create_storage(
            mount_path=mount_path,
            driver=spec.driver,
            addition=addition,
            remark=f"SubNotifyHub Rapid temporary {spec.display_name} source",
            web_proxy=True,
        )
        return TemporaryResourceRecord(
            resource_id=str(storage_id),
            resource_type="openlist_storage",
            provider=detected.provider,
            mount_path=mount_path,
            file_id=str(storage_id),
            source_identity=f"stock-openlist:{detected.provider}:{identity_hash}",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            cleanup_status="pending",
        )

    async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
        mount_path = self._mount_path(temporary)
        queue = [mount_path]
        while queue:
            parent = queue.pop(0)
            entries = sorted(await self._list_directory(parent), key=self._entry_sort_key)
            for entry in entries:
                path = self._entry_path(parent, entry)
                is_dir = entry.get("is_dir")
                if not isinstance(is_dir, bool):
                    raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList share item directory flag is invalid")
                if is_dir:
                    queue.append(path)
                    continue
                item = await self.api_client.get_path_item(path)
                if not isinstance(item, dict):
                    raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList share item response is invalid")
                result = dict(item)
                result["path"] = path
                return result
        raise NetdiskRapidError("OPENLIST_SHARE_NO_FILE", "OpenList 分享中没有可处理文件")

    async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
        storage_id = temporary.file_id or temporary.resource_id
        if not isinstance(storage_id, str) or not storage_id.strip().isdecimal():
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", "OpenList temporary storage id is invalid")
        await self.api_client.delete_storage(int(storage_id.strip()))

    async def _list_directory(self, path: str) -> tuple[dict[str, object], ...]:
        page_number = 1
        result: list[dict[str, object]] = []
        while True:
            page = await self.api_client.list_path(path, page=page_number, per_page=100, refresh=True)
            items = getattr(page, "items", None)
            has_more = getattr(page, "has_more", None)
            if not isinstance(items, tuple) or any(not isinstance(item, dict) for item in items):
                raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList share list response is invalid")
            result.extend(items)
            if has_more is not True:
                return tuple(result)
            page_number += 1

    async def _addition_for(self, provider: str, share_id: str, password: str) -> str:
        if provider == "baidu_share":
            addition = {
                "root_folder_path": "/",
                "surl": share_id,
                "pwd": password,
            }
        elif provider == "123_share":
            addition = {
                "sharekey": share_id,
                "sharepassword": password,
                "root_folder_id": "0",
                "accesstoken": "",
            }
        elif provider in {"189_share", "thunder_share"}:
            addition = {
                "root_folder_id": "",
                "share_id": share_id,
                "share_pwd": password,
            }
        elif provider == "pikpak_share":
            addition = {
                "root_folder_id": "",
                "share_id": share_id,
                "share_pwd": password,
                "platform": "web",
                "device_id": "",
                "use_transcoding_address": False,
            }
        elif provider == "aliyun_share":
            addition = await self._aliyun_addition(share_id, password)
        elif provider == "guangya_share":
            addition = {
                "root_folder_id": "",
                "share_id": share_id,
                "share_pwd": password,
                "device_id": "",
                "page_size": 200,
                "order_by": 0,
                "sort_type": 0,
            }
        else:
            raise NetdiskRapidError("OPENLIST_PROVIDER_NOT_CONFIGURED", "OpenList stock share driver is unavailable")
        return json.dumps(addition, ensure_ascii=False, separators=(",", ":"))

    async def _aliyun_addition(self, share_id: str, password: str) -> dict[str, object]:
        # 阿里分享驱动挂载必须 refresh_token；从已挂的 AliyundriveOpen 账号存储读取注入。
        loader = getattr(self.aliyun_credential_gateway, "get_aliyun", None)
        if loader is None:
            raise NetdiskRapidError("OPENLIST_PROVIDER_NOT_CONFIGURED", "请在 OpenList 添加并启用「阿里云盘」网盘账号存储")
        credential = await loader()
        refresh_token = str(getattr(credential, "refresh_token", "") or "").strip()
        if not refresh_token:
            raise NetdiskRapidError("OPENLIST_PROVIDER_NOT_CONFIGURED", "请在 OpenList 添加并启用「阿里云盘」网盘账号存储")
        return {
            "refresh_token": refresh_token,
            "share_id": share_id,
            "share_pwd": password,
            "order_by": "name",
            "order_direction": "ASC",
        }

    def _mount_path(self, temporary: TemporaryResourceRecord) -> str:
        if not isinstance(temporary.mount_path, str) or not temporary.mount_path.strip():
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", "dynamic storage has no mount path")
        return "/" + temporary.mount_path.strip().strip("/")

    def _entry_sort_key(self, entry: dict[str, object]) -> tuple[str, str]:
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList share item name is invalid")
        stable_id = entry.get("id") if isinstance(entry.get("id"), str | int) else entry.get("file_id")
        return name.casefold(), str(stable_id or "")

    def _entry_path(self, parent: str, entry: dict[str, object]) -> str:
        raw_path = entry.get("path")
        if isinstance(raw_path, str) and raw_path.strip():
            return "/" + raw_path.strip().strip("/")
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList share item name is invalid")
        return posixpath.join(parent.rstrip("/") or "/", name.strip())
