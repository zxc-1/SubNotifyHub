from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime

import httpx

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord


def credential():
    return CredentialPayload(values={"access_token": "synthetic-access"}, principal_key="user-a")


def task(**changes):
    now = datetime.now(UTC)
    return replace(
        TransferTaskRecord(
            task_id="aliyun-task",
            source_type="provider_share_entry",
            provider="aliyun_share",
            source_identity="aliyun:share:source-file",
            source_path="/photo.heic",
            target_type="115_normal",
            target_cid="target-folder",
            transfer_mode=TransferMode.REJECT,
            material_mode=MaterialMode.REJECT,
            source_stage=SourceStage.NATIVE,
            status=TaskStatus.PENDING,
            created_at=now,
            updated_at=now,
            source_share_id="share",
            source_entry_ref="source-file",
            source_entry_path="/photo.heic",
            source_account_id="account-a",
            source_credential_revision=2,
        ),
        **changes,
    )


class AliyunSavedUpstream:
    """Stateful HTTP substitute; assertions observe durable state and cloud effects."""

    def __init__(self, store):
        self.store = store
        self.calls = []
        self.mkdir_calls = 0
        self.copy_calls = 0
        self.refresh_calls = 0
        self.trashed = []
        self.deleted_folders = []
        self.folder = None
        self.saved = None
        self.extra = []
        self.fault = None
        self.async_polls = 0
        self.copy_async = False
        self.async_state = "Succeed"
        self.async_states = []
        self.download = "https://cn-beijing-data.aliyundrive.net/original?x-oss-signature=synthetic"
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.respond))

    async def progress(self):
        records = [row for row in self.store._temp_resources.values() if ":history:" not in row.resource_id]
        assert len(records) == 1
        record = await self.store.get_temp_resource(records[0].resource_id)
        return record

    async def respond(self, request):
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        self.calls.append((path, body))
        if request.method == "GET":
            assert request.url.host == "cn-beijing-data.aliyundrive.net"
            assert "authorization" not in request.headers
            return httpx.Response(206, content=b"data", headers={"Content-Range": "bytes 0-3/4", "Content-Length": "4"})
        if path == "/v2/account/token":
            self.refresh_calls += 1
            return httpx.Response(200, json={"access_token": "synthetic-access", "refresh_token": "synthetic-rotated"})
        assert request.headers["Authorization"] == "Bearer synthetic-access"
        if path == "/v2/user/get":
            return httpx.Response(200, json={"user_id": "user-a", "resource_drive_id": "own-drive", "default_drive_id": "backup-drive"})
        if path == "/v2/share_link/get_share_token":
            assert body["share_id"] == "share"
            return httpx.Response(200, json={"share_token": "synthetic-share-token"})
        if path == "/adrive/v3/file/list" and body.get("share_id"):
            if self.fault == "share_expired":
                return httpx.Response(403, json={"code": "ShareLinkNotFound"})
            assert request.headers["x-share-token"] == "synthetic-share-token"
            return httpx.Response(
                200,
                json={"items": [{"file_id": "source-file", "name": "photo.heic", "type": "file", "size": 4, "drive_id": "foreign-drive"}], "next_marker": ""},
            )
        if path == "/adrive/v2/file/createWithFolders":
            return await self._create_folder(body)
        if path == "/adrive/v3/file/list":
            assert "share_id" not in body
            assert "x-share-token" not in request.headers
            assert body["drive_id"] == "own-drive"
            assert body["parent_file_id"] == self.folder["file_id"]
            return httpx.Response(200, json={"items": ([self.saved] if self.saved else []) + self.extra, "next_marker": ""})
        if path == "/v2/file/get":
            return self._file_metadata(request, body)
        if path == "/adrive/v4/batch":
            return await self._batch(request, body)
        if path == "/v2/file/get_download_url":
            assert body == {"drive_id": "own-drive", "file_id": "copied-file", "expire_sec": 600}
            assert "x-share-token" not in request.headers
            return httpx.Response(200, json={"url": self.download})
        raise AssertionError(f"unrecognized endpoint: {path}")

    def _file_metadata(self, request, body):
        assert "share_id" not in body
        assert "x-share-token" not in request.headers
        assert body["drive_id"] == "own-drive"
        if self.fault == "folder_read_timeout" and body["file_id"] == self.folder["file_id"]:
            raise httpx.ReadTimeout("synthetic folder lookup failure")
        result = self.folder if body["file_id"] == self.folder["file_id"] else self.saved
        return httpx.Response(200, json=result) if result and not result.get("trashed") else httpx.Response(404, json={"code": "NotFound.FileId"})

    async def _create_folder(self, body):
        record = await self.progress()
        assert record.provider_state["phase"] == "folder_requested", "mkdir intent must be durable before HTTP"
        assert record.account_id == "account-a"
        assert body["drive_id"] == "own-drive"
        assert body["parent_file_id"] == "root"
        assert body["type"] == "folder"
        assert body["check_name_mode"] == "refuse"
        self.mkdir_calls += 1
        self.folder = {
            "file_id": f"new-folder-{self.mkdir_calls}",
            "drive_id": "own-drive",
            "parent_file_id": "root",
            "name": body["name"],
            "type": "folder",
        }
        if self.fault == "mkdir_timeout":
            raise httpx.ReadTimeout("synthetic lost directory response")
        if self.fault == "mkdir_exists":
            return httpx.Response(200, json={**self.folder, "exist": True})
        return httpx.Response(200, json=self.folder)

    async def _batch(self, request, body):
        assert body["resource"] == "file"
        assert len(body["requests"]) == 1
        item = body["requests"][0]
        assert item["method"] == "POST"
        data = item["body"]
        if item["url"] == "/file/copy":
            return await self._copy(request, item, data)
        if item["url"] == "/async_task/get":
            assert data == {"async_task_id": "copy-job"}
            self.async_polls += 1
            state = self.async_states.pop(0) if self.async_states else self.async_state
            return self.batch_response(item, 200, {"async_task_id": "copy-job", "state": state})
        return self._trash(request, item, data)

    async def _copy(self, request, item, data):
        record = await self.progress()
        assert record.provider_state["phase"] == "copy_requested", "copy intent must be durable before HTTP"
        assert record.provider_state["folder_id"] == self.folder["file_id"]
        assert data == {
            "file_id": "source-file",
            "share_id": "share",
            "to_drive_id": "own-drive",
            "to_parent_file_id": self.folder["file_id"],
            "auto_rename": False,
            "overwrite": False,
        }
        assert request.headers["x-share-token"] == "synthetic-share-token"
        self.copy_calls += 1
        self.saved = {
            "file_id": "copied-file",
            "drive_id": "own-drive",
            "parent_file_id": self.folder["file_id"],
            "name": "photo.heic",
            "size": 4,
            "type": "file",
        }
        if self.fault == "copy_timeout_no_file":
            self.saved = None
        if self.fault in {"copy_timeout", "copy_timeout_no_file"}:
            raise httpx.ReadTimeout("synthetic lost copy response")
        if self.fault == "copy_cancel":
            raise asyncio.CancelledError()
        result = {"file_id": self.saved["file_id"], "drive_id": "own-drive"}
        if self.copy_async:
            result["async_task_id"] = "copy-job"
        return self.batch_response(item, 202 if self.copy_async else 201, result)

    def _trash(self, request, item, data):
        assert item["url"] == "/recyclebin/trash"
        assert "x-share-token" not in request.headers
        if data["file_id"] == self.folder["file_id"]:
            assert data == {"drive_id": "own-drive", "file_id": self.folder["file_id"]}
            assert self.saved is None and self.extra == []
            self.deleted_folders.append(data["file_id"])
            self.folder["trashed"] = True
            if self.fault == "folder_trash_response_lost":
                raise httpx.ReadTimeout("synthetic lost directory recycle response")
            return self.batch_response(item, 204, {})
        assert data == {"drive_id": "own-drive", "file_id": "copied-file"}
        if self.fault == "trash_failure":
            return self.batch_response(item, 403, {"code": "Forbidden"})
        self.trashed.append(data["file_id"])
        self.saved = None
        if self.fault == "trash_response_lost":
            raise httpx.ReadTimeout("synthetic lost recycle response")
        return self.batch_response(item, 204, {})

    @staticmethod
    def batch_response(item, status, body):
        return httpx.Response(200, json={"responses": [{"id": item["id"], "status": status, "body": body}]})
