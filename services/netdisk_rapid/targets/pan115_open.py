from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.models import RangeReader, RapidUploadRequest, RapidUploadResult
from services.netdisk_rapid.proof import ProofBuilder


class Pan115OpenRapidStrategy:
    INIT_URL = "https://proapi.115.com/open/upload/init"

    def __init__(self, *, access_token: str, refresh_token: str, http_client: Any, proof_builder: ProofBuilder) -> None:
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._http_client = http_client
        self._proof_builder = proof_builder

    def build_init_payload(self, request: RapidUploadRequest) -> dict[str, object]:
        return {
            "file_name": request.file_name,
            "file_size": request.file_size,
            "fileid": request.full_sha1.upper(),
            "preid": request.preid,
            "target": request.target_cid,
            "sign_key": "",
            "sign_val": "",
        }

    async def rapid_upload(self, request: RapidUploadRequest, range_reader: RangeReader | None) -> RapidUploadResult:
        payload = self.build_init_payload(request)
        first = await self._post(payload)
        if first.get("reuse") is True or first.get("status") == 2:
            return RapidUploadResult(True, self._optional_str(first.get("file_id")), self._status(first, 2), True)
        sign_key = str(first.get("sign_key") or "")
        sign_check = str(first.get("sign_check") or "")
        if sign_key and sign_check and range_reader is not None:
            payload["sign_key"] = sign_key
            payload["sign_val"] = await self._proof_builder.sign_val(request.full_sha1, request.file_size, sign_check, range_reader)
            second = await self._post(payload)
            success = second.get("reuse") is True or self._status(second, 0) == 2
            return RapidUploadResult(success, self._optional_str(second.get("file_id")), self._status(second, 0), success)
        return RapidUploadResult(False, None, self._status(first, 0), False, "TARGET_RAPID_MISS", "target rapid miss")

    async def _post(self, payload: dict[str, object]) -> dict[str, object]:
        headers = {"Authorization": f"Bearer {self._access_token}"}
        response = await maybe_await(self._http_client.post(self.INIT_URL, data=payload, headers=headers))
        return await maybe_await(response.json())

    def _status(self, payload: dict[str, object], default: int) -> int:
        value = payload.get("status")
        if isinstance(value, int | str):
            return int(value)
        return default

    def _optional_str(self, value: object) -> str | None:
        text = str(value or "")
        return text or None
