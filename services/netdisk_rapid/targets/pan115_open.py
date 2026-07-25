from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RangeReader, RapidUploadRequest, RapidUploadResult
from services.netdisk_rapid.proof import ProofBuilder
from services.netdisk_rapid.sanitization import redact_sensitive_text
from services.netdisk_rapid.upload_uploader import UploadChunk, UploadFallbackRequest, UploadSession


class _StaticTokenProvider:
    def __init__(self, access_token: str, refresh_token: str | None = None) -> None:
        self._access_token = access_token
        self._refresh_token = refresh_token

    async def get_access_token(self) -> str:
        return self._access_token

    async def refresh_access_token(self) -> str:
        return self._access_token


class Pan115OpenRapidStrategy:
    INIT_URL = "https://proapi.115.com/open/upload/init"

    def __init__(
        self,
        *,
        http_client: Any,
        proof_builder: ProofBuilder,
        token_provider: Any | None = None,
        access_token: str | None = None,
        refresh_token: str | None = None,
    ) -> None:
        self._token_provider = token_provider or _StaticTokenProvider(access_token or "", refresh_token)
        self._http_client = http_client
        self._proof_builder = proof_builder
        self._observed_tokens: set[str] = {token for token in (access_token, refresh_token) if token}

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
        if first.get("_error_code") == "TARGET_AUTH_FAILED":
            return RapidUploadResult(False, None, self._status(first, 401), False, "TARGET_AUTH_FAILED", self._message(first))
        if first.get("reuse") is True or self._status(first, 0) == 2:
            return self._success_result(first, status_default=2)
        classified = self._classify_failure(first)
        if classified.error_code != "TARGET_RAPID_MISS":
            return classified
        sign_key = str(first.get("sign_key") or "")
        sign_check = str(first.get("sign_check") or "")
        if sign_key and sign_check and range_reader is None:
            return RapidUploadResult(
                False,
                None,
                self._status(first, 0),
                False,
                "TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE",
                "target requires sign_check proof but source range is unavailable",
            )
        if sign_key and sign_check:
            payload["sign_key"] = sign_key
            payload["sign_val"] = await self._proof_builder.sign_val(request.full_sha1, request.file_size, sign_check, range_reader)
            second = await self._post(payload)
            if second.get("_error_code") == "TARGET_AUTH_FAILED":
                return RapidUploadResult(False, None, self._status(second, 401), False, "TARGET_AUTH_FAILED", self._message(second))
            success = second.get("reuse") is True or self._status(second, 0) == 2
            if success:
                return self._success_result(second, status_default=0)
            return self._classify_failure(second)
        return classified

    async def _post(self, payload: dict[str, object], *, allow_refresh: bool = True) -> dict[str, object]:
        token = await maybe_await(self._token_provider.get_access_token())
        self._remember_token(token)
        response = await maybe_await(self._http_client.post(self.INIT_URL, data=payload, headers={"Authorization": f"Bearer {token}"}))
        body = await self._response_body(response)
        status_code = self._response_status(response, body)
        if status_code in {401, 403} and allow_refresh:
            try:
                refreshed = await maybe_await(self._token_provider.refresh_access_token())
                self._remember_token(refreshed)
            except (NetdiskRapidError, OSError, RuntimeError, TypeError, ValueError):
                return {"_error_code": "TARGET_AUTH_FAILED", "_http_status": status_code, "message": "target auth failed"}
            return await self._post(payload, allow_refresh=False)
        return body

    async def _response_body(self, response: Any) -> dict[str, object]:
        payload = await maybe_await(response.json())
        result = dict(payload) if isinstance(payload, dict) else {"message": str(payload)}
        status_code = getattr(response, "status_code", None)
        if status_code is not None:
            result["_http_status"] = status_code
        return result

    def _response_status(self, response: Any, payload: dict[str, object]) -> int:
        status_code = self._int_value(getattr(response, "status_code", None))
        if status_code:
            return status_code
        return self._int_value(payload.get("code") or payload.get("errno") or payload.get("status"))

    def _classify_failure(self, payload: dict[str, object]) -> RapidUploadResult:
        status_code = self._status(payload, 0)
        error_number = self._int_value(payload.get("errno") or payload.get("errNo") or payload.get("code") or payload.get("_http_status"))
        if status_code in {401, 403} or error_number in {401, 403}:
            return RapidUploadResult(False, None, status_code or error_number, False, "TARGET_AUTH_FAILED", self._message(payload))
        if status_code == 429 or error_number == 429:
            return RapidUploadResult(False, None, status_code or error_number, False, "TARGET_RATE_LIMITED", self._message(payload))
        if status_code >= 500 or error_number >= 500:
            return RapidUploadResult(False, None, status_code or error_number, False, "TARGET_RAPID_UPSTREAM_FAILED", self._message(payload))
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
        if isinstance(value, bool):
            return 0
        if isinstance(value, int | str):
            try:
                return int(value)
            except ValueError:
                return 0
        return 0

    def _message(self, payload: dict[str, object]) -> str:
        raw = payload.get("message") or payload.get("msg") or payload.get("error") or payload.get("debug") or "target rapid request failed"
        return redact_sensitive_text(raw, extra_secrets=self._known_token_values())

    def _known_token_values(self) -> tuple[str, ...]:
        values: list[str] = []
        values.extend(self._observed_tokens)
        for name in ("_access_token", "_refresh_token", "access", "refresh_token"):
            value = getattr(self._token_provider, name, None)
            if isinstance(value, str) and value:
                values.append(value)
        return tuple(values)

    def _remember_token(self, token: object) -> None:
        if isinstance(token, str) and token:
            self._observed_tokens.add(token)

    def _optional_str(self, value: object) -> str | None:
        if isinstance(value, bool):
            return None
        text = str(value or "").strip()
        return text or None


