from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.models import SameProviderReceiveCandidate, SameProviderReceiveResult


class Pan115ShareReceiveStrategy:
    RECEIVE_URL = "https://webapi.115.com/share/receive"

    def __init__(self, *, cookie: str, http_client: Any | None = None) -> None:
        self._cookie = cookie
        self._http_client = http_client

    def build_receive_form(self, candidate: SameProviderReceiveCandidate, *, target_cid: str) -> dict[str, str]:
        return {
            "share_code": candidate.share_code,
            "receive_code": candidate.receive_code or "",
            "snap_id": candidate.snap_id or "",
            "cid": target_cid,
            "file_id": candidate.file_id,
        }

    async def receive(self, candidate: SameProviderReceiveCandidate, *, target_cid: str) -> SameProviderReceiveResult:
        if self._http_client is None:
            return SameProviderReceiveResult(False, None, "TARGET_TRANSPORT_NOT_CONFIGURED", "115 receive client is not configured")
        response = await maybe_await(
            self._http_client.post(
                self.RECEIVE_URL,
                data=self.build_receive_form(candidate, target_cid=target_cid),
                headers={"Cookie": self._cookie, "Content-Type": "application/x-www-form-urlencoded"},
            )
        )
        payload = await maybe_await(response.json())
        if payload.get("errno") == 0 or payload.get("state") is True:
            return SameProviderReceiveResult(True, str(payload.get("file_id") or "") or None)
        return SameProviderReceiveResult(False, None, "SAME_PROVIDER_RECEIVE_FAILED", str(payload.get("error") or payload))
