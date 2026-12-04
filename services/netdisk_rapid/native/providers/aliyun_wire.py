from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping
from typing import Any

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError

from .aliyun_saved_wire import AliyunSavedFileWire
from .wire import RefreshCredentialTracker, credential_cache_key, credential_values, find_entry, nested_data, request_json, require_mapping


class AliyunWireClient(AliyunSavedFileWire, RefreshCredentialTracker):
    provider_name = "aliyun"
    auth_url = "https://auth.alipan.com/v2/account/token"
    share_token_url = "https://api.alipan.com/v2/share_link/get_share_token"
    list_url = "https://api.alipan.com/adrive/v3/file/list"
    file_url = "https://api.alipan.com/v2/file/get"
    download_url = "https://api.alipan.com/v2/file/get_share_link_download_url"

    def __init__(self, transport: Any, provider: Any | None = None) -> None:
        del provider
        super().__init__()
        self.transport = transport
        self._share_tokens: dict[tuple[str, str, str], str] = {}
        self._drive_ids: dict[tuple[str, str, str], str] = {}
        self._access_token_cache: dict[str, str] = {}
        self._list_lock = asyncio.Lock()
        self._next_list_at = 0.0

    async def _access_token(self, credential: CredentialPayload | None) -> str:
        values = credential_values(credential)
        credential_key = credential_cache_key(credential)
        cached = self._access_token_cache.get(credential_key)
        if cached:
            return cached
        async with self._credential_refresh_lock(credential):
            cached = self._access_token_cache.get(credential_key)
            if cached:
                return cached
            refresh = str(values.get("refresh_token") or "").strip()
            access = ""
            if refresh:

                async def exchange():
                    raw = await request_json(
                        self.transport,
                        "POST",
                        self.auth_url,
                        headers={"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "SubNotifyHub/2"},
                        json={"grant_type": "refresh_token", "refresh_token": refresh},
                        provider=self.provider_name,
                        invalid_refresh_code="InvalidParameter.RefreshToken",
                        credential=credential,
                    )
                    payload = require_mapping(raw, self.provider_name)
                    return self._prepare_refreshed_credential(credential, payload, self.provider_name)

                access = await self._refresh_access_token(credential, exchange)
            else:
                access = str(values.get("access_token") or "").strip()
            if not access:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "aliyun access token is unavailable")
            self._access_token_cache[credential_key] = access
            return access

    async def _share_token(self, share_id: str, password: str | None, credential: CredentialPayload | None) -> str:
        credential_key = credential_cache_key(credential)
        cache_key = (credential_key, share_id, password or "")
        token = self._share_tokens.get(cache_key)
        if token:
            return token
        access = await self._access_token(credential)
        raw = await request_json(
            self.transport,
            "POST",
            self.share_token_url,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {access}",
                "User-Agent": "SubNotifyHub/2",
            },
            json={"share_id": share_id, "share_pwd": password or ""},
            provider=self.provider_name,
            credential=credential,
        )
        payload = require_mapping(raw, self.provider_name)
        data = nested_data(payload, self.provider_name)
        token = str(data.get("share_token") or "").strip()
        if not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "aliyun share token is unavailable")
        self._share_tokens[cache_key] = token
        return token

    async def resolve_root(
        self, *, share_id: str, password: str | None, credential: CredentialPayload | None, root_entry_ref: str | None = None
    ) -> Mapping[str, object]:
        token = await self._share_token(share_id, password, credential)
        if root_entry_ref is not None:
            access = await self._access_token(credential)
            raw = await self._share_request(
                self.file_url,
                share_id,
                password,
                credential,
                {"share_id": share_id, "file_id": root_entry_ref},
                headers={"Authorization": f"Bearer {access}", "x-share-token": token, "X-Canary": "client=web,app=share,version=v2.3.1"},
            )
            data = nested_data(require_mapping(raw, self.provider_name), self.provider_name)
            if data.get("file_id") != root_entry_ref or data.get("type") != "folder" or data.get("share_id") not in (None, share_id):
                raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "aliyun share scope is not a verified directory")
            return {"entry_ref": root_entry_ref, "entry_path": "/", "is_dir": True}
        return {"entry_ref": "root", "entry_path": "/", "is_dir": True}

    async def list_share(
        self,
        *,
        share_id: str,
        parent_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        cursor: str | None = None,
        scoped: bool = False,
    ) -> Mapping[str, object]:
        if scoped and parent_ref.casefold() in {"", "0", "/", "root"}:
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "aliyun share scope cannot read the whole share")
        share_token = await self._share_token(share_id, password, credential)
        access = await self._access_token(credential)
        body = {
            "image_thumbnail_process": "image/resize,w_160/format,jpeg",
            "image_url_process": "image/resize,w_1920/format,jpeg",
            "limit": 200,
            "order_by": "name",
            "order_direction": "ASC",
            "parent_file_id": "root" if parent_ref in {"", "0", "root", "/"} else parent_ref,
            "share_id": share_id,
            "video_thumbnail_process": "video/snapshot,t_1000,f_jpg,ar_auto,w_300",
            "marker": cursor or "",
        }
        raw = await self._share_request(
            self.list_url,
            share_id,
            password,
            credential,
            body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {access}",
                "x-share-token": share_token,
                "X-Canary": "client=web,app=share,version=v2.3.1",
                "User-Agent": "SubNotifyHub/2",
            },
        )
        payload = require_mapping(raw, self.provider_name)
        data = nested_data(payload, self.provider_name)
        items = data.get("items")
        if not isinstance(items, (list, tuple)):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun file list is invalid")
        normalized: list[dict[str, object]] = []
        for item in items:
            if not isinstance(item, Mapping):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun file entry is invalid")
            file_id = str(item.get("file_id") or "").strip()
            name = str(item.get("name") or "").strip()
            if not file_id or not name:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun file entry is incomplete")
            if scoped and (
                item.get("parent_file_id") != parent_ref
                or item.get("share_id") not in (None, share_id)
                or not re.fullmatch(r"[A-Za-z0-9_-]+", file_id)
                or file_id.casefold() in {"root", "0"}
            ):
                raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "aliyun file entry is outside the verified share directory")
            drive_id = str(item.get("drive_id") or "").strip()
            if drive_id:
                self._drive_ids[(credential_cache_key(credential), share_id, file_id)] = drive_id
            normalized.append(
                {
                    "id": file_id,
                    "name": name,
                    "size": item.get("size", 0),
                    "is_dir": item.get("type") == "folder",
                    "sha1": item.get("content_hash") or item.get("sha1"),
                    "drive_id": drive_id,
                    "share_id": share_id,
                }
            )
        return {"items": normalized, "next_cursor": str(data.get("next_marker") or "") or None, "total": data.get("total_count")}

    async def _share_request(self, url, share_id, password, credential, body, *, headers):
        key = (credential_cache_key(credential), share_id, password or "")
        for attempt in range(2):
            raw = await self._read_share_page(url, headers, body, credential)
            code = raw.get("code") if isinstance(raw, Mapping) else None
            if code not in {"AccessTokenInvalid", "ShareLinkTokenInvalid", "ShareLinkTokenExpired"}:
                return raw
            if attempt:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "aliyun share authorization remains invalid")
            self._share_tokens.pop(key, None)
            if code == "AccessTokenInvalid":
                self._access_token_cache.pop(key[0], None)
            headers = {
                **headers,
                "x-share-token": await self._share_token(share_id, password, credential),
                "Authorization": f"Bearer {await self._access_token(credential)}",
            }
        raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "aliyun share authorization is invalid")

    async def _read_share_page(self, url, headers, body, credential):
        if url != self.list_url:
            return await request_json(self.transport, "POST", url, headers=headers, json=body, provider=self.provider_name, credential=credential)
        # PowerList aliyundrive_share/limiter.go limits List to 3.9 requests/s.
        # Serialize browsing, preview and expansion on the same Python client.
        async with self._list_lock:
            for attempt in range(3):
                delay = self._next_list_at - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
                self._next_list_at = time.monotonic() + 1 / 3.9
                try:
                    return await request_json(self.transport, "POST", url, headers=headers, json=body, provider=self.provider_name, credential=credential)
                except NetdiskRapidError as exc:
                    if exc.code != "NATIVE_PROVIDER_RATE_LIMITED" or attempt == 2:
                        raise
                    self._next_list_at = time.monotonic() + 2 ** (attempt + 1)
        raise NetdiskRapidError("NATIVE_PROVIDER_RATE_LIMITED", "aliyun share listing remains rate limited")

    async def resolve(
        self,
        *,
        task: Any,
        share_id: str,
        entry_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        scope_root_ref: str | None = None,
    ) -> Mapping[str, object]:
        raw = await find_entry(
            lambda parent, cursor: self.list_share(
                share_id=share_id,
                parent_ref=parent,
                password=password,
                credential=credential,
                cursor=cursor,
                scoped=scope_root_ref is not None,
            ),
            entry_ref,
            self.provider_name,
            root_ref=scope_root_ref or "0",
        )
        if raw is not None:
            return dict(raw)
        raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "aliyun source entry is unavailable")

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        share_id = str(source.get("share_id") or "").strip()
        file_id = str(source.get("entry_ref") or source.get("file_id") or source.get("id") or "").strip()
        share_token = await self._share_token(share_id, password, credential)
        access = await self._access_token(credential)
        drive_id = str(source.get("drive_id") or self._drive_ids.get((credential_cache_key(credential), share_id, file_id)) or "").strip()
        raw = await request_json(
            self.transport,
            "POST",
            self.download_url,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {access}",
                "x-share-token": share_token,
                "X-Canary": "client=web,app=share,version=v2.3.1",
                "User-Agent": "SubNotifyHub/2",
            },
            json={"drive_id": drive_id, "file_id": file_id, "expire_sec": 600, "share_id": share_id},
            provider=self.provider_name,
            credential=credential,
        )
        payload = require_mapping(raw, self.provider_name)
        data = nested_data(payload, self.provider_name)
        url = str(data.get("download_url") or data.get("url") or "").strip()
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "aliyun download URL is unavailable")
        return {"url": url, "headers": {"Referer": "https://www.alipan.com/"}}


__all__ = ["AliyunWireClient"]