class Pan115OpenUploadStrategy:
    BASE_URL = "https://proapi.115.com/open/upload"

    def __init__(self, *, token_provider: Any, http_client: Any) -> None:
        self._token_provider = token_provider
        self._http_client = http_client
        self._observed_tokens: set[str] = set()

    async def begin_upload(self, request: UploadFallbackRequest) -> UploadSession:
        payload = await self._post(
            "/begin",
            {
                "file_name": request.file_name,
                "file_size": request.file_size,
                "target": request.target_cid,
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
            {"upload_id": session.upload_id, "offset": chunk.offset, "size": len(chunk.data)},
            content=chunk.data,
        )
        if self._payload_failed(payload):
            raise self._error(payload, "UPLOAD_FALLBACK_FAILED")

    async def complete_upload(self, session: UploadSession) -> RapidUploadResult:
        payload = await self._post("/complete", {"upload_id": session.upload_id})
        if self._payload_failed(payload):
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
            await self._post("/abort", {"upload_id": session.upload_id})
        except (NetdiskRapidError, OSError, RuntimeError, TypeError, ValueError):
            return

    async def _post(self, path: str, payload: dict[str, object], *, content: bytes | None = None, allow_refresh: bool = True) -> dict[str, object]:
        token = await maybe_await(self._token_provider.get_access_token())
        self._remember_token(token)
        response = await maybe_await(self._http_client.post(self.BASE_URL + path, json=payload, headers={"Authorization": f"Bearer {token}"}, content=content))
        try:
            body = await maybe_await(response.json())
        except (TypeError, ValueError):
            result = {
                "_error_code": "UPLOAD_FALLBACK_FAILED",
                "message": self._invalid_response_message(response),
            }
        else:
            if isinstance(body, dict):
                result = dict(body)
            else:
                result = {
                    "_error_code": "UPLOAD_FALLBACK_FAILED",
                    "message": "target upload response must be a JSON object",
                }
        status_code = getattr(response, "status_code", None)
        if status_code is not None:
            result["_http_status"] = status_code
        if self._status(result) in {401, 403} and allow_refresh:
            try:
                refreshed = await maybe_await(self._token_provider.refresh_access_token())
                self._remember_token(refreshed)
            except (NetdiskRapidError, OSError, RuntimeError, TypeError, ValueError) as exc:
                raise NetdiskRapidError("TARGET_AUTH_FAILED", redact_sensitive_text(exc, extra_secrets=self._known_token_values())) from exc
            return await self._post(path, payload, content=content, allow_refresh=False)
        return result

    def _invalid_response_message(self, response: Any) -> str:
        message = "target upload response was not valid JSON"
        details: list[str] = []
        status_code = getattr(response, "status_code", None)
        if status_code is not None:
            details.append(f"HTTP {status_code}")
        headers = getattr(response, "headers", None)
        if hasattr(headers, "get"):
            content_type = headers.get("content-type") or headers.get("Content-Type")
            if content_type:
                details.append(f"content-type {redact_sensitive_text(content_type)}")
        if details:
            message += f" ({', '.join(details)})"
        return message

    def _payload_failed(self, payload: dict[str, object]) -> bool:
        if payload.get("_error_code"):
            return True
        if payload.get("state") is False or payload.get("ok") is False:
            return True
        return self._status(payload) >= 400

    def _status(self, payload: dict[str, object]) -> int:
        value = payload.get("_http_status") or payload.get("code") or payload.get("errno") or payload.get("status")
        if isinstance(value, bool):
            return 400
        if isinstance(value, int | str):
            try:
                return int(value)
            except ValueError:
                return 0
        return 0

    def _error(self, payload: dict[str, object], code: str) -> NetdiskRapidError:
        raw = payload.get("message") or payload.get("msg") or payload.get("error") or payload.get("debug") or "target upload request failed"
        return NetdiskRapidError(code, redact_sensitive_text(raw, extra_secrets=self._known_token_values()))

    def _known_token_values(self) -> tuple[str, ...]:
        values: list[str] = []
        values.extend(self._observed_tokens)
        for name in ("_access_token", "_refresh_token", "access", "refresh_token"):
            value = getattr(self._token_provider, name, None)
            if isinstance(value, str) and value:
                values.append(value)
        return tuple(values)

    def _remember_token(self, token: object) -> None:
        if isinstance(token, str) and token:
            self._observed_tokens.add(token)

    def _optional_str(self, value: object) -> str | None:
        if isinstance(value, bool):
            return None
        text = str(value or "").strip()
        return text or None
