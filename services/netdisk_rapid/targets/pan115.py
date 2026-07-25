from __future__ import annotations

from typing import Any

from core.exceptions.base import ConfigurationError
from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RangeReader, RapidUploadRequest, RapidUploadResult
from services.netdisk_rapid.proof import ProofBuilder
from services.netdisk_rapid.sanitization import redact_sensitive_text
from services.netdisk_rapid.upload_uploader import UploadFallbackRequest, UploadProgressSink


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


class _RangeReaderUploadFile:
    """让 p115oss 以异步文件对象方式读取远端 RangeReader。"""

    def __init__(self, reader: RangeReader, size: int) -> None:
        self._reader = reader
        self._size = size
        self._offset = 0

    async def read(self, size: int = -1) -> bytes:
        if isinstance(size, bool) or not isinstance(size, int):
            raise TypeError("read size must be an integer")
        if size < 0:
            size = self._size - self._offset
        if size == 0 or self._offset >= self._size:
            return b""
        length = min(size, self._size - self._offset)
        offset = self._offset
        data = await maybe_await(self._reader.read_range(offset, length))
        if not isinstance(data, bytes | bytearray | memoryview):
            raise NetdiskRapidError("UPLOAD_FALLBACK_FAILED", "source reader returned non-byte data")
        chunk = bytes(data)
        if len(chunk) != length:
            raise NetdiskRapidError("UPLOAD_FALLBACK_FAILED", f"source chunk length mismatch at offset {offset}")
        self._offset += length
        return chunk

    async def seek(self, offset: int, whence: int = 0) -> int:
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise TypeError("seek offset must be an integer")
        if whence == 0:
            target = offset
        elif whence == 1:
            target = self._offset + offset
        elif whence == 2:
            target = self._size + offset
        else:
            raise ValueError("unsupported seek mode")
        if target < 0 or target > self._size:
            raise ValueError("seek offset is outside source bounds")
        self._offset = target
        return target

    async def tell(self) -> int:
        return self._offset

    def __len__(self) -> int:
        return self._size


class Pan115NormalUploadStrategy:
    """普通 115 的真实上传：SDK 初始化 + OSS 单段/multipart 上传。"""

    def __init__(self, *, cookie: str, sdk_client: Any | None = None) -> None:
        self._cookie = cookie
        self._sdk_client = sdk_client

    async def upload_file(
        self,
        request: UploadFallbackRequest,
        reader: RangeReader,
        *,
        progress_sink: UploadProgressSink | None = None,
    ) -> RapidUploadResult:
        upload_reader = _RangeReaderUploadFile(reader, request.file_size)
        uploaded = 0

        async def reporthook(delta: object) -> None:
            nonlocal uploaded
            if isinstance(delta, bool):
                return
            try:
                amount = int(delta)
            except (TypeError, ValueError):
                return
            if amount <= 0:
                return
            uploaded = min(request.file_size, uploaded + amount)
            if progress_sink is not None:
                await maybe_await(progress_sink(uploaded, request.file_size))

        try:
            response = await maybe_await(
                self._sdk().upload_file(
                    upload_reader,
                    pid=f"U_1_{request.target_cid}",
                    filename=request.file_name,
                    filesha1=request.file_sha1 or "",
                    filesize=request.file_size,
                    partsize=-1,
                    reporthook=reporthook,
                    async_=True,
                )
            )
        except NetdiskRapidError:
            raise
        except (ConfigurationError, ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
            cause = exc.__cause__ or exc
            raise NetdiskRapidError(
                "UPLOAD_FALLBACK_FAILED",
                redact_sensitive_text(cause, extra_secrets=(self._cookie, _normalize_cookie(self._cookie))),
            ) from exc

        if not isinstance(response, dict):
            raise NetdiskRapidError("UPLOAD_FALLBACK_FAILED", "target upload response must be an object")
        if _response_failed(response):
            raise NetdiskRapidError("UPLOAD_FALLBACK_FAILED", self._response_message(response, "target upload request failed"))
        target_file_id = _response_file_id(response)
        if target_file_id is None:
            return RapidUploadResult(
                False,
                None,
                _response_status(response, default=1),
                _response_reuse(response),
                "UPLOAD_FALLBACK_MISSING_TARGET_FILE_ID",
                "target upload response missing target file id",
            )
        if not _response_reuse(response) and uploaded < request.file_size and progress_sink is not None:
            await maybe_await(progress_sink(request.file_size, request.file_size))
        return RapidUploadResult(
            True,
            target_file_id,
            _response_status(response, default=2 if _response_reuse(response) else 1),
            _response_reuse(response),
        )

    def _sdk(self) -> Any:
        if self._sdk_client is None:
            from integrations.cloud115.client import _create_p115_sdk

            self._sdk_client = _create_p115_sdk(_normalize_cookie(self._cookie))
        return self._sdk_client

    def _response_message(self, payload: dict[str, object], default: str) -> str:
        data = payload.get("data")
        candidates = [payload]
        if isinstance(data, dict):
            candidates.append(data)
        for item in candidates:
            for key in ("message", "msg", "error", "error_msg", "debug"):
                value = item.get(key)
                if value:
                    return redact_sensitive_text(value, extra_secrets=(self._cookie, _normalize_cookie(self._cookie)))
        return default


def _normalize_cookie(cookie: str) -> str:
    return ";".join(part.strip() for part in str(cookie or "").split(";") if part.strip())


def _response_data(payload: dict[str, object]) -> dict[str, object]:
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def _response_failed(payload: dict[str, object]) -> bool:
    state = payload.get("state", True)
    ok = payload.get("ok", True)
    return state is False or (isinstance(state, int) and not isinstance(state, bool) and state == 0) or ok is False


def _response_reuse(payload: dict[str, object]) -> bool:
    data = _response_data(payload)
    return payload.get("reuse") is True or data.get("reuse") is True


def _response_file_id(payload: dict[str, object]) -> str | None:
    data = _response_data(payload)
    for item in (payload, data):
        for key in ("file_id", "target_file_id", "id"):
            value = item.get(key)
            if isinstance(value, bool):
                continue
            text = str(value or "").strip()
            if text:
                return text
        pickcode = item.get("pickcode") or item.get("pick_code")
        if pickcode:
            try:
                from p115pickcode import pickcode_to_id

                return str(pickcode_to_id(str(pickcode)))
            except (ImportError, TypeError, ValueError):
                continue
    return None


def _response_status(payload: dict[str, object], *, default: int) -> int:
    for value in (payload.get("status"), _response_data(payload).get("status")):
        if isinstance(value, bool):
            continue
        if isinstance(value, int | str):
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
    return default
