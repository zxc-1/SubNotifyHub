from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError

from .wire import RefreshCredentialTracker, credential_cache_key, credential_values, find_entry, nested_data, request_json, require_mapping


class ThunderWireClient(RefreshCredentialTracker):
    """迅雷分享协议和转存后的账号文件协议。"""

    provider_name = "thunder"
    token_url = "https://xluser-ssl.xunlei.com/v1/auth/token"
    client_id_default = "ZUBzD9J_XPXfn7f7"
    client_version_default = "1.40.0.7208"
    captcha_url = "https://xluser-ssl.xunlei.com/v1/shield/captcha/init"
    client_secret_default = ""
    api_base_url = "https://x-api-pan.xunlei.com/drive/v1"
    share_url = f"{api_base_url}/share"
    share_detail_url = f"{api_base_url}/share/detail"
    share_restore_url = f"{api_base_url}/share/restore"
    files_url = f"{api_base_url}/files"

    def __init__(self, transport: Any, provider: Any | None = None) -> None:
        del provider
        super().__init__()
        self.transport = transport
        self._access_token_cache: dict[str, str] = {}
        self._share_tokens: dict[str, str] = {}
        self._share_owners: dict[str, str] = {}
        self._captcha_tokens: dict[str, str] = {}

    async def _access_token(self, credential: CredentialPayload | None) -> str:
        values = credential_values(credential)
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        if scope is not None and scope.cleanup_only:
            await scope.validate(cleanup=True)
            access = _text(values.get("access_token"))
            if not access:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder cleanup requires a saved access token")
            return access
        credential_key = credential_cache_key(credential)
        cached = self._access_token_cache.get(credential_key)
        if cached:
            return cached
        async with self._credential_refresh_lock(credential):
            cached = self._access_token_cache.get(credential_key)
            if cached:
                return cached
            refresh = str(values.get("refresh_token") or "").strip()
            if refresh:

                async def exchange():
                    raw = await request_json(
                        self.transport,
                        "POST",
                        self.token_url,
                        headers={"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "SubNotifyHub/2"},
                        json={
                            "client_id": str(values.get("client_id") or self.client_id_default),
                            "client_secret": str(values.get("client_secret") or self.client_secret_default),
                            "grant_type": "refresh_token",
                            "refresh_token": refresh,
                        },
                        provider=self.provider_name,
                        credential=credential,
                        allow_status={400},
                    )
                    payload = require_mapping(raw, self.provider_name)
                    if str(payload.get("error") or "").strip():
                        raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder refresh token was rejected")
                    return self._prepare_refreshed_credential(credential, payload, self.provider_name)

                access = await self._refresh_access_token(credential, exchange)
            else:
                access = str(values.get("access_token") or values.get("token") or "").strip()
            if not access:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder access token is unavailable")
            self._access_token_cache[credential_key] = access
            return access

    def _headers(self, credential: CredentialPayload | None) -> dict[str, str]:
        values = credential_values(credential)
        headers = {
            "Accept": "application/json;charset=UTF-8",
            "Content-Type": "application/json",
            "User-Agent": str(values.get("user_agent") or "SubNotifyHub/2"),
            "X-Device-ID": str(values.get("device_id") or "subnotifyhub-native-device"),
            "X-Client-ID": str(values.get("client_id") or self.client_id_default),
            "X-Client-Version": str(values.get("client_version") or self.client_version_default),
        }
        access = str(self._access_token_cache.get(credential_cache_key(credential)) or values.get("access_token") or values.get("token") or "").strip()
        captcha = str(self._captcha_tokens.get(credential_cache_key(credential)) or values.get("captcha_token") or values.get("x_captcha_token") or "").strip()
        if access:
            headers["Authorization"] = f"Bearer {access}"
        if captcha:
            headers["X-Captcha-Token"] = captcha
        return headers

    async def resolve_root(self, *, share_id: str, password: str | None, credential: CredentialPayload | None) -> Mapping[str, object]:
        await self._access_token(credential)
        await self._share_page(share_id, password, credential)
        return {"entry_ref": "0", "entry_path": "/", "is_dir": True}

    async def list_share(
        self,
        *,
        share_id: str,
        parent_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        cursor: str | None = None,
    ) -> Mapping[str, object]:
        await self._access_token(credential)
        if parent_ref in {"", "0", "/", "root"}:
            payload = await self._share_page(share_id, password, credential, cursor=cursor)
        else:
            token = await self._share_token(share_id, password, credential)
            for attempt in range(2):
                try:
                    payload = await self._share_detail_page(share_id, parent_ref, token, credential, cursor=cursor)
                    break
                except NetdiskRapidError as exc:
                    if exc.code != "NATIVE_SHARE_TOKEN_EXPIRED" or attempt:
                        raise
                    self._share_tokens.pop(self._share_cache_key(share_id, password, credential), None)
                    token = await self._share_token(share_id, password, credential)
        files = payload.get("files")
        if not isinstance(files, (list, tuple)):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share file list is invalid")
        token = self._share_tokens.get(self._share_cache_key(share_id, password, credential))
        return {
            "items": [self._normalized_share_file(item, share_id, token) for item in files],
            "next_cursor": _text(payload.get("next_page_token") or payload.get("nextPageToken")) or None,
            "total": payload.get("total"),
        }

    async def resolve(
        self,
        *,
        task: Any,
        share_id: str,
        entry_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        raw = await find_entry(
            lambda parent, cursor: self.list_share(
                share_id=share_id,
                parent_ref=parent,
                password=password,
                credential=credential,
                cursor=cursor,
            ),
            entry_ref,
            self.provider_name,
        )
        if raw is None:
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "thunder source entry is unavailable")
        if bool(raw.get("is_dir")):
            raise NetdiskRapidError("NATIVE_SOURCE_NOT_FILE", "thunder source entry is a directory")
        return dict(raw)

    async def stage_download(self, **kwargs):
        del kwargs
        raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CHECKPOINT_REQUIRED", "thunder restore requires a durable task checkpoint and isolated folder")

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        del password
        await self._access_token(credential)
        file_id = _text(source.get("entry_ref") or source.get("file_id") or source.get("id"))
        if not file_id:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "thunder staged file metadata is incomplete")
        raw = await request_json(
            self.transport,
            "GET",
            f"{self.files_url}/{file_id}",
            headers=self._headers(credential),
            params={"space": "", "with": "url"},
            provider=self.provider_name,
            credential=credential,
        )
        payload = require_mapping(raw, self.provider_name)
        if payload.get("error_code") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "thunder staged file lookup was rejected")
        data = nested_data(payload, self.provider_name)
        if _text(data.get("id") or file_id) != file_id:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "thunder download metadata identifies another file")
        url = _text(data.get("web_content_link") or data.get("download_url") or data.get("url"))
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "thunder staged file download URL is unavailable")
        return {"url": url, "headers": {"User-Agent": self._headers(credential)["User-Agent"]}}

    async def delete_temp_resource(
        self,
        *,
        file_id: str,
        credential: CredentialPayload | None,
        **_: object,
    ) -> None:
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        if scope is not None and scope.cleanup_only:
            await scope.validate(cleanup=True)
            access = str(credential_values(credential).get("access_token") or "").strip()
            if not access:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder cleanup requires a saved access token")
            headers = {**self._headers(credential), "Authorization": f"Bearer {access}"}
        else:
            await self._access_token(credential)
            headers = self._headers(credential)
        target = _text(file_id)
        if not target:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "thunder temporary file id is invalid")
        raw = await request_json(
            self.transport,
            "PATCH",
            f"{self.files_url}/{target}/trash",
            headers=headers,
            json={},
            provider=self.provider_name,
            credential=credential,
            cleanup=True,
        )
        payload = require_mapping(raw, self.provider_name)
        if payload.get("error_code") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder temporary file deletion was rejected")

    async def _share_token(self, share_id: str, password: str | None, credential: CredentialPayload | None) -> str:
        key = self._share_cache_key(share_id, password, credential)
        token = self._share_tokens.get(key)
        if token:
            return token
        await self._share_page(share_id, password, credential)
        token = self._share_tokens.get(key)
        if not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder share access token is unavailable")
        return token

    async def _share_page(
        self,
        share_id: str,
        password: str | None,
        credential: CredentialPayload | None,
        *,
        cursor: str | None = None,
    ) -> Mapping[str, object]:
        raw = await self._share_request(
            "GET",
            self.share_url,
            params={
                "share_id": share_id,
                "pass_code": password or "",
                "pass_code_token": "",
                "page_token": cursor or "",
                "limit": "100",
                "thumbnail_size": "SIZE_LARGE",
            },
            credential=credential,
        )
        payload = require_mapping(raw, self.provider_name)
        if payload.get("error_code") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share was rejected")
        data = nested_data(payload, self.provider_name)
        token = _text(data.get("pass_code_token") or payload.get("pass_code_token"))
        if not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder share access token is unavailable")
        self._share_tokens[self._share_cache_key(share_id, password, credential)] = token
        owner = data.get("user_info")
        if isinstance(owner, Mapping) and isinstance(owner.get("user_id"), str) and owner["user_id"]:
            self._share_owners[self._share_cache_key(share_id, password, credential)] = owner["user_id"]
        return data

    async def _share_detail_page(
        self,
        share_id: str,
        parent_ref: str,
        share_token: str,
        credential: CredentialPayload | None,
        *,
        cursor: str | None,
    ) -> Mapping[str, object]:
        raw = await self._share_request(
            "GET",
            self.share_detail_url,
            params={
                "share_id": share_id,
                "parent_id": parent_ref,
                "pass_code_token": share_token,
                "page_token": cursor or "",
                "limit": "100",
                "thumbnail_size": "SIZE_SMALL",
            },
            credential=credential,
        )
        payload = require_mapping(raw, self.provider_name)
        if payload.get("error_code") not in (None, 0, "0"):
            if payload.get("error_code") in (10008, "10008") or "pass_code_token" in _text(payload.get("error_description")):
                raise NetdiskRapidError("NATIVE_SHARE_TOKEN_EXPIRED", "thunder share password token expired")
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share detail was rejected")
        return nested_data(payload, self.provider_name)

    async def _refresh_share_captcha(self, credential):
        await self._refresh_action_captcha(credential, "get:/drive/v1/share", "0", share=True)

    async def _refresh_action_captcha(self, credential, action, principal, *, share=False):
        values = credential_values(credential)
        sign = _text(values.get("captcha_sign"))
        timestamp = _text(values.get("captcha_timestamp") or values.get("timestamp"))
        device = _text(values.get("device_id"))
        if not sign or not timestamp or not device:
            raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "thunder share captcha requires user supplied signing material")
        raw = await request_json(
            self.transport,
            "POST",
            self.captcha_url,
            headers=self._headers(credential),
            json={
                "action": action,
                "client_id": _text(values.get("client_id") or self.client_id_default),
                "device_id": device,
                "captcha_token": self._headers(credential).get("X-Captcha-Token", ""),
                "meta": {
                    "client_version": _text(values.get("client_version") or self.client_version_default),
                    "package_name": _text(values.get("package_name") or "com.xunlei.browser"),
                    "user_id": principal,
                    **({"username": "", "email": "", "phone_number": ""} if share else {}),
                    "timestamp": timestamp,
                    "captcha_sign": sign,
                },
            },
            provider=self.provider_name,
            credential=credential,
            allow_status={400},
            cleanup=self._cleanup_read(credential),
        )
        result = require_mapping(raw, self.provider_name)
        token = _text(result.get("captcha_token"))
        if not token:
            raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "thunder share captcha refresh was rejected")
        self._captcha_tokens[credential_cache_key(credential)] = token

    async def _prepare_action_captcha(self, credential, action, principal):
        values = credential_values(credential)
        if values.get("captcha_sign") and values.get("captcha_timestamp"):
            if not isinstance(principal, str) or not principal or principal == "0":
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder operation requires a verified account identity")
            await self._refresh_action_captcha(credential, action, principal)

    async def _share_request(self, method, url, *, credential, params):
        if not self._headers(credential).get("X-Captcha-Token"):
            await self._refresh_share_captcha(credential)
        for attempt in range(2):
            raw = await request_json(
                self.transport,
                method,
                url,
                headers=self._headers(credential),
                params=params,
                provider=self.provider_name,
                credential=credential,
                allow_status={400},
            )
            result = require_mapping(raw, self.provider_name)
            code = result.get("error_code")
            message = _text(result.get("error_description") or result.get("error"))
            if code in (9, "9") or "captcha" in message.lower():
                if attempt:
                    raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "thunder share captcha remains expired")
                await self._refresh_share_captcha(credential)
                continue
            return result
        raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "thunder share captcha is unavailable")

    def _cleanup_read(self, credential):
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        return bool(scope is not None and scope.cleanup_only)

    async def saved_context(self, credential):
        await self._access_token(credential)
        result = require_mapping(
            await request_json(
                self.transport,
                "GET",
                "https://xluser-ssl.xunlei.com/v1/user/me",
                headers=self._headers(credential),
                provider=self.provider_name,
                credential=credential,
                cleanup=self._cleanup_read(credential),
            ),
            self.provider_name,
        )
        principals = [result[key] for key in ("sub", "user_id") if key in result]
        principal = principals[0] if principals else None
        if (
            result.get("error_code") not in (None, 0, "0")
            or not isinstance(principal, str)
            or not principal
            or principal != principal.strip()
            or principal == "0"
            or any(value != principal for value in principals)
        ):
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "thunder official account identity is unavailable")
        expected = getattr(credential, "principal_key", None)
        if expected and expected != principal:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "thunder account identity changed")
        return {"principal": principal, "parent_id": self._temporary_parent_id(credential)}

    async def create_saved_folder(self, state, credential):
        await self._prepare_action_captcha(credential, "POST:/drive/v1/files", state.get("principal"))
        result = require_mapping(
            await request_json(
                self.transport,
                "POST",
                self.files_url,
                headers=self._headers(credential),
                json={"kind": "drive#folder", "parent_id": state["parent_id"], "name": state["folder_name"], "space": ""},
                provider=self.provider_name,
                credential=credential,
            ),
            self.provider_name,
        )
        data = result.get("file") if isinstance(result.get("file"), Mapping) else nested_data(result, self.provider_name)
        file_id = _text(data.get("id"))
        if result.get("error_code") not in (None, 0, "0") or not file_id or file_id in {state["parent_id"], "0"}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "thunder folder receipt is invalid")
        return file_id

    async def copy_shared_file(self, state, password, credential):
        token = await self._share_token(state["share_id"], password, credential)
        owner = self._share_owners.get(self._share_cache_key(state["share_id"], password, credential))
        if owner and owner == state.get("principal"):
            return await self._copy_own_share_file(state, credential)
        await self._prepare_action_captcha(credential, "POST:/drive/v1/share/restore", state.get("principal"))
        result = require_mapping(
            await request_json(
                self.transport,
                "POST",
                self.share_restore_url,
                headers=self._headers(credential),
                json={
                    "file_ids": [state["source_file_id"]],
                    "ancestor_ids": state.get("ancestor_ids") or [],
                    "parent_id": state["folder_id"],
                    "share_id": state["share_id"],
                    "pass_code_token": token,
                    "specify_parent_id": True,
                },
                provider=self.provider_name,
                credential=credential,
            ),
            self.provider_name,
        )
        if result.get("error_code") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share restore was rejected")
        file_id = _restored_file_id(nested_data(result, self.provider_name), state["source_file_id"])
        return {"file_id": file_id} if file_id else {}

    async def _copy_own_share_file(self, state, credential):
        raw = await request_json(
            self.transport,
            "GET",
            f"{self.files_url}/{state['source_file_id']}",
            headers=self._headers(credential),
            params={"space": "", "_magic": "2021"},
            provider=self.provider_name,
            credential=credential,
        )
        payload = require_mapping(raw, self.provider_name)
        original = nested_data(payload, self.provider_name)
        if (
            payload.get("error_code") not in (None, 0, "0")
            or original.get("id") != state["source_file_id"]
            or original.get("name") != state["name"]
            or str(original.get("size")) != str(state["size"])
            or original.get("kind") != "drive#file"
            or (state.get("provider_hash") and original.get("hash") != state["provider_hash"])
            or original.get("trashed") is True
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "thunder original file identity changed")
        await self._prepare_action_captcha(credential, "POST:/drive/v1/files:batchCopy", state["principal"])
        raw = await request_json(
            self.transport,
            "POST",
            f"{self.files_url}:batchCopy",
            headers=self._headers(credential),
            params={"_from": ""},
            json={"ids": [state["source_file_id"]], "space": "", "to": {"parent_id": state["folder_id"], "space": ""}},
            provider=self.provider_name,
            credential=credential,
        )
        result = require_mapping(raw, self.provider_name)
        if result.get("error_code") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder original file copy was rejected")
        task = result.get("task")
        if isinstance(task, Mapping) and task.get("id") and task.get("phase") != "PHASE_TYPE_COMPLETE":
            return {"task_id": str(task["id"])}
        return {}

    async def poll_saved_copy(self, state, credential):
        import asyncio

        task_id = state["receipt"]["task_id"]
        for attempt in range(20):
            raw = await request_json(
                self.transport,
                "GET",
                f"{self.api_base_url}/tasks/{task_id}",
                headers=self._headers(credential),
                provider=self.provider_name,
                credential=credential,
                cleanup=self._cleanup_read(credential),
            )
            result = require_mapping(raw, self.provider_name)
            task = result.get("task") if isinstance(result.get("task"), Mapping) else result
            if result.get("error_code") not in (None, 0, "0") or task.get("phase") in {"PHASE_TYPE_ERROR", "PHASE_TYPE_FAILED"}:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder original copy task failed")
            if task.get("phase") == "PHASE_TYPE_COMPLETE":
                return
            if attempt < 19:
                await asyncio.sleep(0.5)
        raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "thunder original copy task remains pending")

    async def list_saved_files(self, state, credential):
        result = require_mapping(
            await request_json(
                self.transport,
                "GET",
                self.files_url,
                headers=self._headers(credential),
                params={"parent_id": state["folder_id"], "space": "", "limit": "1000", "page_token": ""},
                provider=self.provider_name,
                credential=credential,
                cleanup=self._cleanup_read(credential),
            ),
            self.provider_name,
        )
        files = result.get("files")
        if result.get("error_code") not in (None, 0, "0") or not isinstance(files, list) or result.get("next_page_token"):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "thunder saved folder listing is incomplete")
        normalized = []
        for item in files:
            if not isinstance(item, Mapping):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder saved metadata is invalid")
            normalized.append(
                {
                    "id": _text(item.get("id")),
                    "parent_id": _text(item.get("parent_id")),
                    "name": _text(item.get("name")),
                    "size": _non_negative_int(item.get("size", 0)),
                    "is_dir": item.get("kind") == "drive#folder",
                    "provider_hash": item.get("hash"),
                }
            )
        return normalized

    async def get_saved_download_url(self, state, file_id, credential):
        await self._prepare_action_captcha(credential, f"GET:/drive/v1/files/{file_id}", state.get("principal"))
        return await self.get_download_url(source={"file_id": file_id}, password=None, credential=credential)

    async def delete_saved_file(self, state, file_id, credential):
        await self._prepare_action_captcha(credential, f"PATCH:/drive/v1/files/{file_id}/trash", state.get("principal"))
        await self.delete_temp_resource(file_id=file_id, credential=credential)

    async def delete_saved_folder(self, state, credential):
        await self._prepare_action_captcha(credential, f"PATCH:/drive/v1/files/{state['folder_id']}/trash", state.get("principal"))
        await self.delete_temp_resource(file_id=state["folder_id"], credential=credential)

    def _normalized_share_file(self, item: object, share_id: str, share_token: str | None) -> dict[str, object]:
        if not isinstance(item, Mapping):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share file entry is invalid")
        file_id = _text(item.get("id") or item.get("file_id"))
        name = _text(item.get("name") or item.get("file_name"))
        if not file_id or not name:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share file entry is incomplete")
        result: dict[str, object] = {
            "id": file_id,
            "name": name,
            "size": _non_negative_int(item.get("size")),
            "is_dir": item.get("kind") in {"drive#folder", "folder"} or bool(item.get("is_dir")),
            "share_id": share_id,
            "hash": item.get("hash") or item.get("md5_checksum"),
        }
        if share_token:
            result["share_token"] = share_token
        ancestors = item.get("ancestor_ids")
        if isinstance(ancestors, (list, tuple)):
            result["ancestor_ids"] = tuple(str(value) for value in ancestors if _text(value))
        return result

    def _temporary_parent_id(self, credential: CredentialPayload | None) -> str:
        values = credential_values(credential)
        parent_id = _text(values.get("temp_dir_id") or values.get("temporary_dir_id"))
        if not parent_id:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED", "thunder temporary directory is not configured")
        return parent_id

    def _share_cache_key(self, share_id: str, password: str | None, credential: CredentialPayload | None) -> str:
        values = credential_values(credential)
        account_material = "\x00".join(
            (
                _text(values.get("access_token") or self._access_token_cache.get(credential_cache_key(credential))),
                _text(values.get("refresh_token")),
                _text(values.get("device_id")),
            )
        )
        return hashlib.sha256("\x00".join((share_id, password or "", account_material)).encode("utf-8")).hexdigest()


def _restored_file_id(payload: Mapping[str, object], source_file_id: str) -> str:
    for key in ("file_id", "saved_file_id", "id"):
        value = _text(payload.get(key))
        if value and value != source_file_id:
            return value
    params = payload.get("params")
    if not isinstance(params, Mapping):
        return ""
    trace = params.get("trace_file_ids")
    if isinstance(trace, str):
        try:
            trace = json.loads(trace)
        except json.JSONDecodeError:
            return ""
    value = _text(trace.get(source_file_id)) if isinstance(trace, Mapping) else ""
    return value if value != source_file_id else ""


def _non_negative_int(value: object) -> int:
    if isinstance(value, bool):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share file size is invalid")
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share file size is invalid") from None
    if result < 0:
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "thunder share file size is invalid")
    return result


def _text(value: object) -> str:
    return str(value or "").strip()


__all__ = ["ThunderWireClient"]
