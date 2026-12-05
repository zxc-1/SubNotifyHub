from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, ShareInput
from services.netdisk_rapid.provider_registry import provider_for_host, require_supported_provider

_QUERY_PASSWORD_KEYS = ("pwd", "password", "pass", "access_code")
_STRICT_S_PATH_PROVIDERS = {"baidu_share", "thunder_share", "guangya_share"}
_ALIYUN_HOSTS = {"alipan.com", "www.alipan.com", "aliyundrive.com", "www.aliyundrive.com"}
_ALIYUN_SHARE = re.compile(r"/s/([A-Za-z0-9_-]+)(?:/folder/([A-Za-z0-9_-]+))?/?")


def _password_from_query(query: str, provider: str = "") -> str | None:
    values = parse_qs(query)
    keys = (*_QUERY_PASSWORD_KEYS, "code") if provider == "guangya_share" else _QUERY_PASSWORD_KEYS
    for key in keys:
        value = values.get(key, [""])[0].strip()
        if value:
            return value
    return None


def _share_id_after_s(path: str) -> str:
    parts = [part for part in path.split("/") if part]
    if len(parts) != 2 or parts[0] != "s" or not parts[1].strip():
        raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "cannot extract share id")
    return parts[1].strip()


class ShareProviderDetector:
    def detect(self, share: ShareInput) -> DetectedShare:
        try:
            parsed = urlparse(share.raw_url)
        except ValueError:
            raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "invalid share URL") from None
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "share URL must be http(s)")

        provider = require_supported_provider(share.provider_hint).name if share.provider_hint else self._provider_from_host(parsed.hostname)
        root_entry_ref = None
        if provider == "aliyun_share":
            if parsed.netloc.casefold() not in _ALIYUN_HOSTS:
                raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "unsupported Aliyun share authority")
            if parsed.path.lstrip("/").split("/", 1)[0] == "t":
                raise NetdiskRapidError("SOURCE_SHARE_TYPE_UNSUPPORTED", "暂不支持阿里云盘快传链接，请使用普通分享链接")
            match = _ALIYUN_SHARE.fullmatch(parsed.path) if not parsed.params else None
            if match is None or (match[2] is not None and match[2].casefold() in {"root", "0"}):
                raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "cannot extract Aliyun share id and folder")
            share_id, root_entry_ref = match.groups()
        else:
            share_id = self._share_id_from_url(provider, parsed.path, parsed.query)
        password = share.password if share.password is not None else _password_from_query(parsed.query, provider)
        return DetectedShare(provider, share_id, password, share.raw_url, "medium" if share.provider_hint else "high", root_entry_ref)

    def _provider_from_host(self, host: str) -> str:
        return provider_for_host(host)

    def _share_id_from_url(self, provider: str, path: str, query: str) -> str:
        if provider == "189_share":
            code = parse_qs(query).get("code", [""])[0].strip()
            if code:
                return code
            parts = [part for part in path.split("/") if part]
            if len(parts) == 2 and parts[0] == "t" and parts[1].strip():
                return parts[1].strip()
            raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "cannot extract share id")
        if provider in _STRICT_S_PATH_PROVIDERS:
            return _share_id_after_s(path)
        return self._last_path_part(path)

    def _last_path_part(self, path: str) -> str:
        parts = [part for part in path.split("/") if part]
        if not parts:
            raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "cannot extract share id")
        return parts[-1]
