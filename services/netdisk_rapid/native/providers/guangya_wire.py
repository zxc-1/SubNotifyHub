from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError

from .wire import RefreshCredentialTracker, credential_cache_key, credential_values, find_entry, nested_data, request_json, require_mapping


class GuangyaWireClient(RefreshCredentialTracker):
    """光鸭分享树、转存任务和账号文件下载协议。"""

    provider_name = "guangya"
    client_id_default = "aMe-8VSlkrbQXpUR"
    # The tracker must not opt Guangya into durable native recovery: there is
    # no Guangya identity verifier, and managed accounts keep their saved access.
    recover_native_credential = None
    api_base_url = "https://api.guangyapan.com"
    account_url = "https://account.guangyapan.com/v1/auth/token"
    share_access_token_url = f"{api_base_url}/userres/v1/get_share_access_token"
    share_list_url = f"{api_base_url}/userres/v1/get_share_page_files_list"
    share_summary_url = f"{api_base_url}/userres/v1/get_share_summary"
    restore_share_url = f"{api_base_url}/userres/v1/restore_share"
    copy_file_url = f"{api_base_url}/userres/v1/file/copy_file"
    file_info_url = f"{api_base_url}/userres/v1/file/get_info_by_file_id"
    own_list_url = f"{api_base_url}/userres/v1/file/get_file_list"
    task_status_url = f"{api_base_url}/userres/v1/get_task_status"
    task_info_url = f"{api_base_url}/userres/v1/file/get_info_by_task_id"
    download_url = f"{api_base_url}/userres/v1/get_res_download_url"
    delete_url = f"{api_base_url}/userres/v1/file/delete_file"

    def __init__(self, transport: Any, provider: Any | None = None) -> None:
        del provider
        super().__init__()
        self.transport = transport
        self._access_token_cache: dict[str, str] = {}
        self._share_tokens: dict[tuple[str, str], str] = {}

    def _headers(self, credential: CredentialPayload | None, *, account: bool) -> dict[str, str]:
        values = credential_values(credential)
        device = _text(values.get("device_id")) or "subnotifyhub-native-device"
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Did": device,
            "Dt": "4",
            "Origin": "https://www.guangyapan.com",
            "Referer": "https://www.guangyapan.com/",
            "User-Agent": str(values.get("user_agent") or "SubNotifyHub/2"),
        }
        # A token refreshed after a 401 replaces the saved one that was rejected.
        token = _text(self._access_token_cache.get(credential_cache_key(credential)) or values.get("access_token"))
        if account and not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "guangya access token is unavailable")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def _access(self, credential: CredentialPayload | None, *, cleanup: bool = False) -> CredentialPayload | None:
        from services.netdisk_connections.native_refresh import current_native_scope

        values = credential_values(credential)
        scope = current_native_scope(credential, provider_id=self.provider_name)
        if scope is not None:
            await scope.validate(cleanup=cleanup)
            # Managed Guangya accounts use manual access credentials; a
            # historical refresh-only payload cannot rotate under a read lease.
            if not _text(values.get("access_token")):
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "guangya requires a saved access token")
            return credential
        credential_key = credential_cache_key(credential)
        if _text(values.get("access_token") or self._access_token_cache.get(credential_key)):
            return credential
        if not _text(values.get("refresh_token")):
            return credential
        async with self._credential_refresh_lock(credential):
            if not self._access_token_cache.get(credential_key):
                self._access_token_cache[credential_key] = await self._refresh_access_token(credential, lambda: self._exchange_refresh(credential))
        return credential

    async def _exchange_refresh(self, credential: CredentialPayload | None) -> CredentialPayload:
        # A rotated refresh token that is not persisted yet replaces the saved one.
        pending = self.pending_credential_update(credential) if credential is not None else None
        values = credential_values(pending or credential)
        device = _text(values.get("device_id"))
        client_id = _text(values.get("client_id")) or self.client_id_default
        raw = await request_json(
            self.transport,
            "POST",
            self.account_url,
            headers=account_center_headers(device, client_id=client_id) if device else {"Accept": "application/json", "User-Agent": "SubNotifyHub/2"},
            json={"client_id": client_id, "grant_type": "refresh_token", "refresh_token": _text(values.get("refresh_token"))},
            provider=self.provider_name,
            credential=credential,
            allow_status={400, 401},
        )
        payload = require_mapping(raw, self.provider_name)
        data = nested_data(payload, self.provider_name)
        if _text(payload.get("error")) or _text(data.get("error")):
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "guangya refresh token was rejected")
        return self._prepare_refreshed_credential(credential, data, self.provider_name)

    async def _account_json(self, method: str, url: str, credential: CredentialPayload | None, **kwargs: Any) -> object:
        headers = self._headers(credential, account=True)
        try:
            return await request_json(self.transport, method, url, headers=headers, provider=self.provider_name, credential=credential, **kwargs)
        except NetdiskRapidError as exc:
            # 401/403 is answered before the operation runs, so one replay after
            # a refresh cannot repeat a copy, restore or delete.
            if exc.code != "NATIVE_AUTH_REQUIRED" or not await self._refresh_rejected_token(credential, headers["Authorization"]):
                raise
        headers = self._headers(credential, account=True)
        return await request_json(self.transport, method, url, headers=headers, provider=self.provider_name, credential=credential, **kwargs)

    async def _refresh_rejected_token(self, credential: CredentialPayload | None, rejected: str) -> bool:
        from services.netdisk_connections.native_refresh import current_native_scope

        # Managed accounts under a read lease cannot rotate; they re-authorize.
        if credential is None or current_native_scope(credential) is not None or not _text(credential_values(credential).get("refresh_token")):
            return False
        async with self._credential_refresh_lock(credential):
            if self._headers(credential, account=True)["Authorization"] == rejected:
                token = await self._refresh_access_token(credential, lambda: self._exchange_refresh(credential))
                self._access_token_cache[credential_cache_key(credential)] = token
        return True

    async def resolve_root(self, *, share_id: str, password: str | None, credential: CredentialPayload | None) -> Mapping[str, object]:
        await self._share_access_token(share_id, password, credential)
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
        share_token = await self._share_access_token(share_id, password, credential)
        current_cursor = _cursor(cursor)
        body: dict[str, object] = {
            "pageSize": 100,
            "accessToken": share_token,
            "parentId": "" if parent_ref in {"", "0", "/", "root"} else parent_ref,
            "orderBy": 3,
            "sortType": 1,
        }
        if current_cursor > 0:
            body["cursor"] = current_cursor
        raw = await self._read_share_request(self.share_list_url, share_id, password, credential, body)
        payload = _successful_payload(raw, self.provider_name, "guangya share list was rejected")
        data = nested_data(payload, self.provider_name)
        items = data.get("list")
        if not isinstance(items, (list, tuple)):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya share file list is invalid")
        normalized = [self._normalized_share_file(item, share_id, share_token) for item in items]
        next_cursor = _next_cursor(data, current_cursor, len(items), page_size=100)
        return {"items": normalized, "next_cursor": next_cursor, "total": data.get("total")}

    async def _read_share_request(self, url, share_id, password, credential, body):
        for attempt in range(2):
            raw = await request_json(
                self.transport, "POST", url, headers=self._headers(credential, account=False), json=body, provider=self.provider_name, credential=credential
            )
            payload = require_mapping(raw, self.provider_name)
            if payload.get("code") not in (401, "401"):
                return payload
            if attempt:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "guangya share authorization remains invalid")
            key = (credential_cache_key(credential), self._share_cache_key(share_id, password))
            self._share_tokens.pop(key, None)
            body = {**body, "accessToken": await self._share_access_token(share_id, password, credential)}
        raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "guangya share authorization is invalid")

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
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "guangya source entry is unavailable")
        if bool(raw.get("is_dir")):
            raise NetdiskRapidError("NATIVE_SOURCE_NOT_FILE", "guangya source entry is a directory")
        return dict(raw)

    async def stage_download(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
        mutation_checkpoint: Any | None = None,
        **_: object,
    ) -> Mapping[str, object]:
        active, principal = await self._staging_identity(credential)
        share_id = _text(source.get("share_id") or source.get("shareId"))
        file_id = _text(source.get("id") or source.get("entry_ref") or source.get("file_id"))
        if not share_id or not file_id:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "guangya share file metadata is incomplete")
        parent_id = self._temporary_parent_id(active)
        owner = await self._share_owner(share_id, active)
        own_share = owner == principal
        if own_share:
            await self._verify_self_share(source, file_id, parent_id, active)
            url = self.copy_file_url
            body = {"fileIds": [file_id], "parentId": parent_id}
        else:
            share_token = _text(source.get("share_access_token")) or await self._share_access_token(share_id, password, active)
            url = self.restore_share_url
            body = {"accessToken": share_token, "fileIds": [file_id], "parentId": parent_id}
        if mutation_checkpoint is not None:
            await mutation_checkpoint(operation="copy" if own_share else "restore", source_file_id=file_id, parent_id=parent_id)
        raw = await self._account_json("POST", url, active, json=body)
        payload = _successful_payload(raw, self.provider_name, "guangya staging was rejected", allow_codes=None if own_share else {219})
        data = nested_data(payload, self.provider_name)
        staged_id = _text(data.get("fileId") or data.get("file_id"))
        task_id = _text(data.get("taskId") or data.get("task_id"))
        if task_id:
            await self._wait_task(task_id, active)
            if not own_share:
                staged_id = await self._task_file_id(task_id, active)
        if not staged_id and not (own_share and task_id):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya staging did not return a new file")
        if own_share:
            staged_id = await self._copied_file_id(source, file_id, parent_id, active, receipt_file_id=staged_id)
        if staged_id in {file_id, parent_id, "0"}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya staged file is not a new copy")
        return {"file_id": staged_id}

    async def _staging_identity(self, credential):
        active = await self._access(credential)
        principal = active.principal_key if active is not None else None
        if active is not None and not principal:
            try:
                identity = await self._account_json("GET", "https://account.guangyapan.com/v1/user/me", active)
            except NetdiskRapidError as exc:
                if exc.code == "NATIVE_AUTH_REQUIRED":
                    raise
                raise NetdiskRapidError("ACCOUNT_PRINCIPAL_MISMATCH", "guangya account identity could not be verified") from exc
            payload = require_mapping(identity, self.provider_name)
            if payload.get("error") or payload.get("error_code") or payload.get("state") is False:
                raise NetdiskRapidError("ACCOUNT_PRINCIPAL_MISMATCH", "guangya account identity was rejected")
            data = nested_data(payload, self.provider_name)
            principal = data.get("sub")
            if isinstance(principal, str) and principal and principal == principal.strip():
                active = replace(active, principal_key=principal)
        if not isinstance(principal, str) or not principal or principal != principal.strip():
            raise NetdiskRapidError("ACCOUNT_PRINCIPAL_MISMATCH", "guangya staging requires a verified account identity")
        return active, principal

    async def _share_owner(self, share_id: str, credential: CredentialPayload | None) -> str:
        headers = self._headers(None, account=False)
        raw = await request_json(
            self.transport,
            "POST",
            self.share_summary_url,
            headers=headers,
            json={"shareId": share_id},
            provider=self.provider_name,
            credential=credential,
        )
        payload = _successful_payload(raw, self.provider_name, "guangya share author is unavailable")
        data = payload.get("data")
        owner = data.get("userId") if isinstance(data, Mapping) else None
        if not isinstance(owner, str) or not owner or owner != owner.strip():
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya share author is invalid")
        return owner

    async def _file_info(self, file_id: str, credential: CredentialPayload | None) -> Mapping[str, object]:
        raw = await self._account_json("POST", self.file_info_url, credential, json={"fileId": file_id})
        payload = _successful_payload(raw, self.provider_name, "guangya account file lookup was rejected")
        return require_mapping(payload.get("data"), self.provider_name)

    async def _verify_self_share(
        self,
        source: Mapping[str, object],
        file_id: str,
        parent_id: str,
        credential: CredentialPayload | None,
    ) -> None:
        if parent_id in {"0", "/", "root", file_id}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya temporary directory is not isolated")
        original = await self._file_info(file_id, credential)
        original_parent = original.get("parentId")
        if not _matches_file(original, file_id, source) or not isinstance(original_parent, str) or not original_parent:
            raise NetdiskRapidError("NATIVE_SOURCE_METADATA_CHANGED", "guangya original file metadata does not match")
        if original_parent == parent_id:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya temporary directory contains the original file")
        directory = await self._file_info(parent_id, credential)
        if directory.get("fileId") != parent_id or type(directory.get("resType")) not in (int, str) or directory.get("resType") not in (2, "2"):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya temporary directory metadata does not match")
        if await self._own_directory_files(parent_id, credential):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya temporary directory is not provably empty")

    async def _own_directory_files(self, parent_id: str, credential: CredentialPayload | None) -> tuple[Mapping[str, object], ...]:
        raw = await self._account_json(
            "POST", self.own_list_url, credential, json={"parentId": parent_id, "page": 0, "pageSize": 2, "orderBy": 3, "sortType": 1}
        )
        payload = _successful_payload(raw, self.provider_name, "guangya temporary directory list was rejected")
        data = payload.get("data")
        if isinstance(data, Mapping) and not data and payload.get("msg") == "success":
            return ()
        entries = data.get("list") if isinstance(data, Mapping) else None
        # The account endpoint is page/total based. A cursor is optional, but
        # contradictory continuation fields cannot prove this isolated result.
        complete = (
            isinstance(data, Mapping)
            and isinstance(entries, list)
            and len(entries) <= 2
            and all(isinstance(item, Mapping) for item in entries)
            and type(data.get("total")) in (int, str)
            and data["total"] in (len(entries), str(len(entries)))
            and all(key not in data or data[key] is False for key in ("hasMore", "has_more"))
            and all(key not in data or (type(data[key]) in (int, str) and data[key] in (0, "0")) for key in ("cursor", "nextCursor", "next_cursor"))
        )
        if not complete:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya temporary directory listing is incomplete")
        return tuple(entries)

    async def _copied_file_id(
        self,
        source: Mapping[str, object],
        original_id: str,
        parent_id: str,
        credential: CredentialPayload | None,
        *,
        receipt_file_id: str,
    ) -> str:
        entries = await self._own_directory_files(parent_id, credential)
        if len(entries) != 1:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya copied file is not isolated")
        candidate = entries[0]
        file_id = candidate.get("fileId")
        if (
            not isinstance(file_id, str)
            or not file_id
            or file_id != file_id.strip()
            or file_id in {original_id, parent_id, "0"}
            or (receipt_file_id and receipt_file_id != file_id)
            or not _matches_file(candidate, file_id, source)
            or candidate.get("parentId") != parent_id
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya copied file metadata does not match")
        saved = await self._file_info(file_id, credential)
        if not _matches_file(saved, file_id, source) or saved.get("parentId") != parent_id:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya copied file detail does not match")
        repeated = await self._own_directory_files(parent_id, credential)
        if len(repeated) != 1 or not _matches_file(repeated[0], file_id, source) or repeated[0].get("parentId") != parent_id:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "guangya copied file identity changed")
        return file_id

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        del password
        active = await self._access(credential)
        file_id = _text(source.get("entry_ref") or source.get("file_id") or source.get("id"))
        if not file_id:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "guangya staged file metadata is incomplete")
        raw = await self._account_json("POST", self.download_url, active, json={"fileId": file_id})
        payload = _successful_payload(raw, self.provider_name, "guangya staged file download was rejected")
        data = nested_data(payload, self.provider_name)
        url = _text(data.get("signedURL") or data.get("downloadUrl") or data.get("download_url"))
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "guangya staged file download URL is unavailable")
        return {"url": url, "headers": {"Referer": "https://www.guangyapan.com/"}}

    async def delete_temp_resource(
        self,
        *,
        file_id: str,
        credential: CredentialPayload | None,
        **_: object,
    ) -> None:
        active = await self._access(credential, cleanup=True)
        target = _text(file_id)
        if not target:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "guangya temporary file id is invalid")
        raw = await self._account_json("POST", self.delete_url, active, json={"fileIds": [target]}, cleanup=True)
        payload = _successful_payload(raw, self.provider_name, "guangya temporary file deletion was rejected")
        data = nested_data(payload, self.provider_name)
        task_id = _text(data.get("taskId") or data.get("task_id"))
        if task_id:
            await self._wait_task(task_id, active, cleanup=True)

    async def _share_access_token(self, share_id: str, password: str | None, credential: CredentialPayload | None) -> str:
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        if scope is not None:
            await scope.validate()
        key = (credential_cache_key(credential), self._share_cache_key(share_id, password))
        token = self._share_tokens.get(key)
        if token:
            return token
        raw = await request_json(
            self.transport,
            "POST",
            self.share_access_token_url,
            headers=self._headers(credential, account=False),
            json={"shareId": share_id, "code": password or ""},
            provider=self.provider_name,
            credential=credential,
        )
        payload = _successful_payload(raw, self.provider_name, "guangya share access was rejected")
        data = nested_data(payload, self.provider_name)
        token = _text(data.get("accessToken") or data.get("access_token"))
        if not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "guangya share access token is unavailable")
        self._share_tokens[key] = token
        return token

    async def _wait_task(self, task_id: str, credential: CredentialPayload | None, *, cleanup: bool = False) -> None:
        for attempt in range(20):
            raw = await self._account_json("POST", self.task_status_url, credential, json={"taskId": task_id}, cleanup=cleanup)
            payload = _successful_payload(raw, self.provider_name, "guangya task status was rejected")
            data = nested_data(payload, self.provider_name)
            status = data.get("status")
            if status == 2:
                detail = data.get("detail")
                if detail is not None and (
                    not isinstance(detail, Mapping)
                    or detail.get("code") is not None
                    and not (type(detail.get("code")) in (int, str) and detail["code"] in (0, "0"))
                ):
                    raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya background task reported an error")
                return
            if status in {-1, 3, "-1", "3"}:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya background task failed")
            if attempt < 19:
                await asyncio.sleep(0.5)
        raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "guangya background task timed out")

    async def _task_file_id(self, task_id: str, credential: CredentialPayload | None) -> str:
        raw = await self._account_json("POST", self.task_info_url, credential, json={"taskId": task_id})
        payload = _successful_payload(raw, self.provider_name, "guangya staged file lookup was rejected")
        data = nested_data(payload, self.provider_name)
        file_id = _text(data.get("fileId") or data.get("file_id"))
        if not file_id:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya staged file lookup is incomplete")
        return file_id

    def _normalized_share_file(self, item: object, share_id: str, share_token: str) -> dict[str, object]:
        if not isinstance(item, Mapping):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya share file entry is invalid")
        file_id = _text(item.get("fileId") or item.get("id"))
        name = _text(item.get("fileName") or item.get("name"))
        if not file_id or not name:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya share file entry is incomplete")
        return {
            "id": file_id,
            "name": name,
            "size": _non_negative_int(item.get("fileSize") if "fileSize" in item else item.get("size")),
            "is_dir": item.get("resType") in {2, "2"} or bool(item.get("is_dir")),
            "share_id": share_id,
            "share_access_token": share_token,
        }

    def _temporary_parent_id(self, credential: CredentialPayload | None) -> str:
        values = credential_values(credential)
        parent_id = _text(values.get("temp_dir_id") or values.get("temporary_dir_id"))
        if not parent_id:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED", "guangya temporary directory is not configured")
        return parent_id

    @staticmethod
    def _share_cache_key(share_id: str, password: str | None) -> str:
        return hashlib.sha256(f"{share_id}\x00{password or ''}".encode("utf-8")).hexdigest()


