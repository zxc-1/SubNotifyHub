from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from httpx import HTTPError

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError

from .generic import _integer
from .wire import RefreshCredentialTracker, credential_cache_key, credential_values, maybe_await, nested_data, request_json, require_mapping


class PikPakWireClient(RefreshCredentialTracker):
    provider_name = "pikpak"
    token_url = "https://user.mypikpak.net/v1/auth/token"
    client_id_default = "YUMx5nI8ZU8Ap8pm"
    client_secret_default = ""
    captcha_url = "https://user.mypikpak.net/v1/shield/captcha/init"
    share_url = "https://api-drive.mypikpak.net/drive/v1/share"
    detail_url = "https://api-drive.mypikpak.net/drive/v1/share/detail"
    file_info_url = "https://api-drive.mypikpak.net/drive/v1/share/file_info"

    def __init__(self, transport: Any, provider: Any | None = None) -> None:
        del provider
        super().__init__()
        self.transport = transport
        self._pass_code_tokens: dict[tuple[str, str, str], str] = {}
        self._access_token_cache: dict[str, str] = {}
        self._captcha_tokens: dict[str, str] = {}

    async def _access_token(self, credential: CredentialPayload | None) -> str:
        values = credential_values(credential)
        credential_key = credential_cache_key(credential)
        cached = self._access_token_cache.get(credential_key)
        if cached:
            return cached
        async with self._credential_refresh_lock(credential):
            cached = self._access_token_cache.get(credential_key)
            if cached:
                return cached
            refresh = str(values.get("refresh_token") or "").strip()
            access = ""
            if refresh:

                async def exchange():
                    raw = await request_json(
                        self.transport,
                        "POST",
                        self.token_url,
                        headers={"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "SubNotifyHub/2"},
                        json={
                            "client_id": str(values.get("client_id") or self.client_id_default),
                            "client_secret": str(values.get("client_secret") or self.client_secret_default),
                            "grant_type": "refresh_token",
                            "refresh_token": refresh,
                        },
                        provider=self.provider_name,
                        credential=credential,
                    )
                    payload = require_mapping(raw, self.provider_name)
                    if str(payload.get("error") or "").strip():
                        raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak refresh token was rejected")
                    return self._prepare_refreshed_credential(credential, payload, self.provider_name)

                access = await self._refresh_access_token(credential, exchange)
            else:
                access = str(values.get("access_token") or values.get("token") or "").strip()
            if not access:
                if not str(values.get("device_id") or "").strip():
                    raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak device identity is unavailable")
                if not str(self._captcha_tokens.get(credential_key) or values.get("captcha_token") or values.get("x_captcha_token") or "").strip():
                    raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "pikpak anonymous share captcha is unavailable")
                return ""
            self._access_token_cache[credential_key] = access
            return access

    def _headers(self, credential: CredentialPayload | None) -> dict[str, str]:
        values = credential_values(credential)
        token = str(self._access_token_cache.get(credential_cache_key(credential)) or values.get("access_token") or values.get("token") or "").strip()
        device_id = str(values.get("device_id") or "").strip()
        if not device_id:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak device identity is unavailable")
        captcha = str(self._captcha_tokens.get(credential_cache_key(credential)) or values.get("captcha_token") or values.get("x_captcha_token") or "").strip()
        headers = {
            "Accept": "application/json",
            "User-Agent": str(values.get("user_agent") or "SubNotifyHub/2"),
            "X-Device-ID": device_id,
            "X-Client-ID": str(values.get("client_id") or "YUMx5nI8ZU8Ap8pm"),
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if captcha:
            headers["X-Captcha-Token"] = captcha
        return headers

    async def _refresh_captcha(self, method: str, url: str, credential: CredentialPayload | None) -> None:
        values = credential_values(credential)
        required = ("captcha_sign", "captcha_timestamp", "client_version", "package_name")
        if any(not str(values.get(key) or "").strip() for key in required):
            raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "pikpak captcha signature materials are unavailable")
        headers = self._headers(credential)
        body = {
            "action": f"{method.upper()}:{urlsplit(url).path}",
            "client_id": headers["X-Client-ID"],
            "device_id": headers["X-Device-ID"],
            "captcha_token": headers.get("X-Captcha-Token", ""),
            "meta": {
                "captcha_sign": str(values["captcha_sign"]),
                "timestamp": str(values["captcha_timestamp"]),
                "client_version": str(values["client_version"]),
                "package_name": str(values["package_name"]),
                "user_id": str(getattr(credential, "principal_key", "") or ""),
            },
        }
        payload, status = await self._request_once("POST", self.captcha_url, credential, json=body)
        token = payload.get("captcha_token")
        if status >= 400 or payload.get("error_code") not in (None, 0, "0") or not isinstance(token, str) or not token.strip():
            raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "pikpak captcha verification is required")
        self._captcha_tokens[credential_cache_key(credential)] = token

    async def _request_once(self, method: str, url: str, credential: CredentialPayload | None, **kwargs: object) -> tuple[Mapping[str, object], int]:
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        if scope is not None:
            await scope.validate()
        elif credential is not None and current_native_scope(provider_id=self.provider_name) is not None:
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING", "pikpak credential has no active account lease")
        try:
            response = await maybe_await(getattr(self.transport, method.lower())(url, headers=self._headers(credential), follow_redirects=False, **kwargs))
        except NetdiskRapidError:
            raise
        except (HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "pikpak request failed") from exc
        status = getattr(response, "status_code", None)
        if type(status) is not int or not 200 <= status <= 599:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "pikpak returned an invalid HTTP status")
        if status == 429:
            raise NetdiskRapidError("NATIVE_PROVIDER_RATE_LIMITED", "pikpak request is rate limited")
        if status >= 500:
            raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", "pikpak request failed")
        try:
            payload = require_mapping(await maybe_await(response.json()), self.provider_name)
        except ValueError:
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "pikpak returned invalid JSON") from None
        return payload, status

    async def _request(self, method: str, url: str, credential: CredentialPayload | None, *, params: Mapping[str, object]) -> Mapping[str, object]:
        for attempt in range(2):
            payload, status = await self._request_once(method, url, credential, params=params)
            code = payload.get("error_code")
            if code in (9, "9"):
                if attempt:
                    raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "pikpak captcha verification is required")
                await self._refresh_captcha(method, url, credential)
                continue
            if code in (10, "10"):
                raise NetdiskRapidError("NATIVE_PROVIDER_RATE_LIMITED", "pikpak request is rate limited")
            if status >= 400 or code not in (None, 0, "0") or payload.get("error"):
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak request was rejected")
            return payload
        raise NetdiskRapidError("NATIVE_CAPTCHA_REQUIRED", "pikpak captcha verification is required")

    async def _share_request(
        self, url: str, share_id: str, password: str | None, credential: CredentialPayload | None, params: dict[str, object]
    ) -> Mapping[str, object]:
        for attempt in range(2):
            payload = await self._request("GET", url, credential, params=params)
            data = nested_data(payload, self.provider_name)
            status = str(data.get("share_status") or payload.get("share_status") or "OK")
            if status in {"OK", "ok"}:
                return payload
            if status in {"PASS_CODE_EMPTY", "PASS_CODE_ERROR"} and password and not attempt:
                self._pass_code_tokens.pop((credential_cache_key(credential), share_id, password), None)
                params["pass_code_token"] = await self._pass_token(share_id, password, credential)
                continue
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak share is not accessible")
        raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak share is not accessible")

    async def _pass_token(self, share_id: str, password: str | None, credential: CredentialPayload | None) -> str:
        if not password:
            return ""
        cache_key = (credential_cache_key(credential), share_id, password or "")
        cached = self._pass_code_tokens.get(cache_key)
        if cached:
            return cached
        raw = await self._request(
            "GET", self.share_url, credential, params={"share_id": share_id, "pass_code": password, "thumbnail_size": "SIZE_LARGE", "limit": "100"}
        )
        payload = require_mapping(raw, self.provider_name)
        token = str(payload.get("pass_code_token") or nested_data(payload, self.provider_name).get("pass_code_token") or "").strip()
        if not token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak share pass code token is unavailable")
        self._pass_code_tokens[cache_key] = token
        return token

    async def resolve_root(self, *, share_id: str, password: str | None, credential: CredentialPayload | None) -> Mapping[str, object]:
        await self._access_token(credential)
        token = await self._pass_token(share_id, password, credential)
        return {"entry_ref": "root", "entry_path": "/", "is_dir": True, "pass_code_token": token}

    async def list_share(
        self,
        *,
        share_id: str,
        parent_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        cursor: str | None = None,
    ) -> Mapping[str, object]:
        await self._access_token(credential)
        token = await self._pass_token(share_id, password, credential)
        params: dict[str, object] = {
            "parent_id": "" if parent_ref in {"", "0", "/", "root"} else parent_ref,
            "share_id": share_id,
            "thumbnail_size": "SIZE_LARGE",
            "with_audit": "true",
            "limit": "100",
            "filters": '{"phase":{"eq":"PHASE_TYPE_COMPLETE"},"trashed":{"eq":false}}',
            "page_token": cursor or "",
            "pass_code_token": token,
        }
        raw = await self._share_request(self.detail_url, share_id, password, credential, params)
        token = str(params["pass_code_token"])
        payload = require_mapping(raw, self.provider_name)
        data = nested_data(payload, self.provider_name)
        status = str(data.get("share_status") or payload.get("share_status") or "OK")
        if status not in {"OK", "ok"}:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "pikpak share is not accessible")
        files = data.get("files")
        if not isinstance(files, (list, tuple)):
            raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "pikpak share files are invalid")
        normalized: list[dict[str, object]] = []
        for item in files:
            if not isinstance(item, Mapping):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "pikpak share entry is invalid")
            file_id = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if not file_id or not name:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "pikpak share entry is incomplete")
            normalized.append(
                {
                    "id": file_id,
                    "name": name,
                    "size": int(item.get("size") or 0),
                    "is_dir": str(item.get("kind") or "") in {"drive#folder", "folder"},
                    "share_id": share_id,
                    "pass_code_token": token,
                }
            )
        next_cursor = str(data.get("next_page_token") or payload.get("next_page_token") or "").strip() or None
        return {"items": normalized, "next_cursor": next_cursor, "total": data.get("total")}

    async def resolve(
        self,
        *,
        task: Any,
        share_id: str,
        entry_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        await self._access_token(credential)
        token = await self._pass_token(share_id, password, credential)
        raw = await self._share_request(
            self.file_info_url, share_id, password, credential, {"share_id": share_id, "file_id": entry_ref, "pass_code_token": token}
        )
        payload = require_mapping(raw, self.provider_name)
        data = nested_data(payload, self.provider_name)
        info = data.get("file_info") if isinstance(data.get("file_info"), Mapping) else data
        if not isinstance(info, Mapping):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "pikpak file metadata is invalid")
        if not str(info.get("id") or entry_ref).strip() or not str(info.get("name") or info.get("file_name") or "").strip():
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "pikpak source entry is unavailable")
        return {
            "id": str(info.get("id") or entry_ref),
            "name": str(info.get("name") or info.get("file_name")),
            "size": _integer(info.get("size"), "NATIVE_SOURCE_RESPONSE_INVALID"),
            "share_id": share_id,
        }

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        await self._access_token(credential)
        share_id = str(source.get("share_id") or "").strip()
        file_id = str(source.get("entry_ref") or source.get("file_id") or source.get("id") or "").strip()
        token = str(source.get("pass_code_token") or self._pass_code_tokens.get((credential_cache_key(credential), share_id, password or "")) or "").strip()
        if password and not token:
            token = await self._pass_token(share_id, password, credential)
        raw = await self._share_request(
            self.file_info_url, share_id, password, credential, {"share_id": share_id, "file_id": file_id, "pass_code_token": token}
        )
        payload = require_mapping(raw, self.provider_name)
        data = nested_data(payload, self.provider_name)
        info = data.get("file_info") if isinstance(data.get("file_info"), Mapping) else data
        if not isinstance(info, Mapping):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "pikpak file info is unavailable")
        url = str(info.get("web_content_link") or "").strip()
        if not url:
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "pikpak download URL is unavailable")
        raw_size = info.get("size")
        size_text = str(raw_size).strip()
        if (
            str(info.get("id") or "").strip() != file_id
            or type(raw_size) not in (int, str)
            or not size_text.isascii()
            or not size_text.isdecimal()
            or ("size" in source and int(size_text) != source["size"])
        ):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "pikpak original file identity or size changed")
        return {"url": url, "headers": {"User-Agent": self._headers(credential)["User-Agent"]}}


__all__ = ["PikPakWireClient"]
