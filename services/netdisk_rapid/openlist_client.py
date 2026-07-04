from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, TemporaryResourceRecord
from services.netdisk_rapid.sanitization import redact_sensitive_text


@dataclass(frozen=True)
class OpenListPage:
    items: tuple[dict[str, object], ...]
    page: int
    per_page: int
    total: int | None = None
    has_more: bool | None = None
    next_cursor: str | None = None

    def __post_init__(self) -> None:
        if self.has_more is None:
            total = self.total if self.total is not None else len(self.items)
            object.__setattr__(self, "has_more", self.page * self.per_page < total)


@dataclass(frozen=True)
class OpenListLink:
    url: str
    headers: dict[str, str]
    expires_at: datetime | None = None


class OpenListHttpApiClient:
    def __init__(self, *, base_url: str, token: str, http_client: Any) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.http_client = http_client

    async def get_path_item(self, path: str) -> dict[str, object]:
        if not isinstance(path, str) or not path.strip():
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList get request path is required")
        return await self._post_data("/api/fs/get", {"path": path.strip()})

    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> OpenListPage:
        if not isinstance(path, str) or not path.strip():
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList list request path is required")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList list request page must be >= 1")
        if isinstance(per_page, bool) or not isinstance(per_page, int) or per_page < 1:
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList list request per_page must be >= 1")
        data = await self._post_data("/api/fs/list", {"path": path.strip(), "page": page, "per_page": per_page})
        if "content" in data:
            content = data.get("content")
            if not isinstance(content, list | tuple) and "items" in data:
                content = data.get("items")
        elif "items" in data:
            content = data.get("items")
        else:
            content = []
        if not isinstance(content, list | tuple):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response content is invalid")
        if any(not isinstance(item, dict) for item in content) and "content" in data and "items" in data:
            content = data.get("items")
            if not isinstance(content, list | tuple):
                raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response content is invalid")
        if any(not isinstance(item, dict) for item in content):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response content items are invalid")
        total_obj = data.get("total")
        try:
            if isinstance(total_obj, bool | float):
                raise ValueError
            if total_obj is None:
                total = None
            elif isinstance(total_obj, int | str):
                total = int(total_obj)
            else:
                raise ValueError
            if total is not None and total < 0:
                raise ValueError
        except ValueError as exc:
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response total is invalid") from exc
        return OpenListPage(items=tuple(dict(item) for item in content), page=page, per_page=per_page, total=total)

    async def get_share_item(self, share_id: str, password: str | None, entry_path: str | None = None) -> dict[str, object]:
        if not isinstance(share_id, str) or not share_id.strip():
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList share get request share_id is required")
        payload: dict[str, object] = {"share_id": share_id.strip()}
        if password is not None and not isinstance(password, str):
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList share get request password is invalid")
        if isinstance(password, str) and password.strip():
            payload["password"] = password.strip()
        if entry_path is not None and not isinstance(entry_path, str):
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList share get request entry_path is invalid")
        if isinstance(entry_path, str) and entry_path.strip():
            payload["path"] = entry_path.strip()
        return await self._post_data("/api/fs/share/get", payload)

    async def get_link(self, path: str) -> OpenListLink:
        if not isinstance(path, str) or not path.strip():
            raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList link request path is required")
        data = await self._post_data("/api/fs/link", {"path": path.strip()})
        url = self._first_non_blank_string(data.get("url"), data.get("raw_url")) or ""
        if not url:
            raise NetdiskRapidError("SOURCE_LINK_REFRESH_FAILED", "OpenList link response has no url")
        headers_obj = data.get("header")
        if headers_obj is None and "headers" in data:
            headers_obj = data.get("headers")
        if headers_obj is not None and not isinstance(headers_obj, dict) and "headers" in data:
            headers_obj = data.get("headers")
        if headers_obj is None:
            headers = {}
        elif isinstance(headers_obj, dict):
            headers = {key.strip(): value for key, value in headers_obj.items() if isinstance(key, str) and key.strip() and isinstance(value, str)}
        else:
            raise NetdiskRapidError("SOURCE_LINK_REFRESH_FAILED", "OpenList link response headers are invalid")
        expires_at = self._link_expires_at(data.get("expire"), data.get("expires_at"))
        return OpenListLink(url=url, headers=headers, expires_at=expires_at)

    async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord:
        data = await self._post_data(
            "/api/admin/storage/create",
            {
                "provider": detected.provider,
                "share_id": detected.share_id,
                "password": detected.password,
                "raw_url": detected.raw_url,
            },
        )
        resource_obj = data.get("id") if "id" in data else data.get("resource_id")
        if resource_obj is not None and not isinstance(resource_obj, str) and "resource_id" in data:
            resource_obj = data.get("resource_id")
        if isinstance(resource_obj, str) and not resource_obj.strip() and "resource_id" in data:
            resource_obj = data.get("resource_id")
        if isinstance(resource_obj, str):
            resource_obj = resource_obj.strip()
        if resource_obj is None or resource_obj == "":
            # 兜底 resource_id 用 share_id 的 sha256 前缀，避免内嵌明文 share_id（对齐 dynamic_storage.resource_id_for）。
            share_id_hash = hashlib.sha256(detected.share_id.encode("utf-8")).hexdigest()[:24]
            resource_id = f"openlist-dynamic:{detected.provider}:{share_id_hash}"
        elif isinstance(resource_obj, str):
            resource_id = resource_obj
        else:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", "OpenList dynamic storage resource_id is invalid")
        mount_obj = data.get("mount_path") if "mount_path" in data else data.get("mount")
        if mount_obj is not None and not isinstance(mount_obj, str) and "mount" in data:
            mount_obj = data.get("mount")
        if isinstance(mount_obj, str) and not mount_obj.strip() and "mount" in data:
            mount_obj = data.get("mount")
        if isinstance(mount_obj, str):
            mount_obj = mount_obj.strip()
        if mount_obj is None or mount_obj == "":
            mount_path = f"/netdisk-rapid/{resource_id}"
        elif isinstance(mount_obj, str):
            mount_path = mount_obj
        else:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", "OpenList dynamic storage mount_path is invalid")
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        return TemporaryResourceRecord(resource_id, "openlist_storage", detected.provider, mount_path, None, detected.share_id, expires_at, "pending")

    async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
        if not temporary.mount_path:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", "dynamic storage has no mount path")
        return await self.get_path_item(temporary.mount_path)

    async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
        resource_id = self._delete_resource_id(temporary)
        payload: dict[str, object] = {"id": resource_id}
        if isinstance(temporary.mount_path, str) and temporary.mount_path.strip():
            payload["mount_path"] = temporary.mount_path.strip()
        await self._post_data("/api/admin/storage/delete", payload)

    async def _post_data(self, path: str, payload: dict[str, object]) -> dict[str, object]:
        if not self.base_url or not self.token:
            raise NetdiskRapidError(
                "SOURCE_TRANSPORT_NOT_CONFIGURED",
                "missing required OpenList source settings: NETDISK_RAPID_OPENLIST_BASE_URL, NETDISK_RAPID_OPENLIST_TOKEN",
            )
        response = await maybe_await(self.http_client.post(self.base_url + path, json=payload, headers={"Authorization": self.token}))
        await maybe_await(response.raise_for_status())
        body = await maybe_await(response.json())
        if not isinstance(body, dict):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList response is not an object")
        code = body.get("code")
        if not self._is_success_code(code):
            message_obj = self._first_non_blank_string(body.get("message"), body.get("msg"), "OpenList API failed")
            message = redact_sensitive_text(message_obj, extra_secrets=(self.token,))
            raise NetdiskRapidError("OPENLIST_API_FAILED", message)
        data = body.get("data", body)
        if not isinstance(data, dict):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList response data is not an object")
        return data

    def _first_non_blank_string(self, *values: object) -> str | None:
        for value in values:
            if not isinstance(value, str):
                continue
            text = value.strip()
            if text:
                return text
        return None

    def _delete_resource_id(self, temporary: TemporaryResourceRecord) -> str:
        if isinstance(temporary.file_id, str) and temporary.file_id.strip():
            return temporary.file_id.strip()
        if isinstance(temporary.resource_id, str) and temporary.resource_id.strip():
            return temporary.resource_id.strip()
        raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", "OpenList dynamic storage resource_id is invalid")

    def _link_expires_at(self, *values: object) -> datetime | None:
        for value in values:
            if isinstance(value, bool) or value is None:
                continue
            if isinstance(value, int | float):
                return datetime.now(UTC) + timedelta(seconds=max(0, int(value)))
            if not isinstance(value, str):
                continue
            text = value.strip()
            if not text:
                continue
            if text.isdecimal():
                return datetime.now(UTC) + timedelta(seconds=int(text))
            try:
                return datetime.fromisoformat(text)
            except ValueError:
                continue
        return None

    def _is_success_code(self, code: object) -> bool:
        if code is None:
            return True
        if isinstance(code, bool):
            return False
        return code in (0, 200, "0", "200")
