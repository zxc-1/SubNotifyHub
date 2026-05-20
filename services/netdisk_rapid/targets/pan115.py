from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.models import RangeReader, RapidUploadRequest, RapidUploadResult
from services.netdisk_rapid.proof import ProofBuilder


class Pan115NormalRapidStrategy:
    INIT_URL = "https://uplb.115.com/4.0/initupload.php"

    def __init__(self, *, cookie: str, http_client: Any, proof_builder: ProofBuilder) -> None:
        self._cookie = cookie
        self._http_client = http_client
        self._proof_builder = proof_builder

    def build_init_form(self, request: RapidUploadRequest) -> dict[str, str]:
        return {
            "filename": request.file_name,
            "filesize": str(request.file_size),
            "fileid": request.full_sha1.upper(),
            "preid": request.preid,
            "target": f"U_1_{request.target_cid}",
            "sign_key": "",
            "sign_val": "",
        }

    async def rapid_upload(self, request: RapidUploadRequest, range_reader: RangeReader | None) -> RapidUploadResult:
        form = self.build_init_form(request)
        payload = await self._post(form)
        if payload.get("reuse") is True or payload.get("status") == 2:
            return RapidUploadResult(True, self._optional_str(payload.get("file_id")), self._status(payload, 2), True)
        sign_key = str(payload.get("sign_key") or "")
        sign_check = str(payload.get("sign_check") or "")
        if sign_key and sign_check and range_reader is not None:
            form["sign_key"] = sign_key
            form["sign_val"] = await self._proof_builder.sign_val(request.full_sha1, request.file_size, sign_check, range_reader)
            second = await self._post(form)
            success = second.get("reuse") is True or self._status(second, 0) == 2
            return RapidUploadResult(success, self._optional_str(second.get("file_id")), self._status(second, 0), success)
        return RapidUploadResult(False, None, self._status(payload, 0), False, "TARGET_RAPID_MISS", "target rapid miss")

    async def _post(self, form: dict[str, str]) -> dict[str, object]:
        response = await maybe_await(self._http_client.post(self.INIT_URL, data=form, headers={"Cookie": self._cookie}))
        return await maybe_await(response.json())

    def _status(self, payload: dict[str, object], default: int) -> int:
        value = payload.get("status")
        if isinstance(value, int | str):
            return int(value)
        return default

    def _optional_str(self, value: object) -> str | None:
        text = str(value or "")
        return text or None
