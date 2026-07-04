from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RangeReader, RapidUploadRequest, RapidUploadResult
from services.netdisk_rapid.proof import ProofBuilder
from services.netdisk_rapid.sanitization import redact_sensitive_text
from services.netdisk_rapid.upload_uploader import UploadChunk, UploadFallbackRequest, UploadSession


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
        if payload.get("reuse") is True or self._status(payload, 0) == 2:
            return self._success_result(payload, status_default=2)
        classified = self._classify_failure(payload)
        if classified.error_code != "TARGET_RAPID_MISS":
            return classified
        sign_key = str(payload.get("sign_key") or "")
        sign_check = str(payload.get("sign_check") or "")
        if sign_key and sign_check and range_reader is None:
            return RapidUploadResult(
                False,
                None,
                self._status(payload, 0),
                False,
                "TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE",
                "target requires sign_check proof but source range is unavailable",
            )
        if sign_key and sign_check:
            form["sign_key"] = sign_key
            form["sign_val"] = await self._proof_builder.sign_val(request.full_sha1, request.file_size, sign_check, range_reader)
            second = await self._post(form)
            success = second.get("reuse") is True or self._status(second, 0) == 2
            if success:
                return self._success_result(second, status_default=0)
            return self._classify_failure(second)
        return classified

    async def _post(self, form: dict[str, str]) -> dict[str, object]:
        response = await maybe_await(self._http_client.post(self.INIT_URL, data=form, headers={"Cookie": self._cookie}))
        payload = await maybe_await(response.json())
        result = dict(payload) if isinstance(payload, dict) else {"message": str(payload)}
        status_code = getattr(response, "status_code", None)
        if status_code is not None:
            result["_http_status"] = status_code
        return result

    def _classify_failure(self, payload: dict[str, object]) -> RapidUploadResult:
        status_code = self._status(payload, 0)
        error_number = self._int_value(payload.get("errno") or payload.get("errNo") or payload.get("code"))
        if status_code in {401, 403} or error_number in {401, 403}:
            return RapidUploadResult(False, None, status_code or error_number, False, "TARGET_AUTH_FAILED", self._message(payload))
        http_status = self._int_value(payload.get("_http_status"))
        if http_status in {401, 403}:
            return RapidUploadResult(False, None, http_status, False, "TARGET_AUTH_FAILED", self._message(payload))
        if http_status == 429 or status_code == 429 or error_number == 429:
            return RapidUploadResult(False, None, http_status or status_code or error_number, False, "TARGET_RATE_LIMITED", self._message(payload))
        if http_status >= 500 or status_code >= 500 or error_number >= 500:
            return RapidUploadResult(False, None, http_status or status_code or error_number, False, "TARGET_RAPID_UPSTREAM_FAILED", self._message(payload))
        return RapidUploadResult(False, None, status_code, False, "TARGET_RAPID_MISS", "target rapid miss")

    def _success_result(self, payload: dict[str, object], *, status_default: int) -> RapidUploadResult:
        status_code = self._status(payload, status_default)
        target_file_id = self._optional_str(payload.get("file_id"))
        if target_file_id is None:
            return RapidUploadResult(
                False,
                None,
                status_code,
                True,
                "TARGET_RAPID_MISSING_TARGET_FILE_ID",
                "target rapid response missing target file id",
            )
        return RapidUploadResult(True, target_file_id, status_code, True)

    def _status(self, payload: dict[str, object], default: int) -> int:
        value = payload.get("status")
        if isinstance(value, bool):
            return default
        if isinstance(value, int | str):
            try:
                return int(value)
            except ValueError:
                return default
        return default

    def _int_value(self, value: object) -> int:
        if isinstance(value, int | str):
            try:
                return int(value)
            except ValueError:
                return 0
        return 0

    def _message(self, payload: dict[str, object]) -> str:
        raw = payload.get("message") or payload.get("msg") or payload.get("error") or payload.get("debug") or "target rapid request failed"
        return redact_sensitive_text(raw, extra_secrets=(self._cookie,))

    def _optional_str(self, value: object) -> str | None:
        if isinstance(value, bool):
            return None
        text = str(value or "").strip()
        return text or None


class Pan115NormalUploadStrategy:
    BASE_URL = "https://uplb.115.com/4.0/upload"

    def __init__(self, *, cookie: str, http_client: Any) -> None:
        self._cookie = cookie
        self._http_client = http_client

    async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
        payload = await self._post(
            "/begin",
            data={
                "filename": request.file_name,
                "filesize": str(request.file_size),
                "target": f"U_1_{request.target_cid}",
                "source_identity": request.source_identity,
            },
        )
        upload_id = self._optional_str(payload.get("upload_id")) or self._optional_str(payload.get("id"))
        if not upload_id:
            raise self._error(payload, "UPLOAD_FALLBACK_FAILED")
        return UploadSession(upload_id=upload_id, target_file_id=self._optional_str(payload.get("file_id")))

    async def upload_chunk(self, session: UploadSession, chunk: UploadChunk) -> None:
        payload = await self._post(
            "/chunk",
            data={"upload_id": session.upload_id, "offset": str(chunk.offset), "size": str(len(chunk.data))},
            content=chunk.data,
        )
        if _payload_failed(payload):
            raise self._error(payload, "UPLOAD_FALLBACK_FAILED")

    async def complete_upload(self, session: UploadSession) -> RapidUploadResult:
        payload = await self._post("/complete", data={"upload_id": session.upload_id})
        if _payload_failed(payload):
            raise self._error(payload, "UPLOAD_FALLBACK_FAILED")
        target_file_id = self._optional_str(payload.get("file_id")) or self._optional_str(payload.get("target_file_id"))
        if target_file_id is None:
            return RapidUploadResult(
                False,
                None,
                1,
                False,
                "UPLOAD_FALLBACK_MISSING_TARGET_FILE_ID",
                "target upload response missing target file id",
            )
        return RapidUploadResult(True, target_file_id, 1, False)

    async def abort_upload(self, session: UploadSession) -> None:
        try:
            await self._post("/abort", data={"upload_id": session.upload_id})
        except (NetdiskRapidError, OSError, RuntimeError, TypeError, ValueError):
            return

    async def _post(self, path: str, *, data: dict[str, object], content: bytes | None = None) -> dict[str, object]:
        response = await maybe_await(self._http_client.post(self.BASE_URL + path, data=data, headers={"Cookie": self._cookie}, content=content))
        payload = await maybe_await(response.json())
        result = dict(payload) if isinstance(payload, dict) else {"message": str(payload)}
        status_code = getattr(response, "status_code", None)
        if status_code is not None:
            result["_http_status"] = status_code
        return result

    def _error(self, payload: dict[str, object], code: str) -> NetdiskRapidError:
        return NetdiskRapidError(code, redact_sensitive_text(_payload_message(payload), extra_secrets=(self._cookie,)))

    def _optional_str(self, value: object) -> str | None:
        if isinstance(value, bool):
            return None
        text = str(value or "").strip()
        return text or None


def _payload_failed(payload: dict[str, object]) -> bool:
    if payload.get("state") is False or payload.get("ok") is False:
        return True
    http_status = payload.get("_http_status")
    if isinstance(http_status, bool):
        return True
    if isinstance(http_status, int | str):
        return int(http_status) >= 400
    return False


def _payload_message(payload: dict[str, object]) -> str:
    return str(payload.get("message") or payload.get("msg") or payload.get("error") or payload.get("debug") or "target upload request failed")
