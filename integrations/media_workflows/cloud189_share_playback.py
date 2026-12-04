"""Read a Cloud189 share and obtain the signed original-file playback URL."""

import json
import re
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

import httpx

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.strm import PlaybackTarget
from integrations.media_workflows.cloud_drive import _nonnegative, _safe_name
from services.netdisk_rapid.native.providers.cloud189_wire import Cloud189WireClient

MAX_ENTRIES = 5000


def _page_lists(result):
    listing = result.get("fileListAO")
    if not isinstance(listing, dict) or not ("fileList" in listing or "folderList" in listing):
        raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云未返回完整目录页")
    folders, files = listing.get("folderList", []), listing.get("fileList", [])
    if not isinstance(folders, list) or not isinstance(files, list):
        raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云目录页格式无效")
    return listing, folders, files


def _page_count(listing, expected_count):
    if "count" not in listing:
        return expected_count
    try:
        count = _nonnegative(listing["count"])
    except ValueError:
        raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云目录分页总数无效") from None
    if expected_count is not None and expected_count != count:
        raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云目录分页总数已改变")
    return count


class Cloud189Share:
    def __init__(self, drive):
        if drive.provider_id != "cloud189":
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "天翼云分享需要已验证的天翼云账号")
        self.drive = drive

    async def _web(self, url, params):
        headers = {"Accept": "application/json", "User-Agent": "SubNotifyHub/2"}
        if self.drive._credentials["cookie"]:
            headers["Cookie"] = self.drive._credentials["cookie"]
        return await self.drive._request("GET", url, headers=headers, params=params)

    async def _info(self, source):
        info = await self._web(Cloud189WireClient.share_info_url, {"shareCode": source["share_code"]})
        sid = str(info.get("shareId") or "")
        if str(info.get("shareMode")) == "1" or sid in {"", "0"}:
            if not source["password"]:
                raise MediaWorkflowError("VALIDATION_ERROR", "该天翼云分享需要访问码")
            checked = await self._web(Cloud189WireClient.access_code_url, {"shareCode": source["share_code"], "accessCode": source["password"]})
            observed = str(checked.get("shareId") or "")
            if sid not in {"", "0", observed}:
                raise MediaWorkflowError("PLAN_STALE", "天翼云分享身份发生变化")
            sid = observed
        if not re.fullmatch(r"[1-9][0-9]{0,23}", sid):
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "天翼云未确认分享身份")
        if source.get("share_id", sid) != sid:
            raise MediaWorkflowError("PLAN_STALE", "天翼云分享身份发生变化")
        return sid, info

    def _leaf(self, item, parent, prefix):
        name = item.get("name") or item.get("fileName")
        if not _safe_name(name):
            raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享包含无效文件名")
        try:
            size = _nonnegative(item.get("size", item.get("fileSize")))
        except ValueError:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享文件缺少有效大小") from None
        return {
            "id": self.drive._id(str(item.get("id") or item.get("fileId")), allow_root=False),
            "parent_id": parent,
            "relative_path": str(prefix / name),
            "size": size,
            "md5": str(item.get("md5") or item.get("fileMD5") or "").casefold(),
        }

    async def _directory(self, sid, info, source, parent):
        seen = set()
        expected_count = None
        for page in range(1, MAX_ENTRIES + 2):
            result = await self._web(
                Cloud189WireClient.share_list_url,
                {
                    "shareId": sid,
                    "fileId": parent,
                    "shareDirFileId": parent,
                    "shareMode": info.get("shareMode") or "3",
                    "accessCode": source["password"],
                    "isFolder": "true",
                    "pageNum": page,
                    "pageSize": 100,
                    "orderBy": "filename",
                    "descending": "false",
                },
            )
            listing, folders, files = _page_lists(result)
            expected_count = _page_count(listing, expected_count)
            if not files and not folders:
                if expected_count is not None and expected_count != len(seen):
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云目录分页尚未完整返回")
                return
            for children, is_dir in ((folders, True), (files, False)):
                for entry in children:
                    if not isinstance(entry, dict) or not _safe_name(entry.get("name")):
                        raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享目录项无效")
                    identifier = self.drive._id(str(entry.get("id")), allow_root=False)
                    if identifier in seen or len(seen) >= MAX_ENTRIES:
                        raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享分页重复或超出清单上限")
                    seen.add(identifier)
                    yield entry, identifier, is_dir
        raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享超出分页上限")

    async def manifest(self, source):
        sid, info = await self._info(source)
        root = self.drive._id(str(info.get("fileId")), allow_root=False)
        is_folder = str(info.get("isFolder")).lower()
        if is_folder in {"0", "false"}:
            return {"share_id": sid, "entries": [self._leaf(info, "", PurePosixPath())]}
        if is_folder not in {"1", "true"}:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "无法确认天翼云分享根目录类型")
        pending = [(root, PurePosixPath())]
        seen = {root}
        leaves = []
        while pending:
            parent, prefix = pending.pop()
            async for entry, identifier, is_dir in self._directory(sid, info, source, parent):
                if identifier in seen or len(seen) > MAX_ENTRIES:
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享目录存在重复条目或超出上限")
                seen.add(identifier)
                if is_dir:
                    pending.append((identifier, prefix / entry["name"]))
                else:
                    leaves.append(self._leaf(entry, parent, prefix))
        return {"share_id": sid, "entries": sorted(leaves, key=lambda leaf: (leaf["relative_path"], leaf["id"]))}

    async def resolve(self, source, leaf, user_agent):
        sid, info = await self._info(source)
        if leaf["parent_id"]:
            current = None
            async for item, identifier, is_dir in self._directory(sid, info, source, leaf["parent_id"]):
                if identifier == leaf["id"] and not is_dir:
                    current = self._leaf(item, leaf["parent_id"], PurePosixPath(leaf["relative_path"]).parent)
                    break
        else:
            current = self._leaf(info, "", PurePosixPath())
        if current != leaf:
            raise MediaWorkflowError("PLAN_STALE", "分享文件与已签发的 STRM 身份不匹配")
        data = await self.drive._signed("GET", "/open/file/getFileDownloadUrl.action", params={"fileId": leaf["id"], "shareId": sid, "dt": "1"})
        url = self.drive._download_url(data.get("fileDownloadUrl"))
        if urlsplit(url).hostname in {"cloud.189.cn", "dlink.cloud.189.cn"}:
            url = await self._ticket(url)
        return PlaybackTarget(url, {}, None, False, False)

    async def _ticket(self, url):
        headers = {"Range": "bytes=0-8191", "Accept-Encoding": "identity", "User-Agent": "SubNotifyHub/2"}
        if urlsplit(url).hostname == "cloud.189.cn" and self.drive._credentials["cookie"]:
            headers["Cookie"] = self.drive._credentials["cookie"]
        try:
            response = await self.drive._client.send(httpx.Request("GET", url, headers=headers), stream=True, follow_redirects=False, auth=None)
            try:
                if response.is_redirect:
                    location = response.headers.get("Location")
                elif response.status_code == 200 and "json" in response.headers.get("Content-Type", "").lower():
                    body = bytearray()
                    async for chunk in response.aiter_bytes(2048):
                        body.extend(chunk)
                        if len(body) > 8192:
                            raise ValueError
                    data = json.loads(body)
                    location = data.get("fileDownloadUrl") or data.get("location") if isinstance(data, dict) else None
                else:
                    location = None
                if not isinstance(location, str) or not location:
                    raise ValueError
                return self.drive._download_url(urljoin(url, location))
            finally:
                await response.aclose()
        except (ValueError, httpx.HTTPError):
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "无法解析天翼云门户返回的下载地址", retryable=True) from None
