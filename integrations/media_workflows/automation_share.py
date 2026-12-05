"""Account-bound share listing and single-file save for Quark, UC and Cloud189."""

import json

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.cloud189_share_playback import Cloud189Share
from integrations.media_workflows.cloud_drive import _safe_name
from services.media_workflows.cloud_pacing import current_pacing, transfer_wait_seconds
from services.netdisk_rapid.errors import NetdiskRapidError


class AutoSaveShare:
    def __init__(self, drive):
        self.drive = drive

    async def _check(self, binding, credential):
        if (self.drive.provider_id, self.drive.binding_id) != (credential["provider"], binding) or credential["binding_id"] != binding:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "分享来源与转存目标的网盘账号不符")

    async def _list(self, credential, parent_id, cursor):
        if self.drive.provider_id == "cloud189":
            return await self._list_cloud189(credential, parent_id, cursor)
        return await self._list_quark(credential, parent_id, cursor)

    async def _list_cloud189(self, credential, parent_id, cursor):
        if cursor is not None:
            raise MediaWorkflowError("INVALID_CURSOR", "天翼云分享已完整返回")
        cloud = Cloud189Share(self.drive)
        sid, info = await cloud._info(credential)
        is_folder = str(info.get("isFolder")).lower()
        if is_folder not in {"true", "false", "1", "0"}:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享根条目类型不明")
        root = self.drive._id(str(info.get("fileId")), allow_root=False)
        if is_folder in {"false", "0"}:
            if parent_id != "0":
                raise MediaWorkflowError("NOT_FOUND", "天翼云单文件分享没有子目录")
            name = info.get("fileName") or info.get("name")
            entries = [(info, root, False, name)]
        else:
            parent = root if parent_id == "0" else self.drive._id(parent_id, allow_root=False)
            entries = [(item, fid, directory, item["name"]) async for item, fid, directory in cloud._directory(sid, info, credential, parent)]
        projected = []
        for item, fid, directory, name in entries:
            size = None if directory else item.get("size", item.get("fileSize"))
            if not _safe_name(name) or not directory and not (type(size) is int and size >= 0 or isinstance(size, str) and size.isascii() and size.isdigit()):
                raise MediaWorkflowError("SCAN_INCOMPLETE", "天翼云分享条目名称或大小无效")
            projected.append({"id": fid, "name": name, "is_dir": directory, "size": None if directory else int(size), "sha1": None})
        return projected, None, sid, {}

    async def _list_quark(self, credential, parent_id, cursor):
        client = self.drive._quark
        cookie = self.drive._credentials["cookie"]
        session = await client.open_share(credential["share_code"], credential["password"], cookie)
        if cursor is None:
            page, previous_total = 1, None
        else:
            try:
                page, previous_total = json.loads(cursor)
                if type(page) is not int or page < 2 or type(previous_total) is not int:
                    raise ValueError
            except (ValueError, TypeError):
                raise MediaWorkflowError("INVALID_CURSOR", "分享目录游标无效") from None
        payload = await client._request(
            "get",
            "/share/sharepage/detail",
            cookie,
            params={
                "pr": client.product,
                "fr": "pc",
                "pwd_id": session.share_id,
                "stoken": session.stoken,
                "pdir_fid": parent_id,
                "force": "0",
                "_page": str(page),
                "_size": "50",
                "_fetch_total": "1",
                "_sort": "file_type:asc,file_name:asc",
            },
        )
        items = (payload.get("data") or {}).get("list")
        total = (payload.get("metadata") or {}).get("_total")
        if not isinstance(items, list) or type(total) is not int or not 0 <= total <= 5000 or previous_total not in {None, total}:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "网盘分享分页缺少稳定的总数")
        if len(items) != min(50, max(0, total - (page - 1) * 50)):
            raise MediaWorkflowError("SCAN_INCOMPLETE", "网盘分享分页与总数不符")
        rows = [client._parse_entry(item) for item in items]
        if any(row.parent_fid != parent_id or not _safe_name(row.name) or row.fid == parent_id for row in rows):
            raise MediaWorkflowError("SCAN_INCOMPLETE", "网盘分享文件归属或名称无效")
        projected = [{"id": row.fid, "name": row.name, "size": row.size, "is_dir": row.is_dir, "sha1": row.sha1} for row in rows]
        return projected, json.dumps((page + 1, total)) if page * 50 < total else None, session, {row.fid: row for row in rows}

    async def automation_share_page(self, binding, credential, parent, cursor):
        await self._check(binding, credential)
        try:
            rows, following, _, _ = await self._list(credential, parent, cursor)
        except NetdiskRapidError:
            raise MediaWorkflowError("SHARE_SOURCE_UNAVAILABLE", "无法完整读取网盘分享") from None
        return rows, following, following is None

    async def automation_receive(self, binding, credential, source_id, source_parent, parent):
        await self._check(binding, credential)
        if self.drive._id(parent, allow_root=False) != parent:
            raise MediaWorkflowError("VALIDATION_ERROR", "接收暂存目录无效")
        cursor = None
        try:
            while True:
                rows, cursor, session, tokens = await self._list(credential, source_parent, cursor)
                selected = next((item for item in rows if item["id"] == source_id and not item["is_dir"]), None)
                if selected is not None:
                    break
                if cursor is None:
                    raise MediaWorkflowError("NOT_FOUND", "分享文件已不存在")
            if self.drive.provider_id == "cloud189":
                payload = {
                    "type": "SHARE_SAVE",
                    "shareId": session,
                    "targetFolderId": parent,
                    "taskInfos": json.dumps([{"fileId": source_id, "fileName": selected["name"], "isFolder": 0}], ensure_ascii=False),
                }
                response = await self.drive._signed("POST", "/batch/createBatchTask.action", data=payload, write=True)
                if not (task := response.get("taskId")):
                    raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "天翼云未返回转存任务身份")
                await self.drive._poll_cloud189("SHARE_SAVE", str(task))
            else:
                client = self.drive._quark
                cookie = self.drive._credentials["cookie"]
                task = await client.save_entry(session, tokens[source_id], parent, cookie)
                config = current_pacing(self.drive.pacer.config)
                await client.wait_save_task(
                    task,
                    parent,
                    cookie,
                    wait_seconds=transfer_wait_seconds(config, self.drive.provider_id, 1),
                    poll_seconds=max(0.25, config.task_status_check_seconds * config.delay_multiplier),
                )
        except NetdiskRapidError:
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "网盘分享转存结果需要核验") from None
