from __future__ import annotations

import json
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError

from .wire import RefreshCredentialTracker, credential_cache_key, credential_values, request_json, require_mapping


class BaiduOfficialDownloadMixin(RefreshCredentialTracker):
    """Official account-file links; account tokens never follow the CDN redirect."""

    async def _official_account_identity(self, credential):
        raw = await request_json(
            self.transport,
            "POST",
            "https://pan.baidu.com/rest/2.0/membership/user/info",
            headers=self._headers(credential),
            params={"app_id": "250528", "method": "query", "clienttype": "0", "web": "1"},
            provider=self.provider_name,
            credential=credential,
        )
        payload = require_mapping(raw, self.provider_name)
        info = payload.get("user_info")
        principal = str(info.get("uk") or "").strip() if isinstance(info, Mapping) else ""
        if (
            payload.get("error_code") not in (0, "0")
            or not isinstance(info, Mapping)
            or info.get("loginstate") not in (1, "1")
            or not principal
            or principal == "0"
        ):
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu official account identity is unavailable")
        if credential.principal_key and credential.principal_key != principal:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "baidu account identity changed")
        return principal

    async def _official_access(self, credential, *, refresh=False):
        pending = self.pending_credential_update(credential)
        values = credential_values(pending or self._official_rotations.get(credential_cache_key(credential)) or credential)
        access = str(values.get("access_token") or "").strip()
        if access and not refresh:
            return access
        if any(not str(values.get(key) or "").strip() for key in ("refresh_token", "client_id", "client_secret")):
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu official token refresh requires account client credentials")
        raw = await request_json(
            self.transport,
            "GET",
            "https://openapi.baidu.com/oauth/2.0/token",
            headers={"Accept": "application/json", "User-Agent": "SubNotifyHub/2"},
            params={"grant_type": "refresh_token", **{key: values[key] for key in ("refresh_token", "client_id", "client_secret")}},
            provider=self.provider_name,
            credential=credential,
            allow_status={400},
        )
        result = require_mapping(raw, self.provider_name)
        if result.get("error") or not result.get("access_token") or not result.get("refresh_token"):
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu official token refresh was rejected")
        access = self._record_refreshed_credential(credential, result, self.provider_name)
        self._official_rotations[credential_cache_key(credential)] = self.pending_credential_update(credential)
        return access

    async def _official_download_url(self, file_id, expected_size, credential):
        access = await self._official_access(credential)
        payload = None
        for attempt in range(2):
            raw = await request_json(
                self.transport,
                "GET",
                "https://pan.baidu.com/rest/2.0/xpan/multimedia",
                headers={"Accept": "application/json", "User-Agent": "pan.baidu.com"},
                params={"method": "filemetas", "fsids": json.dumps([int(file_id)]), "dlink": "1", "access_token": access},
                provider=self.provider_name,
                credential=credential,
                allow_status={400},
            )
            payload = require_mapping(raw, self.provider_name)
            if payload.get("errno") not in (-6, "-6", 110, "110", 111, "111"):
                break
            if attempt:
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "baidu official account token remains invalid")
            access = await self._official_access(credential, refresh=True)
        items = payload.get("list")
        if payload.get("errno") not in (0, "0") or not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], Mapping):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "baidu official download receipt is unavailable")
        item = items[0]
        if str(item.get("fs_id")) != file_id or str(item.get("size")) != str(expected_size) or item.get("isdir") not in (None, 0, "0"):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "baidu official download receipt identifies another file")
        parsed = urlsplit(_official_download_url(item.get("dlink")))
        official_path = parsed.path == "/rest/2.0/pcs/file" or parsed.path.startswith("/file/") and len(parsed.path) > len("/file/")
        if parsed.hostname not in {"d.pcs.baidu.com", "pcs.baidu.com"} or not official_path:
            raise NetdiskRapidError("SOURCE_URL_BLOCKED", "baidu account token requires the official PCS download endpoint")
        query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "access_token"]
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode([*query, ("access_token", access)]), ""))
        response = await maybe_await(
            self.transport.head(url, headers={"User-Agent": "pan.baidu.com", "Cookie": "", "Authorization": ""}, auth=None, follow_redirects=False)
        )
        if response.status_code not in (301, 302, 303, 307, 308) or not response.headers.get("Location"):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "baidu official download redirect is unavailable")
        target = _official_download_url(urljoin(url, response.headers["Location"]))
        if any(key.casefold() == "access_token" for key, _ in parse_qsl(urlsplit(target).query)):
            raise NetdiskRapidError("SOURCE_URL_BLOCKED", "baidu download redirect includes account authorization")
        return {"url": target, "headers": {"User-Agent": "pan.baidu.com"}}


def _official_download_url(value):
    from .generic import _allowed_download_host

    url = str(value or "").strip()
    _allowed_download_host(url, {"pcs.baidu.com", ".baidupcs.com", ".bcebos.com"})
    return url
