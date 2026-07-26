from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.sanitization import redact_sensitive_text

_PROVIDER_CONFIG = {
    "quark": ("https://drive-pc.quark.cn/1/clouddrive", "ucpro", "https://pan.quark.cn/", "夸克"),
    "uc": ("https://pc-api.uc.cn/1/clouddrive", "UCBrowser", "https://drive.uc.cn/", "UC"),
}


@dataclass(frozen=True, slots=True)
class QuarkShareSession:
    share_id: str
    stoken: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class QuarkShareEntry:
    fid: str
    parent_fid: str
    name: str
    size: int
    is_dir: bool
    fid_token: str = field(repr=False)
    md5: str | None = None
    sha1: str | None = None


class QuarkShareClient:
    def __init__(self, http_client: Any, *, provider: str = "quark") -> None:
        self.http_client = http_client
        try:
            self.origin, self.product, self.referer, self.display_name = _PROVIDER_CONFIG[provider]
        except KeyError as exc:
            raise ValueError(f"unsupported Quark/UC provider: {provider}") from exc

    async def open_share(self, share_id: str, password: str | None, cookie: str) -> QuarkShareSession:
        body = await self._request(
            "post",
            f"/share/sharepage/token?pr={self.product}&fr=pc",
            cookie,
            json={"pwd_id": share_id, "passcode": password or ""},
        )
        data = body.get("data")
        stoken = data.get("stoken") if isinstance(data, dict) else None
        if not isinstance(stoken, str) or not stoken:
            raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享令牌响应无效")
        return QuarkShareSession(share_id, stoken)

    async def list_entries(self, session: QuarkShareSession, parent_fid: str, cookie: str) -> tuple[QuarkShareEntry, ...]:
        result: list[QuarkShareEntry] = []
        page = 1
        while True:
            body = await self._request(
                "get",
                "/share/sharepage/detail",
                cookie,
                params={
                    "pr": self.product,
                    "fr": "pc",
                    "pwd_id": session.share_id,
                    "stoken": session.stoken,
                    "pdir_fid": parent_fid,
                    "force": "0",
                    "_page": str(page),
                    "_size": "50",
                    "_fetch_total": "1",
                    "_sort": "file_type:asc,file_name:asc",
                },
            )
            data = body.get("data")
            items = data.get("list") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享文件列表响应无效")
            result.extend(self._parse_entry(item) for item in items)
            if len(items) < 50:
                return tuple(result)
            page += 1

    async def create_folder(self, parent_fid: str, name: str, cookie: str) -> str:
        body = await self._request(
            "post",
            f"/file?pr={self.product}&fr=pc",
            cookie,
            json={"pdir_fid": parent_fid, "file_name": name, "dir_path": "", "dir_init_lock": False},
        )
        data = body.get("data")
        fid = data.get("fid") if isinstance(data, dict) else None
        if not isinstance(fid, str) or not fid:
            raise NetdiskRapidError("QUARK_TEMP_FOLDER_CREATE_FAILED", f"{self.display_name}临时目录创建失败")
        return fid

    async def save_entry(self, session: QuarkShareSession, entry: QuarkShareEntry, target_folder_fid: str, cookie: str) -> None:
        await self._request(
            "post",
            f"/share/sharepage/save?pr={self.product}&fr=pc",
            cookie,
            json={
                "fid_list": [entry.fid],
                "fid_token_list": [entry.fid_token],
                "to_pdir_fid": target_folder_fid,
                "pwd_id": session.share_id,
                "stoken": session.stoken,
                "pdir_fid": entry.parent_fid,
                "scene": "link",
            },
        )

    async def delete_entry(self, fid: str, cookie: str) -> None:
        await self._request(
            "post",
            f"/file/delete?pr={self.product}&fr=pc",
            cookie,
            json={"action_type": 2, "filelist": [fid], "exclude_fids": []},
        )

    def _parse_entry(self, item: object) -> QuarkShareEntry:
        if not isinstance(item, dict):
            raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享文件条目无效")
        fid = item.get("fid")
        parent = item.get("pdir_fid")
        name = item.get("file_name")
        size = item.get("size")
        is_dir = item.get("dir")
        fid_token = item.get("share_fid_token")
        if (
            not isinstance(fid, str)
            or not fid
            or not isinstance(parent, str)
            or not isinstance(name, str)
            or not name
            or isinstance(size, bool)
            or not isinstance(size, int)
            or size < 0
            or not isinstance(is_dir, bool)
            or not isinstance(fid_token, str)
            or not fid_token
        ):
            raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享文件条目合同无效")
        md5 = item.get("md5") if isinstance(item.get("md5"), str) else None
        sha1 = item.get("sha1") if isinstance(item.get("sha1"), str) else None
        return QuarkShareEntry(fid, parent, name, size, is_dir, fid_token, md5, sha1)

    async def _request(self, method: str, path: str, cookie: str, **kwargs: object) -> dict[str, object]:
        headers = {
            "Cookie": cookie,
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
            "Referer": self.referer,
        }
        try:
            response = await maybe_await(getattr(self.http_client, method)(self.origin + path, headers=headers, **kwargs))
        except httpx.RequestError as exc:
            raise NetdiskRapidError("QUARK_SHARE_NETWORK_FAILED", f"{self.display_name}分享请求失败") from exc
        try:
            body = await maybe_await(response.json())
        except ValueError as exc:
            raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享响应无效") from exc
        if not isinstance(body, dict):
            raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享响应无效")
        status = body.get("status")
        code = body.get("code")
        if status != 200 or code not in {0, None}:
            self._raise_failure(status, code, body.get("message"), cookie=cookie)
        return body

    def _raise_failure(self, status: object, code: object, message: object, *, cookie: str) -> None:
        if status == 429 or code == 429:
            raise NetdiskRapidError("QUARK_SHARE_RATE_LIMITED", f"{self.display_name}分享请求频繁，请稍后重试")
        if code in {41011, 41013}:
            raise NetdiskRapidError("QUARK_SHARE_PASSWORD_INVALID", f"{self.display_name}分享提取码错误")
        if status == 404 or code in {32003, 41010}:
            raise NetdiskRapidError("QUARK_SHARE_EXPIRED", f"{self.display_name}分享不存在或已失效")
        details = f"status={_diagnostic_scalar(status)}, code={_diagnostic_scalar(code)}"
        upstream_message = _diagnostic_message(message, cookie=cookie)
        suffix = f"：{upstream_message}" if upstream_message else ""
        raise NetdiskRapidError(
            "QUARK_SHARE_RESPONSE_INVALID",
            f"{self.display_name}分享服务返回失败（{details}）{suffix}",
        )


def _diagnostic_scalar(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, int | str):
        return "unknown"
    text = str(value).strip()
    return text[:64] if text else "unknown"


def _diagnostic_message(value: object, *, cookie: str) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return redact_sensitive_text(value.strip(), extra_secrets=(cookie,))[:240]
