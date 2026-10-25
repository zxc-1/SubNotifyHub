from __future__ import annotations

import asyncio
from collections.abc import Mapping
from urllib.parse import parse_qs, urlsplit

from services.netdisk_rapid.errors import NetdiskRapidError

from .wire import credential_cache_key, credential_values, request_json, require_mapping


class AliyunSavedFileWire:
    """Authenticated-drive operations; share metadata stays in AliyunWireClient."""

    own_user_url = "https://api.alipan.com/v2/user/get"
    create_folder_url = "https://api.alipan.com/adrive/v2/file/createWithFolders"
    own_list_url = "https://api.alipan.com/adrive/v3/file/list"
    own_file_url = "https://api.alipan.com/v2/file/get"
    own_download_url = "https://api.alipan.com/v2/file/get_download_url"
    batch_url = "https://api.alipan.com/adrive/v4/batch"
    copy_poll_attempts = 6
    copy_poll_interval_seconds = 1

    async def _saved_headers(self, credential, *, cleanup=False):
        if cleanup:
            # A cleanup scope may outlive the transfer or account being disabled.
            # Only its saved access token is permitted; never rotate here.
            access = str(credential_values(credential).get("access_token") or "").strip()
            if not access:
                access = self._access_token_cache.get(credential_cache_key(credential), "")
            if not access:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "aliyun cleanup requires a saved access token")
        else:
            access = await self._access_token(credential)
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {access}",
            "X-Canary": "client=web,app=adrive,version=v2.3.1",
            "User-Agent": "SubNotifyHub/2",
        }

    async def _saved_request(self, url, body, credential, *, cleanup=False, headers=None, allow_status=None):
        raw = await request_json(
            self.transport,
            "POST",
            url,
            headers=headers or await self._saved_headers(credential, cleanup=cleanup),
            json=body,
            provider=self.provider_name,
            credential=credential,
            cleanup=cleanup,
            allow_status=allow_status,
        )
        return require_mapping(raw, self.provider_name)

    async def own_drive(self, credential, *, cleanup=False):
        expected = getattr(credential, "principal_key", None)
        raw = successful(await self._saved_request(self.own_user_url, {}, credential, cleanup=cleanup))
        principal = identifier(raw.get("user_id"))
        if expected and principal != expected:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "aliyun account identity changed")
        return identifier(raw.get("resource_drive_id") or raw.get("default_drive_id")), principal

    async def create_temp_folder(self, state, credential):
        raw = successful(
            await self._saved_request(
                self.create_folder_url,
                {"drive_id": state["drive_id"], "parent_file_id": "root", "name": state["folder_name"], "type": "folder", "check_name_mode": "refuse"},
                credential,
            )
        )
        if raw.get("exist") not in (None, False):
            raise recovery_required()
        folder_id = identifier(raw.get("file_id"))
        expected = {"drive_id": state["drive_id"], "parent_file_id": "root", "name": state["folder_name"], "type": "folder"}
        # Creation may return only a receipt. Persist its ID before the caller
        # fetches and strictly validates the complete folder metadata.
        if (
            folder_id in ("root", state["source_file_id"])
            or any(key in raw and raw[key] != value for key, value in expected.items())
            or raw.get("trashed") is True
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "aliyun temporary directory receipt changed")
        return folder_id

    async def _saved_batch(self, endpoint, body, credential, *, cleanup=False, share_token=None, before_write=None):
        headers = await self._saved_headers(credential, cleanup=cleanup)
        if share_token:
            headers["x-share-token"] = share_token
        if before_write is not None:
            await before_write()
        raw = successful(
            await self._saved_request(
                self.batch_url,
                {
                    "requests": [{"body": body, "headers": {"Content-Type": "application/json"}, "id": "0", "method": "POST", "url": endpoint}],
                    "resource": "file",
                },
                credential,
                cleanup=cleanup,
                headers=headers,
            )
        )
        rows = raw.get("responses")
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], Mapping) or rows[0].get("id") != "0":
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun batch response is invalid")
        row = rows[0]
        status = row.get("status")
        if not isinstance(status, int) or isinstance(status, bool):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun batch response status is invalid")
        body = row.get("body", {})
        if not isinstance(body, Mapping):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun batch response body is invalid")
        return status, body

    async def copy_shared_file(self, state, password, credential):
        token = await self._share_token(state["share_id"], password, credential)
        status, body = await self._saved_batch(
            "/file/copy",
            {
                "file_id": state["source_file_id"],
                "share_id": state["share_id"],
                "to_drive_id": state["drive_id"],
                "to_parent_file_id": state["folder_id"],
                "auto_rename": False,
                "overwrite": False,
            },
            credential,
            share_token=token,
        )
        if status not in (200, 201, 202):
            raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "aliyun share copy was rejected")
        successful(body)
        if body.get("drive_id") not in (None, state["drive_id"]):
            raise recovery_required()
        file_id = identifier(body.get("file_id")) if body.get("file_id") else None
        if file_id in (state["source_file_id"], state["folder_id"], "root"):
            raise recovery_required()
        async_id = identifier(body.get("async_task_id")) if body.get("async_task_id") else None
        if not file_id and not async_id:
            raise recovery_required()
        return file_id, async_id

    async def poll_saved_copy(self, state, credential, *, cleanup=False):
        for attempt in range(self.copy_poll_attempts):
            status, raw = await self._saved_batch("/async_task/get", {"async_task_id": state["async_task_id"]}, credential, cleanup=cleanup)
            if status != 200 or raw.get("async_task_id") != state["async_task_id"]:
                raise recovery_required()
            successful(raw)
            if raw.get("state") == "Succeed":
                return
            if raw.get("state") not in {"Running", "Pending"}:
                raise recovery_required()
            if attempt + 1 < self.copy_poll_attempts:
                await asyncio.sleep(self.copy_poll_interval_seconds)
        raise recovery_required()

    async def get_saved_file(self, state, file_id, credential, *, cleanup=False):
        raw = await self._saved_request(self.own_file_url, {"drive_id": state["drive_id"], "file_id": file_id}, credential, cleanup=cleanup, allow_status={404})
        if raw.get("code") == "NotFound.FileId":
            return None
        return successful(raw)

    async def validate_saved_folder(self, state, credential, *, cleanup=False):
        raw = await self.get_saved_file(state, state["folder_id"], credential, cleanup=cleanup)
        if raw is None:
            raise recovery_required()
        validate_folder(raw, state)

    async def find_saved_copy(self, state, credential, *, cleanup=False):
        await self.validate_saved_folder(state, credential, cleanup=cleanup)
        if state.get("async_task_id"):
            await self.poll_saved_copy(state, credential, cleanup=cleanup)
        raw = successful(
            await self._saved_request(
                self.own_list_url,
                {"drive_id": state["drive_id"], "parent_file_id": state["folder_id"], "limit": 2, "marker": "", "order_by": "name", "order_direction": "ASC"},
                credential,
                cleanup=cleanup,
            )
        )
        rows = raw.get("items")
        if raw.get("next_marker") or not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], Mapping):
            raise recovery_required()
        return validate_saved_file(rows[0], state)

    async def verify_saved_copy(self, state, file_id, credential, *, cleanup=False):
        raw = await self.get_saved_file(state, file_id, credential, cleanup=cleanup)
        if raw is None or raw.get("trashed") is True:
            if cleanup:
                return False
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_FOUND", "aliyun saved file is unavailable")
        await self.validate_saved_folder(state, credential, cleanup=cleanup)
        validate_saved_file(raw, state, expected_id=file_id)
        return True

    async def get_saved_download_url(self, state, file_id, credential):
        validate_principal(state, credential)
        await self.verify_saved_copy(state, file_id, credential)
        raw = successful(await self._saved_request(self.own_download_url, {"drive_id": state["drive_id"], "file_id": file_id, "expire_sec": 600}, credential))
        url = raw.get("url") or raw.get("download_url")
        if (
            not isinstance(url, str)
            or not url
            or any(key.casefold() in {"x-oss-process", "image_process", "image_process_style"} for key in parse_qs(urlsplit(url).query))
        ):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "aliyun original file download URL is unavailable")
        return {"url": url, "headers": {"Referer": "https://www.alipan.com/"}}

    async def trash_saved_file(self, state, file_id, credential, *, before_write):
        validate_principal(state, credential)
        if not await self.verify_saved_copy(state, file_id, credential, cleanup=True):
            return
        status, body = await self._saved_batch(
            "/recyclebin/trash", {"drive_id": state["drive_id"], "file_id": file_id}, credential, cleanup=True, before_write=before_write
        )
        if status == 404 and body.get("code") == "NotFound.FileId":
            return
        if status not in (200, 204):
            raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "aliyun temporary file recycle was rejected")
        successful(body)

    async def validate_empty_saved_folder(self, state, credential):
        raw = await self.get_saved_file(state, state["folder_id"], credential, cleanup=True)
        if raw is None or raw.get("trashed") is True:
            return False
        validate_folder(raw, state)
        listing = successful(
            await self._saved_request(
                self.own_list_url,
                {"drive_id": state["drive_id"], "parent_file_id": state["folder_id"], "limit": 1, "marker": "", "order_by": "name", "order_direction": "ASC"},
                credential,
                cleanup=True,
            )
        )
        if listing.get("items") != [] or listing.get("next_marker"):
            raise recovery_required()
        return True

    async def trash_saved_folder(self, state, credential, *, before_write):
        validate_principal(state, credential)
        status, body = await self._saved_batch(
            "/recyclebin/trash", {"drive_id": state["drive_id"], "file_id": state["folder_id"]}, credential, cleanup=True, before_write=before_write
        )
        if status == 404 and body.get("code") == "NotFound.FileId":
            return
        if status not in (200, 202, 204):
            raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "aliyun temporary directory recycle was rejected")
        successful(body)
        if status == 202 and await self.validate_empty_saved_folder(state, credential):
            raise recovery_required()


