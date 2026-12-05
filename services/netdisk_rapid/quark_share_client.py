from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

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


@dataclass(frozen=True, slots=True)
class QuarkDownloadLink:
    """Short-lived provider link without credential-bearing repr fields."""

    url: str = field(repr=False)
    headers: dict[str, str] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        value = str(self.url or "").strip()
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname:
            raise NetdiskRapidError("QUARK_DOWNLOAD_LINK_INVALID", "分享下载地址无效")
        object.__setattr__(self, "url", value)
        object.__setattr__(self, "headers", {str(key): str(item) for key, item in self.headers.items()})


class QuarkShareClient:
    def __init__(self, http_client: Any, *, provider: str = "quark", request_scope=None) -> None:
        self.http_client = http_client
        self.request_scope = request_scope
        try:
            self.origin, self.product, self.referer, self.display_name = _PROVIDER_CONFIG[provider]
        except KeyError as exc:
            raise ValueError(f"unsupported Quark/UC provider: {provider}") from exc
        self.user_agent = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"{provider}-cloud-drive/2.5.20 Chrome/100.0.4896.160 Electron/18.3.5.4-b478491100 Safari/537.36 Channel/pckk_other_ch"
        )
        self._rolled_cookies: dict[str, str] = {}

    def current_cookie(self, cookie: str) -> str:
        return self._rolled_cookies.get(hashlib.sha256(cookie.encode()).hexdigest(), cookie)

    async def open_share(self, share_id: str, password: str | None, cookie: str) -> QuarkShareSession:
        body = await self._request(
            "post",
            f"/share/sharepage/token?pr={self.product}&fr=pc",
            cookie,
            json={"pwd_id": share_id, "passcode": password or "", "share_for_transfer": True},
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
            entries, next_page = await self.list_entries_page(session, parent_fid, cookie, page=page)
            result.extend(entries)
            if next_page is None:
                return tuple(result)
            page = next_page

    async def list_entries_page(self, session: QuarkShareSession, parent_fid: str, cookie: str, *, page: int) -> tuple[tuple[QuarkShareEntry, ...], int | None]:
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
        return tuple(self._parse_entry(item) for item in items), None if len(items) < 50 else page + 1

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

    async def save_entry(self, session: QuarkShareSession, entry: QuarkShareEntry, target_folder_fid: str, cookie: str) -> str:
        body = await self._request(
            "post",
            f"/share/sharepage/save?pr={self.product}&fr=pc",
            cookie,
            json={
                "fid_list": [entry.fid],
                "fid_token_list": [entry.fid_token],
                "exclude_fids": [],
                "to_pdir_fid": target_folder_fid,
                "pwd_id": session.share_id,
                "stoken": session.stoken,
                "pdir_fid": "0",
                "pdir_save_all": False,
                "scene": "link",
            },
        )
        data = body.get("data")
        task_id = data.get("task_id") if isinstance(data, dict) else None
        if not isinstance(task_id, str) or not task_id.strip():
            raise NetdiskRapidError("QUARK_SAVE_OUTCOME_UNKNOWN", f"{self.display_name}转存任务凭据缺失")
        return task_id

    async def wait_save_task(
        self, task_id: str, target_folder_fid: str, cookie: str, *, attempts: int = 16, wait_seconds: float | None = None, poll_seconds: float = 0.25
    ) -> str:
        if not task_id or not target_folder_fid or attempts < 1:
            raise NetdiskRapidError("QUARK_SAVE_TASK_INVALID", f"{self.display_name}转存任务参数无效")
        import math

        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_seconds if wait_seconds else None
        waited = 0.0
        poll_seconds = max(0.25, poll_seconds)
        rounds = attempts if wait_seconds is None else math.ceil(wait_seconds / poll_seconds) + 1
        for retry in range(rounds):
            if wait_seconds is None:
                await asyncio.sleep(min(0.2 * (2 ** min(retry, 3)), 1.0))
            elif retry:
                assert deadline is not None
                remaining = min(wait_seconds - waited, deadline - loop.time())
                if remaining <= 0:
                    break
                delay = min(poll_seconds, remaining)
                await asyncio.sleep(delay)
                waited += delay
            try:
                # Zero keeps the immediate first check. Legacy callers without a limit retain their retry schedule.
                async with asyncio.timeout_at(deadline):
                    body = await self._request(
                        "get", "/task", cookie, params={"pr": self.product, "fr": "pc", "task_id": task_id, "retry_index": str(retry + 1)}
                    )
            except TimeoutError:
                if deadline is None:
                    raise
                break
            data = body.get("data")
            if not isinstance(data, dict):
                raise NetdiskRapidError("QUARK_SAVE_TASK_INVALID", f"{self.display_name}转存任务响应无效")
            saved = data.get("save_as")
            if isinstance(saved, dict) and saved.get("save_as_top_fids"):
                fids = saved["save_as_top_fids"]
                if (
                    not isinstance(fids, list)
                    or len(fids) != 1
                    or not isinstance(fids[0], str)
                    or not fids[0].strip()
                    or saved.get("to_pdir_fid") != target_folder_fid
                ):
                    raise NetdiskRapidError("QUARK_SAVE_TASK_INVALID", f"{self.display_name}转存结果目录或文件凭据无效")
                return fids[0]
            if data.get("status") in (2, "2", 3, "3"):
                raise NetdiskRapidError("QUARK_SAVE_TASK_INVALID", f"{self.display_name}转存任务没有可核验的文件结果")
        raise NetdiskRapidError("QUARK_SAVE_TASK_PENDING", f"{self.display_name}转存任务仍在处理中")

    async def delete_entry(self, fid: str, cookie: str) -> None:
        await self._request(
            "post",
            f"/file/delete?pr={self.product}&fr=pc",
            cookie,
            json={"action_type": 2, "filelist": [fid], "exclude_fids": []},
        )

    async def download_entry(
        self,
        session: QuarkShareSession | None,
        entry: QuarkShareEntry,
        cookie: str,
    ) -> QuarkDownloadLink:
        """Resolve a share entry to a short-lived provider download URL."""

        fields: dict[str, object] = {"fids": [entry.fid]}
        if session is not None:
            fields.update({"fids_token": [entry.fid_token], "pwd_id": session.share_id, "stoken": session.stoken, "speedup_session": ""})
        body = await self._request(
            "post",
            f"/file/download?pr={self.product}&entry=ft&fr=pc",
            cookie,
            json=fields,
        )
        data = body.get("data")
        item: object = data
        if isinstance(data, list):
            item = data[0] if data else None
        elif isinstance(data, dict):
            item = data.get("list") or data.get("items") or data
            if isinstance(item, list):
                item = item[0] if item else None
        if not isinstance(item, dict):
            raise NetdiskRapidError("QUARK_DOWNLOAD_LINK_INVALID", f"{self.display_name}分享下载地址响应无效")
        url = item.get("download_url") or item.get("url") or item.get("downloadUrl")
        if not isinstance(url, str) or not url.strip():
            raise NetdiskRapidError("QUARK_DOWNLOAD_LINK_INVALID", f"{self.display_name}分享下载地址缺失")
        raw_headers = item.get("headers")
        cookie = self.current_cookie(cookie)
        headers = {"Cookie": cookie, "Referer": self.referer, "User-Agent": self.user_agent}
        if isinstance(raw_headers, dict):
            headers.update(raw_headers)
        headers["Cookie"] = cookie
        headers["User-Agent"] = self.user_agent
        headers.setdefault("Referer", self.referer)
        return QuarkDownloadLink(url, headers)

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
        original_cookie = cookie
        cookie = self.current_cookie(cookie)
        headers = {
            "Cookie": cookie,
            "Content-Type": "application/json",
            "User-Agent": self.user_agent,
            "Referer": self.referer,
        }
        try:
            from contextlib import nullcontext

            async with self.request_scope(method, path, kwargs) if self.request_scope else nullcontext():
                response = await maybe_await(getattr(self.http_client, method)(self.origin + path, headers=headers, **kwargs))
        except httpx.RequestError as exc:
            raise NetdiskRapidError("QUARK_SHARE_NETWORK_FAILED", f"{self.display_name}分享请求失败") from exc
        response_cookies = getattr(response, "cookies", None)
        puus = response_cookies.get("__puus") if isinstance(response_cookies, httpx.Cookies) else None
        if isinstance(puus, str) and puus:
            parts = [part.strip() for part in cookie.split(";") if part.strip() and part.strip().split("=", 1)[0] != "__puus"]
            parts.append(f"__puus={puus}")
            updated_cookie = "; ".join(parts)
            self._rolled_cookies[hashlib.sha256(original_cookie.encode()).hexdigest()] = updated_cookie
            self._rolled_cookies[hashlib.sha256(cookie.encode()).hexdigest()] = updated_cookie
        http_status = getattr(response, "status_code", None)
        if isinstance(http_status, bool) or not isinstance(http_status, int):
            http_status = None
        try:
            body = await maybe_await(response.json())
        except ValueError as exc:
            if http_status is not None and not 200 <= http_status < 300:
                self._raise_failure(http_status, None, None, cookie=cookie)
            raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享响应无效") from exc
        if not isinstance(body, dict):
            if http_status is not None and not 200 <= http_status < 300:
                self._raise_failure(http_status, None, None, cookie=cookie)
            raise NetdiskRapidError("QUARK_SHARE_RESPONSE_INVALID", f"{self.display_name}分享响应无效")
        body_status = body.get("status")
        code = body.get("code")
        status = http_status if http_status is not None and not 200 <= http_status < 300 else body_status
        if status != 200 or code not in {0, None}:
            self._raise_failure(status, code, body.get("message"), cookie=cookie)
        return body

    def _raise_failure(self, status: object, code: object, message: object, *, cookie: str) -> None:
        if status == 429 or code == 429:
            raise NetdiskRapidError("QUARK_SHARE_RATE_LIMITED", f"{self.display_name}分享请求频繁，请稍后重试")
        # 41011 也用于已失效分享；明确的 404 应优先于复用的提取码错误码。
        if status == 404 or code in {14001, 32003, 41010}:
            raise NetdiskRapidError("QUARK_SHARE_EXPIRED", f"{self.display_name}分享不存在或已失效")
        if code in {41011, 41013}:
            raise NetdiskRapidError("QUARK_SHARE_PASSWORD_INVALID", f"{self.display_name}分享提取码错误")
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
