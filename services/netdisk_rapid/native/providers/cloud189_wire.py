from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError

from .wire import credential_cache_key, credential_values, find_entry, maybe_await, request_json, require_mapping

_DOWNLOAD_HOSTS = {".189.cn", ".cloud189.cn", ".ctyunapi.cn", ".ctyunxs.cn"}


class Cloud189WireClient:
    provider_name = "cloud189"
    share_info_url = "https://cloud.189.cn/api/open/share/getShareInfoByCodeV2.action"
    access_code_url = "https://cloud.189.cn/api/open/share/checkAccessCode.action"
    share_list_url = "https://cloud.189.cn/api/open/share/listShareDir.action"
    share_download_url = "https://cloud.189.cn/api/portal/getNewVlcVideoPlayUrl.action"

    def __init__(self, transport: Any, provider: Any | None = None) -> None:
        del provider
        self.transport = transport
        self._share_metadata: dict[tuple[str, str, str], dict[str, str]] = {}

    def _headers(self, credential: CredentialPayload | None) -> dict[str, str]:
        values = credential_values(credential)
        headers = {"Accept": "application/json;charset=UTF-8", "Referer": "https://cloud.189.cn/", "User-Agent": "SubNotifyHub/2"}
        cookie = str(values.get("cookie") or "").strip()
        session_key = str(values.get("session_key") or "").strip()
        if cookie:
            headers["Cookie"] = cookie
        if session_key:
            headers["SessionKey"] = session_key
        return headers

    def _cookie_headers(self, credential: CredentialPayload | None) -> dict[str, str]:
        headers = self._headers(credential)
        if not str(headers.get("Cookie") or "").strip():
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "cloud189 account cookie is unavailable")
        return headers

    async def resolve_root(self, *, share_id: str, password: str | None, credential: CredentialPayload | None) -> Mapping[str, object]:
        await self._share_info(share_id, password, credential)
        return {"entry_ref": "0", "entry_path": "/", "is_dir": True}

    async def _share_info(self, share_id: str, password: str | None, credential: CredentialPayload | None) -> dict[str, str]:
        cache_key = (credential_cache_key(credential), share_id, password or "")
        metadata = self._share_metadata.get(cache_key)
        if metadata is not None:
            return metadata
        raw = await request_json(
            self.transport,
            "GET",
            self.share_info_url,
            headers=self._headers(credential),
            params={"shareCode": share_id},
            provider=self.provider_name,
        )
        payload = require_mapping(raw, self.provider_name)
        metadata = {
            "file_id": str(payload.get("fileId") or "").strip(),
            "share_id": str(payload.get("shareId") or "").strip(),
            "share_mode": str(payload.get("shareMode") or "").strip(),
            "is_folder": str(payload.get("isFolder") if payload.get("isFolder") is not None else "").strip().lower(),
        }
        if not metadata["file_id"]:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 share metadata is invalid")
        if not metadata["share_id"] or metadata["share_id"] == "0":
            if not password:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "cloud189 share access code is required")
            access_raw = await request_json(
                self.transport,
                "GET",
                self.access_code_url,
                headers=self._headers(credential),
                params={"shareCode": share_id, "accessCode": password},
                provider=self.provider_name,
            )
            access_payload = require_mapping(access_raw, self.provider_name)
            metadata["share_id"] = str(access_payload.get("shareId") or "").strip()
        if not metadata["share_id"]:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "cloud189 share id is unavailable")
        self._share_metadata[cache_key] = metadata
        return metadata

    async def list_share(
        self,
        *,
        share_id: str,
        parent_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        cursor: str | None = None,
    ) -> Mapping[str, object]:
        page = int(cursor) if cursor and str(cursor).isdigit() else 1
        if page < 1:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "cloud189 listing cursor is invalid")
        metadata = await self._share_info(share_id, password, credential)
        params = {
            "pageSize": "60",
            "pageNum": str(page),
            "fileId": metadata["file_id"] if parent_ref in {"", "0", "/", "root"} else parent_ref,
            "shareDirFileId": metadata["file_id"] if parent_ref in {"", "0", "/", "root"} else parent_ref,
            "isFolder": metadata["is_folder"] or "true",
            "shareId": metadata["share_id"],
            "shareMode": metadata["share_mode"] or "3",
            "iconOption": "5",
            "orderBy": "filename",
            "descending": "false",
            "accessCode": password or "",
        }
        raw = await request_json(self.transport, "GET", self.share_list_url, headers=self._headers(credential), params=params, provider=self.provider_name)
        payload = require_mapping(raw, self.provider_name)
        if payload.get("res_code") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 share list response rejected")
        listing = payload.get("fileListAO")
        if not isinstance(listing, Mapping):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 share list is invalid")
        normalized: list[dict[str, object]] = []
        folders = listing.get("folderList") or []
        files = listing.get("fileList") or []
        if not isinstance(folders, (list, tuple)) or not isinstance(files, (list, tuple)):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 file entries are invalid")
        for item, is_dir in (*[(item, True) for item in folders], *[(item, False) for item in files]):
            if not isinstance(item, Mapping):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 file entry is invalid")
            file_id = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if not file_id or not name:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 file entry is incomplete")
            normalized.append({"id": file_id, "name": name, "size": item.get("size", 0), "is_dir": is_dir, "share_id": share_id, "md5": item.get("md5")})
        count = listing.get("count")
        next_cursor = str(page + 1) if len(normalized) >= 60 or (isinstance(count, int) and count > page * 60) else None
        return {"items": normalized, "next_cursor": next_cursor, "total": count}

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
        if raw is not None:
            return dict(raw)
        raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "cloud189 source entry is unavailable")

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        share_code = str(source.get("share_id") or source.get("shareCode") or "").strip()
        file_id = str(source.get("entry_ref") or source.get("file_id") or source.get("id") or "").strip()
        if not share_code or not file_id:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "cloud189 share file metadata is incomplete")
        if not str(credential_values(credential).get("cookie") or "").strip():
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "cloud189 direct download requires an account cookie")
        metadata = await self._share_info(share_code, password, credential)
        raw = await request_json(
            self.transport,
            "GET",
            self.share_download_url,
            headers=self._cookie_headers(credential),
            params={"shareId": metadata["share_id"], "fileId": file_id, "dt": "1", "type": "4"},
            provider=self.provider_name,
        )
        payload = require_mapping(raw, self.provider_name)
        normal = payload.get("normal")
        data = normal if isinstance(normal, Mapping) else payload.get("data") if isinstance(payload.get("data"), Mapping) else payload
        url = str(data.get("url") or data.get("downloadUrl") or data.get("download_url") or "").strip()
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "cloud189 share download URL is unavailable")
        url = await self._resolve_location(url, credential=credential, params={"shareId": metadata["share_id"], "fileId": file_id, "dt": "1", "type": "4"})
        return {"url": url, "headers": {"User-Agent": "SubNotifyHub/2", "Referer": "https://cloud.189.cn/"}}

    async def _resolve_location(self, url, *, credential=None, params=None):
        from .generic import _allowed_download_host

        url = str(url).replace("&amp;", "&")
        if url.startswith("http://"):
            url = "https://" + url[7:]
        _allowed_download_host(url, _DOWNLOAD_HOSTS)
        headers = {"User-Agent": "SubNotifyHub/2"}
        # Only the official portal receives an account Cookie.
        if credential is not None and urlsplit(url).hostname == "cloud.189.cn":
            headers.update(self._cookie_headers(credential))
        response = await maybe_await(self.transport.get(url, headers=headers, params=params, follow_redirects=False))
        status = getattr(response, "status_code", None)
        if status in {301, 302, 303, 307, 308}:
            location = response.headers.get("Location")
            if not location:
                raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "cloud189 original file redirect is missing")
            result = urljoin(url, location)
            _allowed_download_host(result, _DOWNLOAD_HOSTS)
            return result
        if status == 200:
            content_type = str(response.headers.get("Content-Type") or "").lower()
            if "text/html" in content_type or "json" in content_type:
                raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "cloud189 original file link returned a portal response")
            return url
        raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "cloud189 original file link was rejected")

    def _signature_headers(self, credential, method, url):
        values = credential_values(credential)
        key = str(values.get("session_key") or "").strip()
        secret = str(values.get("session_secret") or "").strip()
        if not key or not secret:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "cloud189 staging requires session key and secret")
        date = format_datetime(datetime.now(UTC), usegmt=True)
        material = f"SessionKey={key}&Operate={method}&RequestURI={urlsplit(url).path}&Date={date}"
        signature = hmac.new(secret.encode(), material.encode(), hashlib.sha1).hexdigest().upper()
        return {
            "Accept": "application/json;charset=UTF-8",
            "User-Agent": "SubNotifyHub/2",
            "Date": date,
            "SessionKey": key,
            "Signature": signature,
            "X-Request-ID": str(uuid.uuid4()),
        }

    async def _account_request(self, method, path, credential, *, params=None, data=None, cleanup=False, allow_missing=False):
        url = "https://api.cloud.189.cn" + path
        suffix = {"clientType": "TELEPC", "version": "7.2.4.0", "channelId": "web_cloud.189.cn"}
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        cleanup = cleanup or bool(scope is not None and scope.cleanup_only)
        raw = await request_json(
            self.transport,
            method,
            url,
            headers=self._signature_headers(credential, method, url),
            params={**suffix, **(params or {})},
            data=data,
            provider=self.provider_name,
            credential=credential,
            cleanup=cleanup,
            allow_status={400, 404} if allow_missing and method == "GET" else None,
        )
        result = require_mapping(raw, self.provider_name)
        if (
            allow_missing
            and method == "GET"
            and result.get("res_code") == "FileNotFound"
            and result.get("errorCode") in (None, "", "FileNotFound")
            and result.get("error_code") in (None, "", "FileNotFound")
        ):
            return result
        if (
            result.get("res_code") not in (None, 0, "0")
            or result.get("errorCode") not in (None, "", 0, "0")
            or result.get("error_code") not in (None, "", 0, "0")
        ):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 account request was rejected")
        return result

    async def saved_context(self, credential):
        parent = str(credential_values(credential).get("temp_dir_id") or "").strip()
        if not parent or parent in {"0", "-11"}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED", "cloud189 staging requires an explicit temporary directory")
        result = await self._account_request("GET", "/getUserInfo.action", credential)
        principal = str(result.get("userId") or "").strip()
        if not principal:
            user_md5 = str(result.get("uMd5") or "").strip()
            if len(user_md5) == 32 and all(char in "0123456789abcdefABCDEF" for char in user_md5):
                principal = user_md5.upper()
        if not principal or principal == "0":
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "cloud189 account identity is unavailable")
        expected = getattr(credential, "principal_key", None)
        if expected and expected != principal:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "cloud189 account identity changed")
        return {"principal": principal, "parent_id": parent}

    async def create_saved_folder(self, state, credential):
        result = await self._account_request(
            "POST", "/createFolder.action", credential, params={"folderName": state["folder_name"], "relativePath": "", "parentFolderId": state["parent_id"]}
        )
        folder_id = str(result.get("id") or "").strip()
        if not folder_id or folder_id in {state["parent_id"], "0"}:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "cloud189 folder receipt is invalid")
        return folder_id

    async def copy_shared_file(self, state, password, credential):
        share = await self._share_info(state["share_id"], password, credential)
        infos = [{"fileId": state["source_file_id"], "fileName": state["name"], "isFolder": 0}]
        result = await self._account_request(
            "POST",
            "/batch/createBatchTask.action",
            credential,
            data={
                "type": "SHARE_SAVE",
                "taskInfos": json.dumps(infos, separators=(",", ":")),
                "targetFolderId": state["folder_id"],
                "shareId": share["share_id"],
            },
        )
        task_id = str(result.get("taskId") or "").strip()
        if not task_id:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "cloud189 share save task receipt is missing")
        return {"task_id": task_id}

    async def poll_saved_copy(self, state, credential):
        await self._poll_batch("SHARE_SAVE", state["receipt"]["task_id"], credential)

    async def _poll_batch(self, task_type, task_id, credential, *, cleanup=False):
        for attempt in range(8):
            result = await self._account_request(
                "POST", "/batch/checkBatchTask.action", credential, data={"type": task_type, "taskId": task_id}, cleanup=cleanup
            )
            status = result.get("taskStatus")
            if status in (2, "2"):
                raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CONFLICT", "cloud189 batch task has an object conflict")
            if status in (4, "4"):
                if result.get("failedCount") not in (None, 0, "0") or result.get("skipCount") not in (None, 0, "0"):
                    raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "cloud189 batch task did not complete all objects")
                return
            if status not in (1, "1", 3, "3"):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 batch task status is invalid")
            if attempt < 7:
                await asyncio.sleep(0.25)
        raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "cloud189 batch task has not completed")

    async def list_saved_files(self, state, credential):
        result = await self._account_request(
            "GET",
            "/listFiles.action",
            credential,
            params={
                "folderId": state["folder_id"],
                "fileType": "0",
                "mediaAttr": "0",
                "iconOption": "5",
                "pageNum": "1",
                "pageSize": "1000",
                "recursive": "0",
                "orderBy": "filename",
                "descending": "false",
            },
        )
        listing = result.get("fileListAO")
        if (
            not isinstance(listing, Mapping)
            or not isinstance(listing.get("fileList"), list)
            or not isinstance(listing.get("folderList"), list)
            or int(listing.get("count", 0)) >= 1000
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "cloud189 saved folder listing is incomplete")
        items = []
        for is_dir, entries in ((False, listing["fileList"]), (True, listing["folderList"])):
            for item in entries:
                if not isinstance(item, Mapping):
                    raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "cloud189 saved metadata is invalid")
                items.append(
                    {
                        "id": str(item.get("id") or ""),
                        "parent_id": state["folder_id"],
                        "name": item.get("name"),
                        "size": int(item.get("size", 0)),
                        "md5": item.get("md5"),
                        "is_dir": is_dir,
                    }
                )
        return items

    async def get_saved_download_url(self, state, file_id, credential):
        result = await self._account_request("GET", "/getFileDownloadUrl.action", credential, params={"fileId": file_id, "dt": "3", "flag": "1"})
        url = str(result.get("fileDownloadUrl") or "").strip()
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "cloud189 saved file download URL is unavailable")
        return {"url": await self._resolve_location(url), "headers": {"User-Agent": "SubNotifyHub/2"}}

    async def _delete_saved_object(self, file_id, name, is_folder, credential):
        result = await self._account_request(
            "POST",
            "/batch/createBatchTask.action",
            credential,
            data={"type": "DELETE", "taskInfos": json.dumps([{"fileId": file_id, "fileName": name, "isFolder": is_folder}], separators=(",", ":"))},
            cleanup=True,
        )
        task_id = str(result.get("taskId") or "").strip()
        if not task_id:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "cloud189 deletion receipt is missing")
        await self._poll_batch("DELETE", task_id, credential, cleanup=True)

    async def delete_saved_file(self, state, file_id, credential):
        await self._delete_saved_object(file_id, state["name"], 0, credential)

    async def delete_saved_folder(self, state, credential):
        await self._delete_saved_object(state["folder_id"], state["folder_name"], 1, credential)

    async def recover_saved_deletion(self, state, file_id, credential):
        phase = state.get("delete_phase")
        if phase == "file_requested":
            path, params = "/getFileInfo.action", {"fileId": file_id}
        elif phase == "folder_requested":
            path, params = "/listFiles.action", {"folderId": state["folder_id"], "pageNum": "1", "pageSize": "1", "fileType": "0"}
        else:
            return None
        result = await self._account_request("GET", path, credential, params=params, cleanup=True, allow_missing=True)
        if result.get("res_code") == "FileNotFound":
            return "file_deleted" if phase == "file_requested" else "folder_deleted"
        return None


__all__ = ["Cloud189WireClient"]