def recovery_required():
    return NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "阿里临时保存结果待核验；已保留操作记录，请勿重复保存。")


def identifier(value):
    if not isinstance(value, str) or not value or len(value) > 256 or not value.isprintable() or any(char.isspace() for char in value):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun file identity is invalid")
    return value


def successful(value):
    if value.get("code") not in (None, "", 0, "0", "OK"):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "aliyun operation was rejected")
    return value


def validate_principal(state, credential):
    if not state.get("principal") or state["principal"] != getattr(credential, "principal_key", None):
        raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "aliyun saved file belongs to another account")


def validate_folder(raw, state):
    if (
        raw.get("file_id") != state["folder_id"]
        or raw.get("drive_id") != state["drive_id"]
        or raw.get("parent_file_id") != "root"
        or raw.get("name") != state["folder_name"]
        or raw.get("type") != "folder"
        or raw.get("trashed") is True
        or raw.get("file_id") in ("root", state["source_file_id"])
    ):
        raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "aliyun temporary directory ownership changed")


def validate_saved_file(raw, state, *, expected_id=None):
    file_id = identifier(raw.get("file_id"))
    if (
        file_id in ("root", state["source_file_id"], state["folder_id"])
        or (expected_id is not None and file_id != expected_id)
        or raw.get("drive_id") != state["drive_id"]
        or raw.get("parent_file_id") != state["folder_id"]
        or raw.get("name") != state["name"]
        or raw.get("size") != state["size"]
        or isinstance(raw.get("size"), bool)
        or raw.get("type") != "file"
        or raw.get("trashed") is True
        or (state.get("sha1") and str(raw.get("content_hash") or "").upper() != state["sha1"])
    ):
        raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "aliyun temporary file ownership changed")
    return file_id
