from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, ShareInput


class ShareProviderDetector:
    def detect(self, share: ShareInput) -> DetectedShare:
        parsed = urlparse(share.raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "share URL must be http(s)")

        if share.provider_hint:
            return DetectedShare(
                provider=share.provider_hint,
                share_id=self._share_id_from_url(share.provider_hint, parsed.path, parsed.query),
                password=share.password,
                raw_url=share.raw_url,
                confidence="medium",
            )

        provider = self._provider_from_host(parsed.hostname)
        share_id = self._share_id_from_url(provider, parsed.path, parsed.query)
        return DetectedShare(provider, share_id, share.password, share.raw_url, "high")

    def _provider_from_host(self, host: str) -> str:
        host = host.lower()
        if host == "115.com" or host.endswith(".115.com"):
            return "115_share"
        if host == "pan.quark.cn" or host.endswith(".pan.quark.cn"):
            return "quark_share"
        if host == "drive.uc.cn" or host.endswith(".drive.uc.cn"):
            return "uc_share"
        if host == "pan.baidu.com" or host.endswith(".pan.baidu.com"):
            return "baidu_share"
        if host == "123pan.com" or host.endswith(".123pan.com"):
            return "123_share"
        if host == "cloud.189.cn" or host.endswith(".cloud.189.cn"):
            return "189_share"
        if host == "pan.xunlei.com" or host.endswith(".pan.xunlei.com"):
            return "thunder_share"
        if host == "mypikpak.com" or host.endswith(".mypikpak.com"):
            return "pikpak_share"
        raise NetdiskRapidError("SOURCE_UNSUPPORTED_PROVIDER", f"unsupported share URL: {host}")

    def _share_id_from_url(self, provider: str, path: str, query: str) -> str:
        if provider == "189_share":
            code = parse_qs(query).get("code", [""])[0]
            if code:
                return code
        return self._last_path_part(path)

    def _last_path_part(self, path: str) -> str:
        parts = [part for part in path.split("/") if part]
        if not parts:
            raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "cannot extract share id")
        return parts[-1]
