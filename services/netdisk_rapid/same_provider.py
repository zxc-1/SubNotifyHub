from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.models import SameProviderReceiveCandidate, SameProviderReceiveResult


def _receive_succeeded(payload: dict[str, Any]) -> bool:
    errno = payload.get("errno")
    if errno == 0 or (isinstance(errno, str) and errno.strip() == "0"):
        return True

    state = payload.get("state")
    if state is True:
        return True
    if isinstance(state, int) and not isinstance(state, bool):
        return state != 0
    if isinstance(state, str):
        return state.strip().lower() in {"1", "true", "yes", "ok", "success"}
    return False


def _receive_target_file_id(payload: dict[str, Any]) -> str | None:
    for raw in (payload.get("file_id"), payload.get("target_file_id")):
        if text := _optional_file_id(raw):
            return text

    data = payload.get("data")
    if isinstance(data, dict):
        for raw in (data.get("file_id"), data.get("target_file_id"), data.get("fid")):
            if text := _optional_file_id(raw):
                return text
    return None


def _optional_file_id(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    return str(value or "").strip() or None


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
        if not isinstance(payload, dict):
            return SameProviderReceiveResult(
                False,
                None,
                "SAME_PROVIDER_RECEIVE_INVALID_RESPONSE",
                "115 receive response is not an object",
            )
        if _receive_succeeded(payload):
            target_file_id = _receive_target_file_id(payload)
            if target_file_id is None:
                return SameProviderReceiveResult(
                    False,
                    None,
                    "SAME_PROVIDER_RECEIVE_MISSING_TARGET_FILE_ID",
                    "115 receive response missing target file id",
                )
            return SameProviderReceiveResult(True, target_file_id)
        return SameProviderReceiveResult(False, None, "SAME_PROVIDER_RECEIVE_FAILED", str(payload.get("error") or payload))
