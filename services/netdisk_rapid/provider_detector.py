from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, ShareInput
from services.netdisk_rapid.provider_registry import provider_for_host, require_supported_provider


class ShareProviderDetector:
    def detect(self, share: ShareInput) -> DetectedShare:
        parsed = urlparse(share.raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "share URL must be http(s)")

        if share.provider_hint:
            provider = require_supported_provider(share.provider_hint).name
            return DetectedShare(
                provider=provider,
                share_id=self._share_id_from_url(provider, parsed.path, parsed.query),
                password=share.password,
                raw_url=share.raw_url,
                confidence="medium",
            )

        provider = self._provider_from_host(parsed.hostname)
        share_id = self._share_id_from_url(provider, parsed.path, parsed.query)
        return DetectedShare(provider, share_id, share.password, share.raw_url, "high")

    def _provider_from_host(self, host: str) -> str:
        return provider_for_host(host)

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
