"""Synthetic HTTP / SDK boundaries for the production native Rapid runtime."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass

import httpx

CONTENT = b"native-original-" * 10000 + b"end"
NAME = "original.bin"
SHA1 = hashlib.sha1(CONTENT).hexdigest().upper()
MD5 = hashlib.md5(CONTENT).hexdigest().upper()
TARGET_CID = "100"


@dataclass(frozen=True)
class NativeRuntimeCase:
    provider: str
    url: str
    host: str
    source_ref: str = "source"
    has_sha1: bool = False


NATIVE_RUNTIME_CASES = (
    NativeRuntimeCase("aliyun", "https://www.alipan.com/s/share", "download.alipan.com", has_sha1=True),
    NativeRuntimeCase("baidu", "https://pan.baidu.com/s/1share", "pcs.baidu.com", source_ref="12"),
    NativeRuntimeCase("quark", "https://pan.quark.cn/s/share", "download.quark.cn", has_sha1=True),
    NativeRuntimeCase("uc", "https://drive.uc.cn/s/share", "download.uc.cn", has_sha1=True),
    NativeRuntimeCase("pan123", "https://www.123pan.com/s/share", "download.123pan.com"),
    NativeRuntimeCase("pikpak", "https://mypikpak.com/s/share", "download.mypikpak.com"),
    NativeRuntimeCase("cloud189", "https://cloud.189.cn/web/share?code=share", "download.189.cn"),
    NativeRuntimeCase("thunder", "https://pan.xunlei.com/s/share", "download.xunlei.com"),
    NativeRuntimeCase("guangya", "https://www.guangyapan.com/s/share", "download.guangyapan.com"),
)


def synthetic_credentials(provider):
    if provider in {"quark", "uc", "baidu"}:
        return {"cookie": f"synthetic-{provider}", "temp_dir_id": "/temp" if provider == "baidu" else "temp-parent"}
    if provider == "cloud189":
        return {"cookie": "synthetic-189", "session_key": "synthetic-key", "session_secret": "synthetic-secret", "temp_dir_id": "temp-parent"}
    values = {"access_token": f"synthetic-{provider}"}
    if provider in {"thunder", "guangya"}:
        values.update(device_id="synthetic-device", temp_dir_id="temp-parent")
    if provider in {"thunder", "pikpak"}:
        values.update(captcha_token="synthetic-captcha", device_id="synthetic-device")
    return values


class NativeHTTPFakeServer:
    def __init__(self, case, *, include_hash=True, directory=False, deny_direct=False):
        self.case = case
        self.include_hash = include_hash
        self.directory = directory
        self.deny_direct = deny_direct
        self.requests = []
        self.body_ranges = []
        self.folders = {}
        self.saved = {}
        self.copies = 0
        self.deleted = []
        self.revoked = False
        self.mkdir_calls = 0
        self.block_body = False
        self.body_started = asyncio.Event()
        self.body_release = asyncio.Event()

    @property
    def download_url(self):
        return f"https://{self.case.host}/original-content"

    def _entry(self, *, directory=False):
        return {"id": "directory" if directory else self.case.source_ref, "name": "nested" if directory else NAME, "size": 0 if directory else len(CONTENT)}

    def _selected_entries(self, parent):
        return [self._entry(directory=True)] if self.directory and parent in {"", "0", "/", "root"} else [self._entry()]

    async def __call__(self, request):
        assert not self.revoked, "source HTTP credentials revoked after persisted spool"
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        assert host not in {"openlist.unreachable", "127.0.0.1"}, "OpenList must never receive a request"
        if path == "/resolve-download":
            return httpx.Response(302, headers={"Location": self.download_url})
        if path == "/original-content":
            raw = request.headers.get("Range")
            assert raw and raw.startswith("bytes=")
            start, end = map(int, raw[6:].split("-"))
            assert 0 <= start <= end < len(CONTENT)
            self.body_ranges.append((start, end))
            if self.block_body:
                self.body_started.set()
                await self.body_release.wait()
            content = CONTENT[start : end + 1]
            return httpx.Response(206, content=content, headers={"Content-Range": f"bytes {start}-{end}/{len(CONTENT)}", "Content-Length": str(len(content))})
        body = json.loads(request.content) if request.content and request.headers.get("Content-Type", "").startswith("application/json") else {}
        payload = self._provider_response(path, body, request)
        if isinstance(payload, httpx.Response):
            return payload
        return httpx.Response(200, json=payload)

    def _provider_response(self, path, body, request):
        if self.case.provider == "aliyun":
            return self._aliyun(path, body)
        elif self.case.provider in {"quark", "uc"}:
            return self._quark(path, body, request)
        elif self.case.provider == "baidu":
            return self._baidu(path, body, request)
        elif self.case.provider == "cloud189":
            return self._cloud189(path, body, request)
        elif self.case.provider == "pan123":
            return self._pan123(path, request)
        elif self.case.provider == "pikpak":
            return self._pikpak(path, request)
        elif self.case.provider == "thunder":
            return self._thunder(path, body, request)
        elif self.case.provider == "guangya":
            return self._guangya(path, body)
        else:
            raise AssertionError(self.case.provider)

    def _aliyun(self, path, body):
        if path == "/v2/share_link/get_share_token":
            return {"share_token": "synthetic-share-token"}
        if path == "/adrive/v3/file/list" and body.get("share_id"):
            items = [
                {**item, "file_id": item["id"], "type": "folder" if item["id"] == "directory" else "file", "drive_id": "shared-drive"}
                for item in self._selected_entries(body["parent_file_id"])
            ]
            for item in items:
                if self.include_hash and item["type"] == "file":
                    item["content_hash"] = SHA1
            return {"items": items, "next_marker": ""}
        if path == "/v2/user/get":
            return {"user_id": "official-user", "resource_drive_id": "own-drive"}
        if path == "/adrive/v2/file/createWithFolders":
            self.mkdir_calls += 1
            self.folders["isolated"] = {"file_id": "isolated", "drive_id": body["drive_id"], "parent_file_id": "root", "name": body["name"], "type": "folder"}
            return self.folders["isolated"]
        if path == "/v2/file/get":
            return self.folders.get(body["file_id"]) or self.saved.get(body["file_id"]) or {"code": "NotFound.FileId"}
        if path == "/adrive/v3/file/list":
            return {"items": [item for item in self.saved.values() if not item.get("trashed")], "next_marker": ""}
        if path == "/v2/file/get_download_url":
            assert body["file_id"] == "saved"
            return {"url": self.download_url}
        if path == "/adrive/v4/batch":
            return self._aliyun_batch(body)
        raise AssertionError(f"unsupported aliyun {path} {body}")

    def _aliyun_batch(self, body):
        operation = body["requests"][0]
        if operation["url"] == "/file/copy":
            self.copies += 1
            self.saved["saved"] = {
                "file_id": "saved",
                "drive_id": "own-drive",
                "parent_file_id": "isolated",
                "name": NAME,
                "size": len(CONTENT),
                "type": "file",
            }
            if self.include_hash:
                self.saved["saved"]["content_hash"] = SHA1
            result = {"file_id": "saved"}
        elif operation["url"] == "/recyclebin/trash":
            file_id = operation["body"]["file_id"]
            if file_id in self.folders:
                assert not any(not item.get("trashed") for item in self.saved.values()), "owned folder must be empty before trash"
                self.folders.pop(file_id)
            else:
                self.saved[file_id]["trashed"] = True
            self.deleted.append(file_id)
            result = {}
        else:
            raise AssertionError(operation)
        return {"responses": [{"id": "0", "status": 200, "body": result}]}

    def _quark(self, path, body, request):
        data = {}
        if path.endswith("/share/sharepage/token"):
            data = {"stoken": "synthetic-share-token"}
        elif path.endswith("/share/sharepage/detail"):
            items = self._selected_entries(request.url.params.get("pdir_fid", "0"))
            data = {
                "list": [
                    {
                        **item,
                        "fid": item["id"],
                        "pdir_fid": "0",
                        "file_name": item["name"],
                        "dir": item["id"] == "directory",
                        "share_fid_token": "synthetic-file-token",
                        **({"sha1": SHA1, "md5": MD5} if self.include_hash and item["id"] != "directory" else {}),
                    }
                    for item in items
                ]
            }
        elif path.endswith("/file"):
            self.mkdir_calls += 1
            self.folders["isolated"] = body
            data = {"fid": "isolated"}
        elif path.endswith("/share/sharepage/save"):
            self.copies += 1
            assert body["to_pdir_fid"] == "isolated"
            data = {"task_id": "quark-save"}
        elif path.endswith("/task"):
            data = {"status": 2, "save_as": {"save_as_top_fids": ["saved"], "to_pdir_fid": "isolated"}}
        elif path.endswith("/file/delete"):
            self.deleted.extend(body["filelist"])
            data = {}
        elif path.endswith("/file/download"):
            if "pwd_id" in body and not self.deny_direct:
                assert body["pwd_id"] == "share"
                assert body["fids"] == [self.case.source_ref]
                assert body["stoken"] == "synthetic-share-token"
                assert body["fids_token"] == ["synthetic-file-token"]
            if self.deny_direct and "pwd_id" in body:
                return httpx.Response(403, json={"code": 403, "status": 403, "message": "share download unavailable"})
            data = [{"download_url": self.download_url}]
        else:
            raise AssertionError(f"unsupported quark/uc {path} {body}")
        return {"status": 200, "code": 0, "data": data}

    def _baidu(self, path, body, request):
        if path == "/share/wxlist":
            from urllib.parse import parse_qs

            values = parse_qs(request.content.decode())
            assert values["shorturl"] == ["share"]
            parent = values.get("dir", ["/"])[0]
            items = [
                {
                    **item,
                    "fs_id": item["id"],
                    "server_filename": item["name"],
                    "isdir": int(item["id"] == "directory"),
                    "path": "/nested" if item["id"] == "directory" else "/" + NAME,
                }
                for item in self._selected_entries(parent)
            ]
            return {"errno": 0, "data": {"uk": "shared-user", "shareid": "share-number", "seckey": "synthetic-sekey", "list": items}}
        if path == "/share/tplconfig":
            return {"errno": 0, "data": {"sign": "synthetic-sign", "timestamp": "1"}}
        if path == "/api/sharedownload" and self.deny_direct:
            return {"errno": -1}
        if path == "/api/sharedownload":
            return {"errno": 0, "list": [{"fs_id": self.case.source_ref, "dlink": self.download_url}]}
        if path == "/rest/2.0/membership/user/info":
            return {"error_code": 0, "user_info": {"uk": "official-user", "loginstate": 1}}
        if path == "/api/loginStatus":
            return {"login_info": {"bdstoken": "synthetic-csrf"}}
        if path in {"/api/create", "/share/transfer"}:
            return self._baidu_create_or_copy(path, request)
        if path == "/api/filemetas":
            if request.url.params.get("dlink") == "0":
                folder = json.loads(request.url.params["target"])[0]
                return {"errno": 0, "info": [self.folders[folder]]}
            return {"errno": 0, "info": [{"fs_id": 90, "dlink": self.download_url}]}
        if path == "/api/list":
            return {"errno": 0, "list": list(self.saved.values())}
        if path == "/api/filemanager":
            return self._baidu_delete(request)
        raise AssertionError(f"unsupported baidu {path}")

    def _baidu_delete(self, request):
        from urllib.parse import parse_qs

        target = json.loads(parse_qs(request.content.decode())["filelist"][0])[0]
        self.deleted.append(target)
        if target.endswith("/" + NAME):
            self.saved.clear()
        else:
            self.folders.pop(target)
        return {"errno": 0}

    def _baidu_create_or_copy(self, path, request):
        if path == "/api/create":
            from urllib.parse import parse_qs

            values = parse_qs(request.content.decode())
            folder = values["path"][0]
            assert folder.startswith("/temp/SubNotifyHub-")
            self.mkdir_calls += 1
            self.folders[folder] = {"fs_id": 80, "path": folder, "isdir": 1}
            return {"errno": 0, **self.folders[folder]}
        if path == "/share/transfer":
            from urllib.parse import parse_qs

            values = parse_qs(request.content.decode())
            assert json.loads(values["fsidlist"][0]) == [12]
            folder = values["path"][0]
            self.copies += 1
            self.saved["90"] = {"fs_id": 90, "server_filename": NAME, "path": folder + "/" + NAME, "size": len(CONTENT), "isdir": 0}
            return {"errno": 0, "extra": {"list": [{"from_fs_id": 12, "to_fs_id": 90, "to": folder + "/" + NAME}]}}

    def _cloud189(self, path, body, request):
        if path.endswith("/getShareInfoByCodeV2.action"):
            return {"fileId": "share-root", "shareId": "share-number", "isFolder": True}
        if path.endswith("/listShareDir.action"):
            entries = self._selected_entries(request.url.params["fileId"]) if request.url.params["fileId"] != "share-root" else self._selected_entries("root")
            return {
                "res_code": 0,
                "fileListAO": {
                    "count": len(entries),
                    "folderList": [item for item in entries if item["id"] == "directory"],
                    "fileList": [item for item in entries if item["id"] != "directory"],
                },
            }
        if path.endswith("/getNewVlcVideoPlayUrl.action") and self.deny_direct:
            return {"normal": {}}
        if path.endswith("/getNewVlcVideoPlayUrl.action"):
            return {"normal": {"url": "https://cloud.189.cn/download-portal"}}
        if path == "/download-portal":
            return httpx.Response(302, headers={"Location": self.download_url})
        if path == "/getUserInfo.action":
            return {"userId": "official-user"}
        if path == "/createFolder.action":
            assert request.url.params["folderName"].startswith("SubNotifyHub-")
            self.mkdir_calls += 1
            self.folders["isolated"] = {"id": "isolated"}
            return {"id": "isolated"}
        if path == "/batch/createBatchTask.action":
            return self._cloud189_batch(request)
        if path == "/batch/checkBatchTask.action":
            return {"taskStatus": 4, "failedCount": 0}
        if path == "/listFiles.action":
            return {"fileListAO": {"count": len(self.saved), "fileList": list(self.saved.values()), "folderList": []}}
        if path == "/getFileDownloadUrl.action":
            return {"fileDownloadUrl": "https://cloud.189.cn/download-portal"}
        raise AssertionError(f"unsupported 189 {path}")

    def _cloud189_batch(self, request):
        from urllib.parse import parse_qs

        values = parse_qs(request.content.decode())
        operation = values["type"][0]
        if operation == "SHARE_SAVE":
            self.copies += 1
            assert values["targetFolderId"] == ["isolated"]
            self.saved["saved"] = {"id": "saved", "name": NAME, "size": len(CONTENT)}
        else:
            assert operation == "DELETE"
            target = json.loads(values["taskInfos"][0])[0]["fileId"]
            self.deleted.append(target)
            self.saved.pop(target, None)
            self.folders.pop(target, None)
        return {"taskId": "batch-job"}

    def _pan123(self, path, request):
        if path == "/b/api/share/get":
            items = self._selected_entries(request.url.params["parentFileId"])
            return {
                "code": 0,
                "data": {
                    "InfoList": [
                        {
                            **item,
                            "FileId": item["id"],
                            "FileName": item["name"],
                            "Size": item["size"],
                            "Type": int(item["id"] == "directory"),
                            "Etag": MD5,
                            "S3KeyFlag": "flag",
                        }
                        for item in items
                    ],
                    "Next": "-1",
                },
            }
        if path == "/b/api/share/download/info":
            return {"code": 0, "data": {"DownloadURL": f"https://{self.case.host}/resolve-download"}}
        raise AssertionError(f"unsupported 123 {path}")

    def _pikpak(self, path, request):
        if path == "/drive/v1/share/detail":
            return {
                "files": [
                    {**item, "kind": "drive#folder" if item["id"] == "directory" else "drive#file"}
                    for item in self._selected_entries(request.url.params["parent_id"])
                ],
                "share_status": "OK",
            }
        if path == "/drive/v1/share/file_info":
            return {"file_info": {**self._entry(), "web_content_link": self.download_url}}
        raise AssertionError(f"unsupported pikpak {path}")

    def _thunder(self, path, body, request):
        if path == "/v1/user/me":
            return {"user_id": "official-user"}
        if path in {"/drive/v1/share", "/drive/v1/share/detail"}:
            items = self._selected_entries(request.url.params.get("parent_id", "root"))
            return {
                "pass_code_token": "synthetic-share-token",
                "files": [{**item, "kind": "drive#folder" if item["id"] == "directory" else "drive#file"} for item in items],
            }
        if path == "/drive/v1/files" and request.method == "POST":
            self.mkdir_calls += 1
            self.folders["isolated"] = body
            return {"id": "isolated", "parent_id": body["parent_id"]}
        if path == "/drive/v1/files":
            return {"files": list(self.saved.values())}
        if path == "/drive/v1/share/restore":
            assert body["parent_id"] == "isolated" and body["file_ids"] == [self.case.source_ref]
            self.copies += 1
            self.saved["saved"] = {"id": "saved", "parent_id": "isolated", "name": NAME, "size": len(CONTENT), "kind": "drive#file"}
            return {"params": {"trace_file_ids": json.dumps({self.case.source_ref: "saved"})}}
        if path == "/drive/v1/files/saved":
            return {**self.saved["saved"], "web_content_link": self.download_url}
        if path.endswith("/trash"):
            file_id = path.split("/")[-2]
            self.saved.pop(file_id, None)
            self.deleted.append(file_id)
            return {}
        raise AssertionError(f"unsupported thunder {path} {body}")

    def _guangya(self, path, body):
        if path == "/v1/user/me":
            return {"sub": "official-user"}
        if path.endswith("/get_share_access_token"):
            data = {"accessToken": "synthetic-share-token"}
        elif path.endswith("/get_share_page_files_list"):
            items = self._selected_entries(body["parentId"])
            data = {
                "list": [
                    {"fileId": item["id"], "fileName": item["name"], "fileSize": item["size"], "resType": 2 if item["id"] == "directory" else 1}
                    for item in items
                ],
                "total": len(items),
            }
        elif path.endswith("/get_share_summary"):
            data = {"userId": "sharing-other-user"}
        elif path.endswith("/restore_share"):
            self.copies += 1
            self.saved["saved"] = {"fileId": "saved", "fileName": NAME, "fileSize": len(CONTENT), "parentId": "temp-parent", "resType": 1}
            data = {"taskId": "restore-task"}
        elif path.endswith("/get_task_status"):
            data = {"status": 2, "detail": {"code": 0}}
        elif path.endswith("/get_info_by_task_id"):
            data = {"fileId": "saved"}
        elif path.endswith("/get_res_download_url"):
            data = {"signedURL": self.download_url}
        elif path.endswith("/delete_file"):
            self.deleted.append("saved")
            self.saved.clear()
            data = {}
        elif path.endswith("/get_info_by_file_id"):
            data = self.saved[body["fileId"]]
        else:
            raise AssertionError(f"unsupported guangya {path} {body}")
        return {"code": 0, "msg": "success", "data": data}


class NativePan115SDKBoundary:
    def __init__(self, *, rapid_hit, invalid_receipt=False, wrong_parent=False, interrupt_once=False):
        self.rapid_hit = rapid_hit
        self.invalid_receipt = invalid_receipt
        self.wrong_parent = wrong_parent
        self.interrupt_once = interrupt_once
        self.rapid_calls = []
        self.upload_init_calls = []
        self.upload_calls = 0
        self.metadata_calls = []
        self.targets = {}
        self.aborts = 0

    async def upload_init(self, form, *, async_):
        assert async_ is True and form["target"] == "U_1_" + TARGET_CID
        assert form["fileid"] == SHA1 and form["filesize"] == str(len(CONTENT)), f"rapid input {form}"
        self.rapid_calls.append(form)
        if self.rapid_hit:
            self.targets["115-file"] = {"fid": "115-file", "n": NAME, "s": len(CONTENT), "sha": SHA1, "cid": "wrong" if self.wrong_parent else TARGET_CID}
            return {"state": True, "status": 2, "statuscode": 0, "fileid": "115-file"}
        return {"state": True, "status": 1, "statuscode": 0}

    async def upload_file_init(self, name, size, sha1, **kwargs):
        assert (name, size, sha1) == (NAME, len(CONTENT), SHA1), f"upload init {(name, size, sha1)}"
        assert kwargs["pid"] == TARGET_CID
        self.upload_init_calls.append(kwargs)
        return {"state": True, "status": 1, "callback": {"callback": "synthetic-callback"}}

    async def upload_file(self, file, **kwargs):
        assert file.read() == CONTENT, "ordinary SDK receives changed content"
        assert kwargs["pid"] == TARGET_CID
        assert kwargs["filesha1"] == SHA1
        self.upload_calls += 1
        if self.interrupt_once:
            self.interrupt_once = False
            raise httpx.ReadTimeout("synthetic upload interruption")
        if self.invalid_receipt:
            return {"state": False, "data": {"file_id": "115-file"}}
        self.targets["115-file"] = {"fid": "115-file", "n": NAME, "s": len(CONTENT), "sha": SHA1, "cid": "wrong" if self.wrong_parent else TARGET_CID}
        return {"state": True, "data": {"file_id": "115-file"}}

    async def fs_file(self, file_id, *, async_):
        self.metadata_calls.append(file_id)
        return {"state": True, "data": [self.targets[file_id]]}

    async def close(self):
        return None


class NativePan115OSSBoundary(NativePan115SDKBoundary):
    def __init__(self, *, interrupt_part=False, lose_complete=False):
        super().__init__(rapid_hit=False)
        self.interrupt_part = interrupt_part
        self.lose_complete = lose_complete
        self.parts = []
        self.part_bytes = []
        self.multipart_inits = 0
        self.part_list_calls = 0
        self.completion_calls = 0
        self.checkpoint_reader = None

    async def upload_file_init(self, name, size, sha1, **kwargs):
        await super().upload_file_init(name, size, sha1, **kwargs)
        return {
            "state": True,
            "status": 1,
            "data": {
                "object": "synthetic-object",
                "bucket": "fhnfile",
                "endpoint": "https://oss-cn-shenzhen.aliyuncs.com",
                "callback": {"callback": "synthetic-callback", "callback_var": "synthetic-vars"},
            },
        }

    async def upload_file(self, *args, **kwargs):
        raise AssertionError("object receipt must route through real Writer._upload_oss")

    async def initialize_parts(self, key, **options):
        assert key == "synthetic-object" and options["bucket"] == "fhnfile"
        assert options["async_"] is True and options["retries"] is False
        self.multipart_inits += 1
        return "synthetic-upload-id"

    async def list_parts(self, key, upload_id, **options):
        assert key == "synthetic-object" and upload_id == "synthetic-upload-id"
        self.part_list_calls += 1
        for part in self.parts:
            yield dict(part)

    async def upload_parts(self, key, *, upload_id, file, partsize, part_number_start, reporthook, **options):
        assert key == "synthetic-object" and upload_id == "synthetic-upload-id"
        checkpoint = await self.checkpoint_reader()
        assert checkpoint["upload_id"] == upload_id
        assert checkpoint["completion_requested"] is False
        expected_start = sum(part["Size"] for part in self.parts)
        assert file.tell() == expected_start
        number = part_number_start
        while file.tell() < len(CONTENT):
            offset = file.tell()
            content = file.read(min(100 * 1024, len(CONTENT) - offset))
            assert content == CONTENT[offset : offset + len(content)]
            self.part_bytes.append((offset, content))
            part = {"PartNumber": number, "Size": len(content), "ETag": f"synthetic-{number}"}
            self.parts.append(part)
            await reporthook(len(content))
            yield dict(part)
            if self.interrupt_part:
                self.interrupt_part = False
                raise httpx.ReadTimeout("synthetic interruption after first committed part")
            number += 1

    async def complete_parts(self, key, *, upload_id, parts, callback, **options):
        assert key == "synthetic-object" and upload_id == "synthetic-upload-id"
        assert parts == self.parts and sum(part["Size"] for part in parts) == len(CONTENT)
        assert callback == {"callback": "synthetic-callback", "callback_var": "synthetic-vars"}
        checkpoint = await self.checkpoint_reader()
        assert checkpoint["completion_requested"] is True
        assert checkpoint["target_file_id"] is None
        self.completion_calls += 1
        self.targets["115-file"] = {"fid": "115-file", "n": NAME, "s": len(CONTENT), "sha": SHA1, "cid": TARGET_CID}
        if self.lose_complete:
            raise httpx.ReadTimeout("synthetic committed completion with receipt lost")
        return {"state": True, "data": {"file_id": "115-file"}}

    def install(self, monkeypatch):
        import p115oss.oss

        monkeypatch.setattr(p115oss.oss, "oss_multipart_upload_init", self.initialize_parts)
        monkeypatch.setattr(p115oss.oss, "oss_multipart_part_iter", self.list_parts)
        monkeypatch.setattr(p115oss.oss, "oss_multipart_upload_part_iter", self.upload_parts)
        monkeypatch.setattr(p115oss.oss, "oss_multipart_upload_complete", self.complete_parts)
