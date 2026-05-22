from __future__ import annotations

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
        return await self._post_data("/api/fs/get", {"path": path})

    async def list_path(self, path: str, *, page: int = 1, per_page: int = 100) -> OpenListPage:
        data = await self._post_data("/api/fs/list", {"path": path, "page": page, "per_page": per_page})
        content = data.get("content") or data.get("items") or []
        if not isinstance(content, list | tuple):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response content is invalid")
        total_obj = data.get("total")
        total = int(total_obj) if isinstance(total_obj, int | str) else None
        return OpenListPage(items=tuple(dict(item) for item in content if isinstance(item, dict)), page=page, per_page=per_page, total=total)

    async def get_share_item(self, share_id: str, password: str | None, entry_path: str | None = None) -> dict[str, object]:
        payload: dict[str, object] = {"share_id": share_id}
        if password:
            payload["password"] = password
        if entry_path:
            payload["path"] = entry_path
        return await self._post_data("/api/fs/share/get", payload)

    async def get_link(self, path: str) -> OpenListLink:
        data = await self._post_data("/api/fs/link", {"path": path})
        url = str(data.get("url") or data.get("raw_url") or "").strip()
        if not url:
            raise NetdiskRapidError("SOURCE_LINK_REFRESH_FAILED", "OpenList link response has no url")
        headers_obj = data.get("header") or data.get("headers") or {}
        headers = {str(key): str(value) for key, value in headers_obj.items()} if isinstance(headers_obj, dict) else {}
        expires_at = None
        expires_obj = data.get("expire") or data.get("expires_at")
        if isinstance(expires_obj, int | float):
            expires_at = datetime.now(UTC) + timedelta(seconds=max(0, int(expires_obj)))
        elif isinstance(expires_obj, str) and expires_obj:
            try:
                expires_at = datetime.fromisoformat(expires_obj)
            except ValueError:
                expires_at = None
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
        resource_id = str(data.get("id") or data.get("resource_id") or f"openlist-dynamic:{detected.provider}:{detected.share_id}")
        mount_path = str(data.get("mount_path") or data.get("mount") or f"/netdisk-rapid/{resource_id}")
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        return TemporaryResourceRecord(resource_id, "openlist_storage", detected.provider, mount_path, None, detected.share_id, expires_at, "pending")

    async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]:
        if not temporary.mount_path:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", "dynamic storage has no mount path")
        return await self.get_path_item(temporary.mount_path)

    async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None:
        await self._post_data("/api/admin/storage/delete", {"id": temporary.resource_id, "mount_path": temporary.mount_path})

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
        if code not in (None, 0, 200, "0", "200"):
            message = redact_sensitive_text(body.get("message") or body.get("msg") or "OpenList API failed", extra_secrets=(self.token,))
            raise NetdiskRapidError("OPENLIST_API_FAILED", message)
        data = body.get("data", body)
        if not isinstance(data, dict):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList response data is not an object")
        return data