def _successful_payload(raw: object, provider: str, message: str, *, allow_codes: set[int] | None = None) -> Mapping[str, object]:
    payload = require_mapping(raw, provider)
    code = payload.get("code")
    msg = payload.get("msg", "")
    msg = msg.strip().lower() if isinstance(msg, str) else None
    allowed = {0, *(allow_codes or set())}
    explicit = type(code) in (int, str) and code in allowed | {str(value) for value in allowed}
    legacy = code is None and msg in ("success", "ok")
    for envelope in (payload, payload.get("data")):
        if isinstance(envelope, Mapping) and (
            envelope.get("success") is False
            or envelope.get("ok") is False
            or any(envelope.get(key) not in (None, "", False, 0, [], {}) for key in ("error", "errors", "error_code", "errorCode"))
        ):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", message)
    if not (explicit or legacy) or msg not in ("", "success", "ok"):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", message)
    return payload


def _matches_file(info: Mapping[str, object], file_id: str, source: Mapping[str, object]) -> bool:
    size = info.get("fileSize")
    expected_size = source.get("size")
    return (
        info.get("fileId") == file_id
        and info.get("fileName") == source.get("name")
        and type(size) in (int, str)
        and str(size).isdigit()
        and type(expected_size) is int
        and expected_size >= 0
        and int(size) == expected_size
        and type(info.get("resType")) in (int, str)
        and info.get("resType") in (1, "1")
        and not source.get("is_dir")
    )


