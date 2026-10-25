from __future__ import annotations

import json
import posixpath
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote_plus

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError

from .baidu_official import BaiduOfficialDownloadMixin
from .wire import credential_cache_key, credential_values, find_entry, request_json, require_mapping


class BaiduWireClient(BaiduOfficialDownloadMixin):
    provider_name = "baidu"
    list_url = "https://pan.baidu.com/share/wxlist"
    sign_url = "https://pan.baidu.com/share/tplconfig"
    download_url = "https://pan.baidu.com/api/sharedownload"

    def __init__(self, transport: Any, provider: Any | None = None) -> None:
        del provider
        super().__init__()
        self.transport = transport
        self._share_metadata: dict[tuple[str, str, str], dict[str, str]] = {}
        self._share_tokens: dict[tuple[str, str, str], str] = {}
        self._account_tokens: dict[str, str] = {}
        self._official_rotations: dict[str, CredentialPayload] = {}

    def _headers(self, credential: CredentialPayload | None) -> dict[str, str]:
        cookie = str(credential_values(credential).get("cookie") or "").strip()
        if not cookie:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu share cookie is unavailable")
        return {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": cookie,
            "User-Agent": "netdisk",
        }

    @staticmethod
    def _page(cursor: str | None) -> int:
        if cursor in (None, ""):
            return 1
        try:
            page = int(cursor)
        except (TypeError, ValueError):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "baidu listing cursor is invalid") from None
        if page < 1:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "baidu listing cursor is invalid")
        return page

    async def resolve_root(self, *, share_id: str, password: str | None, credential: CredentialPayload | None) -> Mapping[str, object]:
        await self._share_info(share_id, password, credential)
        return {"entry_ref": "0", "entry_path": "/", "is_dir": True}

    async def _share_info(self, share_id: str, password: str | None, credential: CredentialPayload | None) -> dict[str, str]:
        cache_key = (credential_cache_key(credential), share_id, password or "")
        metadata = self._share_metadata.get(cache_key)
        if metadata is not None:
            return metadata
        await self.list_share(share_id=share_id, parent_ref="0", password=password, credential=credential)
        metadata = self._share_metadata.get(cache_key)
        if metadata is None:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share metadata is unavailable")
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
        page = self._page(cursor)
        cache_key = (credential_cache_key(credential), share_id, password or "")
        root = "1" if parent_ref in {"", "0", "/", "root"} else "0"
        if password:
            payload = await self._standard_share_list(share_id, parent_ref, password, credential, page)
        else:
            payload = await self._wx_share_list(share_id, parent_ref, password, credential, page)
        data = payload
        if root == "1":
            metadata = {key: str(data.get(key) or "").strip() for key in ("uk", "shareid", "seckey")}
            if any(not value for value in metadata.values()):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share metadata is incomplete")
            self._share_metadata[cache_key] = metadata
        items = data.get("list")
        if not isinstance(items, (list, tuple)):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share list is invalid")
        normalized = [self._normalized_share_entry(item, share_id) for item in items]
        more = data.get("has_more") in (1, "1", True)
        return {"items": normalized, "next_cursor": str(page + 1) if more else None, "total": data.get("total")}

    async def _wx_share_list(self, share_id, parent_ref, password, credential, page):
        root = "1" if parent_ref in {"", "0", "/", "root"} else "0"
        raw = await request_json(
            self.transport,
            "POST",
            self.list_url,
            headers=self._headers(credential),
            params={"channel": "weixin", "version": "2.2.2", "clienttype": "25", "web": "1"},
            data={
                "pwd": password or "",
                "root": root,
                "shorturl": self._shorturl(share_id),
                "dir": "/" if root == "1" else parent_ref,
                "num": "1000",
                "order": "time",
                "page": str(page),
            },
            provider=self.provider_name,
        )
        payload = require_mapping(raw, self.provider_name)
        if payload.get("errno") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share list response rejected")
        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share list is invalid")
        return data

    async def _standard_share_list(self, share_id, parent_ref, password, credential, page):
        key = (credential_cache_key(credential), share_id, password)
        token = self._share_tokens.get(key)
        headers = {**self._headers(credential), "Referer": "https://pan.baidu.com", "User-Agent": "Mozilla/5.0"}
        if token is None:
            verify = require_mapping(
                await request_json(
                    self.transport,
                    "POST",
                    "https://pan.baidu.com/share/verify",
                    headers=headers,
                    params={"channel": "chunlei", "clienttype": "0", "web": "1", "app_id": "250528", "surl": self._shorturl(share_id)},
                    data={"pwd": password},
                    provider=self.provider_name,
                ),
                self.provider_name,
            )
            if verify.get("errno") not in (0, "0"):
                code = "SOURCE_SHARE_PASSWORD_INVALID" if verify.get("errno") in (-9, "-9") else "NATIVE_PROVIDER_RESPONSE_INVALID"
                raise NetdiskRapidError(code, "baidu share password verification failed")
            token = str(verify.get("randsk") or "").strip()
            if not token:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share token is unavailable")
            self._share_tokens[key] = token
        headers["Cookie"] += "; BDCLND=" + token
        root = parent_ref in {"", "0", "/", "root"}
        payload = require_mapping(
            await request_json(
                self.transport,
                "GET",
                "https://pan.baidu.com/share/list",
                headers=headers,
                params={
                    "app_id": "250528",
                    "channel": "chunlei",
                    "clienttype": "0",
                    "web": "1",
                    "desc": "0",
                    "showempty": "0",
                    "view_mode": "1",
                    "num": "100",
                    "order": "name",
                    "root": "1" if root else "0",
                    "dir": "" if root else parent_ref,
                    "shorturl": self._shorturl(share_id),
                    "page": str(page),
                },
                provider=self.provider_name,
            ),
            self.provider_name,
        )
        if payload.get("errno") not in (0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share list response rejected")
        items = payload.get("list")
        if not isinstance(items, list):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share list is invalid")
        return {**payload, "shareid": payload.get("share_id"), "seckey": token, "total": payload.get("cur_total"), "has_more": len(items) >= 100}

    def _normalized_share_entry(self, item, share_id):
        if not isinstance(item, Mapping):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share entry is invalid")
        file_id = str(item.get("fs_id") or "").strip()
        name = str(item.get("server_filename") or item.get("name") or "").strip()
        if not file_id or not name:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share entry is incomplete")
        is_dir = item.get("isdir") in (1, "1", True)
        path = str(item.get("path") or "").strip()
        size = item.get("size", 0)
        if isinstance(size, str) and size.isdigit():
            size = int(size)
        return {
            "id": file_id,
            "name": name,
            "size": size,
            "is_dir": is_dir,
            "md5": item.get("md5"),
            "path": path,
            "list_ref": path if is_dir and path else file_id,
            "share_id": share_id,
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
        if raw is not None:
            return dict(raw)
        raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "baidu source entry is unavailable")

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        share_id = str(source.get("share_id") or "").strip()
        file_id = str(source.get("entry_ref") or source.get("file_id") or source.get("fs_id") or source.get("id") or "").strip()
        if not share_id or not file_id:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "baidu share file metadata is incomplete")
        metadata = await self._share_info(share_id, password, credential)
        values = credential_values(credential)
        if values.get("access_token") or values.get("refresh_token"):
            principal = await self._official_account_identity(credential)
            if principal == metadata["uk"]:
                return await self._official_download_url(file_id, source["size"], credential)
        sign_raw = await request_json(
            self.transport,
            "GET",
            self.sign_url,
            headers=self._headers(credential),
            params={"fields": "sign,timestamp", "channel": "chunlei", "web": "1", "app_id": "250528", "clienttype": "0", "surl": self._shorturl(share_id)},
            provider=self.provider_name,
        )
        sign_payload = require_mapping(sign_raw, self.provider_name)
        sign_data = sign_payload.get("data")
        if sign_payload.get("errno") not in (None, 0, "0") or not isinstance(sign_data, Mapping):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "baidu share download signature was rejected")
        sign = str(sign_data.get("sign") or "").strip()
        timestamp = str(sign_data.get("timestamp") or "").strip()
        if not sign or not timestamp:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "baidu share download signature is unavailable")
        raw = await request_json(
            self.transport,
            "POST",
            self.download_url,
            headers={**self._headers(credential), "User-Agent": "Mozilla/5.0", "Referer": f"https://pan.baidu.com/s/{share_id}"},
            params={"app_id": "250528", "channel": "chunlei", "clienttype": "0", "web": "1", "sign": sign, "timestamp": timestamp},
            data={
                "encrypt": "0",
                "extra": json.dumps({"sekey": metadata["seckey"]}, separators=(",", ":")),
                "fid_list": json.dumps([int(file_id)] if file_id.isdigit() else [file_id], separators=(",", ":")),
                "primaryid": metadata["shareid"],
                "product": "share",
                "type": "nolimit",
                "uk": metadata["uk"],
            },
            provider=self.provider_name,
        )
        payload = require_mapping(raw, self.provider_name)
        links = payload.get("list")
        if payload.get("errno") not in (None, 0, "0") or not isinstance(links, (list, tuple)) or not links or not isinstance(links[0], Mapping):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "baidu share download URL is unavailable")
        if str(links[0].get("fs_id") or file_id) != file_id:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "baidu download receipt identifies another file")
        url = str(links[0].get("dlink") or "").strip()
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "baidu share download URL is unavailable")
        return {"url": url, "headers": {"User-Agent": "netdisk"}}

    @staticmethod
    def _shorturl(share_id):
        return share_id[1:] if share_id.startswith("1") else share_id

    def _cleanup_read(self, credential):
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        return bool(scope is not None and scope.cleanup_only)

    async def saved_context(self, credential):
        values = credential_values(credential)
        parent = str(values.get("temp_dir_path") or values.get("temp_dir_id") or "").strip()
        if not parent.startswith("/") or parent == "/" or posixpath.normpath(parent) != parent:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED", "baidu temporary path must be an explicit non-root directory")
        raw = await request_json(
            self.transport,
            "POST",
            "https://pan.baidu.com/rest/2.0/membership/user/info",
            headers=self._headers(credential),
            params={"app_id": "250528", "method": "query", "clienttype": "0", "web": "1"},
            provider=self.provider_name,
            credential=credential,
            cleanup=self._cleanup_read(credential),
        )
        data = require_mapping(raw, self.provider_name)
        info = data.get("user_info")
        if data.get("error_code") not in (0, "0") or not isinstance(info, Mapping) or info.get("loginstate") not in (1, "1"):
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu account identity is unavailable")
        principal = str(info.get("uk") or "").strip()
        if not principal or principal == "0":
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu account identity is unavailable")
        expected = getattr(credential, "principal_key", None)
        if expected and expected != principal:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "baidu account identity changed")
        raw = await request_json(
            self.transport,
            "GET",
            "https://pan.baidu.com/api/loginStatus",
            headers=self._headers(credential),
            params={"clienttype": "1", "web": "1", "channel": "web", "version": "0"},
            provider=self.provider_name,
            credential=credential,
            cleanup=self._cleanup_read(credential),
        )
        data = require_mapping(raw, self.provider_name)
        info = data.get("login_info")
        token = str(info.get("bdstoken") or "").strip() if isinstance(info, Mapping) else ""
        if not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu account CSRF token is unavailable")
        self._account_tokens[credential_cache_key(credential)] = token
        return {"principal": principal, "parent_id": parent}

    def _account_params(self, credential):
        token = self._account_tokens.get(credential_cache_key(credential))
        if not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu account CSRF token is unavailable")
        return {"bdstoken": token, "app_id": "250528", "clienttype": "0", "web": "1"}

    async def create_saved_folder(self, state, credential):
        folder = posixpath.join(state["parent_id"], state["folder_name"])
        raw = await request_json(
            self.transport,
            "POST",
            "https://pan.baidu.com/api/create",
            headers={
                **self._headers(credential),
                "Referer": "https://pan.baidu.com/disk/main",
                "Origin": "https://pan.baidu.com",
                "X-Requested-With": "XMLHttpRequest",
            },
            params={**self._account_params(credential), "a": "commit"},
            data={"path": folder, "isdir": "1", "block_list": "[]"},
            provider=self.provider_name,
            credential=credential,
        )
        data = require_mapping(raw, self.provider_name)
        if data.get("errno") not in (0, "0") or str(data.get("path") or "") != folder or not str(data.get("fs_id") or ""):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "baidu folder receipt does not establish ownership")
        return {"folder_id": folder, "folder_remote_id": str(data["fs_id"])}

    async def copy_shared_file(self, state, password, credential):
        metadata = await self._share_info(state["share_id"], password, credential)
        if state.get("principal") == metadata["uk"]:
            return await self._copy_own_shared_file(state, password, credential)
        headers = self._headers(credential)
        cookies = [part.strip() for part in headers["Cookie"].split(";") if part.strip() and part.strip().split("=", 1)[0] != "BDCLND"]
        headers["Cookie"] = "; ".join([*cookies, "BDCLND=" + metadata["seckey"]])
        raw = await request_json(
            self.transport,
            "POST",
            "https://pan.baidu.com/share/transfer",
            headers={**headers, "Referer": "https://pan.baidu.com"},
            params={
                **self._account_params(credential),
                "channel": "chunlei",
                "async": "1",
                "ondup": "newcopy",
                "shareid": metadata["shareid"],
                "from": metadata["uk"],
                "sekey": unquote_plus(metadata["seckey"]),
            },
            data={"fsidlist": json.dumps([int(state["source_file_id"])], separators=(",", ":")), "path": state["folder_id"]},
            provider=self.provider_name,
            credential=credential,
        )
        data = require_mapping(raw, self.provider_name)
        if data.get("errno") not in (0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu share transfer was rejected")
        extra = data.get("extra")
        items = extra.get("list") if isinstance(extra, Mapping) else None
        if not isinstance(items, (list, tuple)) or len(items) != 1 or not isinstance(items[0], Mapping):
            # The isolated folder permits read-only recovery if the receipt is lost.
            return {}
        item = items[0]
        saved_id = str(item.get("to_fs_id") or "").strip()
        path = str(item.get("to") or "").strip()
        original = str(item.get("from_fs_id") or state["source_file_id"])
        if not saved_id or saved_id == state["source_file_id"] or original != state["source_file_id"] or posixpath.dirname(path) != state["folder_id"]:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "baidu transfer receipt is invalid")
        return {"file_id": saved_id, "file_path": path}

    async def _copy_own_shared_file(self, state, password, credential):
        original = await self.resolve(task=None, share_id=state["share_id"], entry_ref=state["source_file_id"], password=password, credential=credential)
        path = str(original.get("path") or "")
        if not path.startswith("/") or posixpath.normpath(path) != path or path == posixpath.join(state["folder_id"], state["name"]):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "baidu original file path is invalid")
        raw = await request_json(
            self.transport,
            "GET",
            "https://pan.baidu.com/api/filemetas",
            headers=self._headers(credential),
            params={"target": json.dumps([path], separators=(",", ":")), "dlink": "0"},
            provider=self.provider_name,
            credential=credential,
        )
        result = require_mapping(raw, self.provider_name)
        info = result.get("info")
        if result.get("errno") not in (0, "0") or not isinstance(info, list) or len(info) != 1 or not isinstance(info[0], Mapping):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "baidu original file identity is unavailable")
        item = info[0]
        if (
            str(item.get("fs_id")) != state["source_file_id"]
            or item.get("path") != path
            or item.get("server_filename") != state["name"]
            or str(item.get("size")) != str(state["size"])
            or item.get("isdir") not in (0, "0")
            or (state.get("md5") and str(item.get("md5") or "").upper() != str(state["md5"]).upper())
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "baidu original file identity changed")
        raw = await request_json(
            self.transport,
            "POST",
            "https://pan.baidu.com/api/filemanager",
            headers={**self._headers(credential), "Referer": "https://pan.baidu.com/disk/main", "Origin": "https://pan.baidu.com"},
            params={**self._account_params(credential), "channel": "chunlei", "opera": "copy", "async": "0", "ondup": "fail"},
            data={"filelist": json.dumps([{"path": path, "dest": state["folder_id"], "newname": state["name"]}], separators=(",", ":"))},
            provider=self.provider_name,
            credential=credential,
        )
        result = require_mapping(raw, self.provider_name)
        info = result.get("info")
        if result.get("errno") not in (0, "0") or (
            info is not None and (not isinstance(info, list) or len(info) != 1 or not isinstance(info[0], Mapping) or info[0].get("errno") not in (0, "0"))
        ):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu original copy was rejected")
        return {"file_path": posixpath.join(state["folder_id"], state["name"])}

    async def list_saved_files(self, state, credential):
        await self._validate_saved_folder(state, credential)
        raw = await request_json(
            self.transport,
            "GET",
            "https://pan.baidu.com/api/list",
            headers=self._headers(credential),
            params={**self._account_params(credential), "dir": state["folder_id"], "num": "1000", "page": "1", "order": "name"},
            provider=self.provider_name,
            credential=credential,
            cleanup=self._cleanup_read(credential),
        )
        data = require_mapping(raw, self.provider_name)
        items = data.get("list")
        if data.get("errno") not in (0, "0") or not isinstance(items, list) or len(items) >= 1000:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED", "baidu saved directory listing is unavailable or too large")
        result = []
        for item in items:
            if not isinstance(item, Mapping):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu saved file metadata is invalid")
            path = str(item.get("path") or "")
            result.append(
                {
                    "id": str(item.get("fs_id") or ""),
                    "name": str(item.get("server_filename") or ""),
                    "size": int(item.get("size", 0)),
                    "md5": item.get("md5"),
                    "path": path,
                    "parent_id": posixpath.dirname(path),
                    "is_dir": item.get("isdir") in (1, "1"),
                }
            )
        return result

    async def get_saved_download_url(self, state, file_id, credential):
        values = credential_values(credential)
        if values.get("access_token") or values.get("refresh_token"):
            return await self._official_download_url(file_id, state["size"], credential)
        path = posixpath.join(state["folder_id"], state["name"])
        raw = await request_json(
            self.transport,
            "GET",
            "https://pan.baidu.com/api/filemetas",
            headers=self._headers(credential),
            params={"target": json.dumps([path], separators=(",", ":")), "dlink": "1", "web": "5", "origin": "dlna"},
            provider=self.provider_name,
            credential=credential,
        )
        data = require_mapping(raw, self.provider_name)
        links = data.get("info")
        if (
            data.get("errno") not in (0, "0")
            or not isinstance(links, list)
            or len(links) != 1
            or not isinstance(links[0], Mapping)
            or str(links[0].get("fs_id") or file_id) != file_id
            or not links[0].get("dlink")
        ):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "baidu saved file download URL is unavailable")
        return {"url": links[0]["dlink"], "headers": {"User-Agent": "netdisk"}}

    async def _delete_saved_path(self, path, credential):
        raw = await request_json(
            self.transport,
            "POST",
            "https://pan.baidu.com/api/filemanager",
            headers=self._headers(credential),
            params={**self._account_params(credential), "async": "0", "onnest": "fail", "opera": "delete"},
            data={"filelist": json.dumps([path], separators=(",", ":"))},
            provider=self.provider_name,
            credential=credential,
            cleanup=True,
        )
        data = require_mapping(raw, self.provider_name)
        if data.get("errno") not in (0, "0"):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "baidu temporary deletion was rejected")

    async def delete_saved_file(self, state, file_id, credential):
        files = await self.list_saved_files(state, credential)
        matching = [item for item in files if item["id"] == file_id and item["parent_id"] == state["folder_id"]]
        if len(matching) != 1:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "baidu saved file is not owned")
        await self._delete_saved_path(matching[0]["path"], credential)

    async def _validate_saved_folder(self, state, credential):
        raw = await request_json(
            self.transport,
            "GET",
            "https://pan.baidu.com/api/filemetas",
            headers=self._headers(credential),
            params={"target": json.dumps([state["folder_id"]]), "dlink": "0"},
            provider=self.provider_name,
            credential=credential,
            cleanup=self._cleanup_read(credential),
        )
        result = require_mapping(raw, self.provider_name)
        items = result.get("info")
        if (
            result.get("errno") not in (0, "0")
            or not isinstance(items, list)
            or len(items) != 1
            or not isinstance(items[0], Mapping)
            or str(items[0].get("fs_id")) != state.get("folder_remote_id")
            or items[0].get("path") != state["folder_id"]
            or items[0].get("isdir") not in (1, "1")
        ):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "baidu saved folder identity changed")

    async def delete_saved_folder(self, state, credential):
        await self._validate_saved_folder(state, credential)
        if await self.list_saved_files(state, credential):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_NOT_OWNED", "baidu saved folder is not empty")
        await self._delete_saved_path(state["folder_id"], credential)


__all__ = ["BaiduWireClient"]
