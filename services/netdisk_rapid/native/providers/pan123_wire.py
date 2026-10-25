from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from domain.netdisk_connections.models import CredentialPayload
from integrations.netdisk_connections.providers.pan123_web import signed_query
from services.netdisk_rapid.errors import NetdiskRapidError

from .pan123_owned import Pan123OwnedDownloadMixin
from .wire import credential_values, find_entry, maybe_await, nested_data, request_json, require_mapping

_DOWNLOAD_HOSTS = ("123pan.com", "123pan.cn", "123189.com", "123295.com", "cjjd18.com", "cjjd19.com")


def _validate_download_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        raise NetdiskRapidError("NATIVE_DOWNLOAD_HOST_REJECTED", "123pan download URL is invalid") from None
    if (
        parsed.scheme != "https"
        or port not in (None, 443)
        or parsed.username
        or parsed.password
        or not any(host == suffix or host.endswith("." + suffix) for suffix in _DOWNLOAD_HOSTS)
    ):
        raise NetdiskRapidError("NATIVE_DOWNLOAD_HOST_REJECTED", "123pan download host is not allowed")
    return url


class Pan123WireClient(Pan123OwnedDownloadMixin):
    provider_name = "pan123"
    share_url = "https://yun.123pan.com/b/api/share/get"
    download_url = "https://yun.123pan.com/b/api/share/download/info"
    anonymous_download_url = "https://www.123pan.cn/b/api/share/download/info"

    def __init__(self, transport: Any, provider: Any | None = None) -> None:
        del provider
        self.transport = transport

    def _headers(self, credential: CredentialPayload | None) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) SubNotifyHub/2"}
        if credential is not None:
            values = credential_values(credential)
            token = str(values.get("access_token") or "").strip()
            if (
                (values.get("credential_protocol") or values.get("auth_protocol")) != "pan123_web"
                or not token
                or any(key in values for key in ("client_id", "client_secret", "cookie", "refresh_token"))
            ):
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "123pan share requires a verified Web credential")
            headers["Authorization"] = f"Bearer {token}"
        headers.update({"Origin": "https://yun.123pan.com", "Referer": "https://yun.123pan.com/", "platform": "web", "app-version": "3"})
        return headers

    @staticmethod
    def _signed_query(path: str, values: Mapping[str, object]) -> dict[str, object]:
        return signed_query(path, values)

    async def resolve_root(self, *, share_id: str, password: str | None, credential: CredentialPayload | None) -> Mapping[str, object]:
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
        page = int(cursor) if cursor and str(cursor).isdigit() else 1
        params = self._signed_query(
            "/b/api/share/get",
            {
                "limit": "100",
                "next": "0",
                "orderBy": "file_id",
                "orderDirection": "desc",
                "parentFileId": "0" if parent_ref in {"", "0", "/", "root"} else parent_ref,
                "Page": str(page),
                "shareKey": share_id,
                "SharePwd": password or "",
            },
        )
        raw = await request_json(self.transport, "GET", self.share_url, headers=self._headers(credential), params=params, provider=self.provider_name)
        payload = require_mapping(raw, self.provider_name)
        if payload.get("code") not in (0, "0", 200, "200", None):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan share response rejected")
        data = nested_data(payload, self.provider_name)
        items = data.get("InfoList")
        if not isinstance(items, (list, tuple)):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan share list is invalid")
        normalized: list[dict[str, object]] = []
        for item in items:
            if not isinstance(item, Mapping):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan share entry is invalid")
            file_id = str(item.get("FileId") or "").strip()
            name = str(item.get("FileName") or "").strip()
            if not file_id or not name:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan share entry is incomplete")
            normalized.append(
                {
                    "id": file_id,
                    "name": name,
                    "size": item.get("Size", 0),
                    "is_dir": item.get("Type") == 1,
                    "md5": item.get("Etag"),
                    "etag": item.get("Etag"),
                    "s3key_flag": item.get("S3KeyFlag"),
                    "share_id": share_id,
                }
            )
        next_value = data.get("Next")
        next_cursor = None if not items or next_value in ("-1", -1) else str(page + 1)
        return {"items": normalized, "next_cursor": next_cursor, "total": data.get("Total")}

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
        raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "123pan source entry is unavailable")

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        share_id = str(source.get("share_id") or source.get("shareKey") or "").strip()
        file_id = str(source.get("entry_ref") or source.get("file_id") or source.get("fileId") or "").strip()
        body = {
            "driveId": "0",
            "shareKey": share_id,
            "SharePwd": password or "",
            "etag": str(source.get("etag") or source.get("md5") or ""),
            "fileId": file_id,
            "s3keyFlag": str(source.get("s3key_flag") or source.get("S3KeyFlag") or ""),
            "size": source.get("size", 0),
            "FileName": str(source.get("name") or source.get("file_name") or ""),
        }
        url, headers, params = self._download_request(credential)
        raw = await self._owned_download_payload(source, file_id, credential)
        if raw is None:
            raw = await request_json(self.transport, "POST", url, headers=headers, params=params, json=body, provider=self.provider_name)
        payload = require_mapping(raw, self.provider_name)
        _require_download_success(payload)
        data = nested_data(payload, self.provider_name)
        url = str(data.get("DownloadURL") or data.get("DownloadUrl") or data.get("downloadUrl") or "").strip()
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "123pan download URL is unavailable")
        _validate_download_url(url)
        original = urlsplit(url)
        params = parse_qs(original.query).get("params", [])
        if params:
            try:
                url = base64.b64decode(params[0], validate=True).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan download params are invalid") from None
        _validate_download_url(url)
        try:
            response = await maybe_await(self.transport.get(url, headers={"Referer": "https://yun.123pan.com/"}, follow_redirects=False))
        except httpx.RequestError as exc:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "123pan download resolution failed") from exc
        status = getattr(response, "status_code", None)
        if status == 302:
            resolved = str(response.headers.get("Location") or "").strip()
        elif isinstance(status, int) and not isinstance(status, bool) and 200 <= status < 300:
            try:
                payload = require_mapping(await maybe_await(response.json()), self.provider_name)
            except ValueError:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan download resolution returned invalid JSON") from None
            resolved = str(nested_data(payload, self.provider_name).get("redirect_url") or "").strip()
        else:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "123pan download resolution was rejected")
        if not resolved:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "123pan resolved download URL is unavailable")
        resolved = _validate_download_url(urljoin(url, resolved))
        return {"url": resolved, "headers": {"Referer": f"{original.scheme}://{original.netloc}/"}}

    def _download_request(self, credential):
        if credential is not None:
            return self.download_url, self._headers(credential), self._signed_query("/b/api/share/download/info", {})
        return (
            self.anonymous_download_url,
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36",
                "Referer": "https://www.123pan.cn/",
                "Origin": "https://www.123pan.cn",
                "Accept": "application/json,text/plain,*/*",
                "platform": "android",
                "app-version": "43",
                "Content-Type": "application/json;charset=UTF-8",
            },
            {},
        )


__all__ = ["Pan123WireClient"]


def _require_download_success(payload):
    code = payload.get("code")
    if code in (5113, "5113"):
        raise NetdiskRapidError("SOURCE_SHARE_TRAFFIC_EXHAUSTED", "123 分享方提取流量包不足（5113），请由分享方补足流量")
    if code in (5112, "5112"):
        if "流量" in str(payload.get("message") or ""):
            raise NetdiskRapidError("SOURCE_SHARE_TRAFFIC_EXHAUSTED", "123 分享方提取流量不足（5112），请由分享方补足流量")
        raise NetdiskRapidError("NATIVE_DOWNLOAD_LOGIN_REQUIRED", "123 网盘要求登录或付费后下载（5112）")
    if type(code) not in (int, str) or code not in (0, "0"):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "123pan download response rejected")