def _cursor(value: str | None) -> int:
    if value in (None, ""):
        return 0
    try:
        cursor = int(str(value))
    except (TypeError, ValueError):
        raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "guangya listing cursor is invalid") from None
    if cursor < 0:
        raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "guangya listing cursor is invalid")
    return cursor


def _next_cursor(data: Mapping[str, object], current: int, item_count: int, *, page_size: int) -> str | None:
    total = data.get("total")
    next_value = data.get("cursor")
    try:
        candidate = int(next_value)
    except (TypeError, ValueError):
        candidate = 0
    if candidate > current and item_count >= page_size:
        return str(candidate)
    if isinstance(total, int) and item_count + current < total and item_count >= page_size:
        return str(current + item_count)
    return None


def _non_negative_int(value: object) -> int:
    if isinstance(value, bool):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya share file size is invalid")
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya share file size is invalid") from None
    if result < 0:
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "guangya share file size is invalid")
    return result


def account_center_headers(device_id: str, *, client_id: str = GuangyaWireClient.client_id_default) -> dict[str, str]:
    """账号中心按设备签发令牌：扫码登录与续期都带同一组设备头。"""

    return {
        "Accept": "application/json",
        "X-Client-Id": client_id,
        "X-Device-Id": device_id,
        "X-Device-Sign": f"wdi10.{device_id}",
        "X-SDK-Version": "9.0.2",
        "X-Protocol-Version": "301",
        "Origin": "https://www.guangyapan.com",
        "Referer": "https://www.guangyapan.com/",
    }


def _text(value: object) -> str:
    return str(value or "").strip()


__all__ = ["GuangyaWireClient", "account_center_headers"]
