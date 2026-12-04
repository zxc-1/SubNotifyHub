from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from httpcore import NetworkError, ProtocolError, TimeoutException
from httpx import HTTPError

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.execution import StageProgressSink
from services.netdisk_rapid.models import RangeReader, RapidUploadRequest, RapidUploadResult, TaskStatus
from services.netdisk_rapid.native.content import ResolvedNativeSource, TargetWriteResult, UploadCheckpoint
from services.netdisk_rapid.proof import ProofBuilder
from services.netdisk_rapid.sanitization import redact_sensitive_text

_UPLOAD_TOKEN_TIMEOUT_SECONDS = 30
_RAPID_ERROR_FIELDS = ("errno", "errNo", "errcode", "errCode", "code", "msg_code", "statuscode")


def _rapid_response_failure(payload: dict[str, object]) -> tuple[int, str] | None:
    def number(value: object) -> int | None:
        if isinstance(value, bool) or not isinstance(value, int | str):
            return None
        try:
            return int(value)
        except ValueError:
            return None

    status = number(payload.get("status"))
    # 115 uses 7/701 to request a range proof; only a complete challenge may proceed.
    challenge_statuscode = (
        status == 7
        and number(payload.get("statuscode")) == 701
        and all(isinstance(payload.get(key), str) and payload[key].strip() for key in ("sign_key", "sign_check"))
    )
    codes = [
        number(payload[key])
        for key in ("_http_status", "status", *_RAPID_ERROR_FIELDS)
        if key in payload and not (key == "statuscode" and challenge_statuscode)
    ]
    for code in codes:
        if code in {401, 403}:
            return code, "TARGET_AUTH_FAILED"
    if 429 in codes:
        return 429, "TARGET_RATE_LIMITED"
    for code in codes:
        if code is not None and code >= 500:
            return code, "TARGET_RAPID_UPSTREAM_FAILED"
    failed = (
        ("_http_status" in payload and number(payload["_http_status"]) != 200)
        or any(key in payload and payload[key] is not True and not (type(payload[key]) is int and payload[key] == 1) for key in ("state", "success"))
        or any(key in payload and number(payload[key]) != 0 and not (key == "statuscode" and challenge_statuscode) for key in _RAPID_ERROR_FIELDS)
        or payload.get("error") not in (None, "", False, 0)
        or ("status" in payload and status not in {1, 2, 7})
        or (status == 7 and any(not isinstance(payload.get(key), str) or not payload[key].strip() for key in ("sign_key", "sign_check")))
    )
    if failed:
        return status or 0, "TARGET_RAPID_UPSTREAM_FAILED"
    return None


async def _load_upload_token() -> dict[str, object]:
    from p115oss.api import upload_token

    try:
        async with asyncio.timeout(_UPLOAD_TOKEN_TIMEOUT_SECONDS):
            payload = await maybe_await(upload_token(async_=True, timeout=_UPLOAD_TOKEN_TIMEOUT_SECONDS, retries=False, follow_redirects=False))
    except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        raise NetdiskRapidError("TARGET_UPLOAD_TOKEN_UNAVAILABLE", "target upload token request failed") from exc
    if (
        not isinstance(payload, dict)
        or payload.get("StatusCode") not in (200, "200")
        or any(not isinstance(payload.get(key), str) or not payload[key].strip() for key in ("AccessKeyId", "AccessKeySecret", "SecurityToken"))
    ):
        raise NetdiskRapidError("TARGET_UPLOAD_TOKEN_UNAVAILABLE", "target upload token response is invalid")
    return payload


class Pan115NormalRapidStrategy:
    INIT_URL = "https://uplb.115.com/4.0/initupload.php"

    def __init__(self, *, cookie: str, sdk_client: Any, proof_builder: ProofBuilder) -> None:
        self._cookie = cookie
        self._sdk_client = sdk_client
        self._proof_builder = proof_builder

    def build_init_form(self, request: RapidUploadRequest) -> dict[str, str]:
        form = {
            "filename": request.file_name,
            "filesize": str(request.file_size),
            "fileid": request.full_sha1.upper(),
            "target": f"U_1_{request.target_cid}",
            "sign_key": "",
            "sign_val": "",
        }
        if request.preid:
            form["preid"] = request.preid
        return form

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
            form["sign_val"] = (await self._proof_builder.sign_val(request.full_sha1, request.file_size, sign_check, range_reader)).upper()
            second = await self._post(form)
            success = second.get("reuse") is True or self._status(second, 0) == 2
            if success:
                return self._success_result(second, status_default=0)
            return self._classify_failure(second)
        return classified

    async def _post(self, form: dict[str, str]) -> dict[str, object]:
        try:
            payload = await maybe_await(self._sdk_client.upload_init(dict(form), async_=True))
        except (OSError, HTTPError, NetworkError, ProtocolError, TimeoutException, ValueError, KeyError, TypeError) as exc:
            from p115client.exception import P115AuthenticationError

            response = getattr(exc, "response", None)
            status = self._int_value(getattr(response, "status_code", None) or getattr(response, "code", None) or getattr(exc, "code", None))
            if isinstance(exc, P115AuthenticationError):
                status = 401
            return {"_http_status": status or 502, "message": "target rapid request failed"}
        if not isinstance(payload, dict):
            return {"_http_status": 502, "message": "target rapid response is invalid"}
        return dict(payload)

    def _classify_failure(self, payload: dict[str, object]) -> RapidUploadResult:
        status_code = self._status(payload, 0)
        failure = _rapid_response_failure(payload)
        if failure is not None:
            return RapidUploadResult(False, None, failure[0], False, failure[1], self._message(payload))
        if status_code in {1, 7}:
            return RapidUploadResult(False, None, status_code, False, "TARGET_RAPID_MISS", "target rapid miss")
        return RapidUploadResult(False, None, status_code, False, "TARGET_RAPID_UPSTREAM_FAILED", self._message(payload))

    def _success_result(self, payload: dict[str, object], *, status_default: int) -> RapidUploadResult:
        failure = _rapid_response_failure(payload)
        if failure is not None:
            return RapidUploadResult(False, None, failure[0], False, failure[1], self._message(payload))
        status_code = self._status(payload, status_default)
        target_file_id = _target_file_id(payload, self._sdk_client)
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
        return redact_sensitive_text(raw, extra_secrets=(self._cookie,))

    def _optional_str(self, value: object) -> str | None:
        if isinstance(value, bool):
            return None
        text = str(value or "").strip()
        return text or None


class Pan115UploadWriter:
    def __init__(
        self,
        *,
        rapid_strategy: Any,
        sdk_client: Any,
        metadata_loader: Callable[[str], Any] | None = None,
        abort_upload: Callable[[UploadCheckpoint], Any] | None = None,
    ) -> None:
        self.rapid_strategy = rapid_strategy
        self._sdk_client = sdk_client
        self._metadata_loader = metadata_loader
        self._abort_upload = abort_upload

    async def rapid(self, source: ResolvedNativeSource, target_cid: str) -> TargetWriteResult:
        sha1 = _normalize_sha1(source.hashes.sha1)
        content = source.content
        if sha1 is None:
            return TargetWriteResult(
                False,
                None,
                source.name,
                source.size,
                sha1,
                error_code="TARGET_RAPID_SOURCE_UNAVAILABLE",
                error_message="native source cannot satisfy target rapid proof",
            )
        preid = _normalize_sha1(source.hashes.provider_hash.get("preid"))
        reader = content if content is not None and content.supports_range else None
        if preid is None and reader is not None:
            length = min(source.size, 128 * 1024)
            prefix = await reader.read_range(0, length)
            if len(prefix) != length:
                raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "source preid range is incomplete")
            preid = hashlib.sha1(prefix).hexdigest().upper()
        if preid is None and source.size <= 128 * 1024:
            preid = sha1
        result = await maybe_await(
            self.rapid_strategy.rapid_upload(
                RapidUploadRequest(source.name, source.size, sha1, preid or "", target_cid, source.identity),
                reader,
            )
        )
        return TargetWriteResult(
            result.success,
            result.target_file_id,
            source.name,
            source.size,
            sha1,
            reused=result.reuse,
            error_code=result.error_code,
            error_message=redact_sensitive_text(result.error_message) if result.error_message else None,
            target_cid=target_cid,
        )

    async def upload(
        self,
        source: ResolvedNativeSource,
        target_cid: str,
        checkpoint: UploadCheckpoint | None,
        progress: StageProgressSink | None,
        *,
        checkpoint_sink: Callable[[UploadCheckpoint], Any],
    ) -> TargetWriteResult:
        sha1, opener = self._upload_source(source, checkpoint)
        uploaded = 0

        async def reporthook(delta: int) -> None:
            nonlocal uploaded
            uploaded = min(source.size, uploaded + max(0, int(delta)))
            if progress is not None:
                await maybe_await(progress(TaskStatus.UPLOADING, uploaded, source.size))

        with opener() as content_file:
            current = checkpoint
            if current is None:
                current, reused_result = await self._initialize_upload(source, target_cid, sha1, content_file, checkpoint_sink)
                if reused_result is not None:
                    return reused_result

            if current.target_file_id:
                return TargetWriteResult(True, current.target_file_id, source.name, source.size, sha1, checkpoint=current, target_cid=target_cid)

            try:
                content_file.seek(0)
                # Supplying the token skips the SDK's unbounded token retry loop.
                token = await _load_upload_token()
                if current.object_key is not None:
                    payload, current = await self._upload_oss(content_file, source, current, token, reporthook, checkpoint_sink)
                else:
                    payload = await maybe_await(
                        self._sdk_client.upload_file(
                            content_file,
                            pid=target_cid,
                            filename=source.name,
                            filesha1=sha1,
                            filesize=source.size,
                            partsize=-1,
                            callback=current.callback,
                            upload_id=current.upload_id,
                            endpoint=current.endpoint or "https://oss-cn-shenzhen.aliyuncs.com",
                            reporthook=reporthook,
                            token=token,
                            async_=True,
                        )
                    )
            except NetdiskRapidError:
                raise
            except (HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
                interrupted = _checkpoint_from_upload_error(exc, current)
                if interrupted is not None:
                    await maybe_await(checkpoint_sink(interrupted))
                _raise_nested_cancel(exc)
                raise NetdiskRapidError("TARGET_UPLOAD_INTERRUPTED", "target upload was interrupted and can be resumed") from exc
        result = self._result_from_payload(payload, source)
        if result is None:
            raise NetdiskRapidError("TARGET_UPLOAD_RESPONSE_INVALID", "target upload response is incomplete")
        completed = _delivery_checkpoint(current, result, source, target_cid)
        await maybe_await(checkpoint_sink(completed))
        return replace(result, checkpoint=completed, target_cid=target_cid)

    @staticmethod
    def _upload_source(source, checkpoint):
        sha1 = _normalize_sha1(source.hashes.sha1)
        opener = getattr(source.content, "open_file", None)
        if sha1 is None or not callable(opener):
            raise NetdiskRapidError("TARGET_UPLOAD_SOURCE_NOT_SEEKABLE", "target upload requires verified seekable content")
        if checkpoint is not None and checkpoint.completion_requested and not checkpoint.target_file_id:
            raise NetdiskRapidError("TARGET_UPLOAD_OUTCOME_UNKNOWN", "OSS completion result is unknown; preserve the checkpoint and verify the delivery")
        return sha1, opener

    async def _initialize_upload(self, source, target_cid, sha1, content_file, checkpoint_sink):
        initialized = await maybe_await(
            self._sdk_client.upload_file_init(
                source.name,
                source.size,
                sha1,
                read_range_bytes_or_hash=self._range_callback(source, content_file),
                pid=target_cid,
                async_=True,
            )
        )
        if not isinstance(initialized, dict) or _rapid_response_failure(initialized) is not None:
            raise NetdiskRapidError("TARGET_UPLOAD_RESPONSE_INVALID", "target upload initialization failed")
        if isinstance(initialized, dict) and initialized.get("reuse") is True:
            init_result = self._result_from_payload(initialized, source)
            if init_result is None:
                raise NetdiskRapidError("TARGET_UPLOAD_RESPONSE_INVALID", "target upload reuse response is incomplete")
            completed = _delivery_checkpoint(UploadCheckpoint(""), init_result, source, target_cid)
            await maybe_await(checkpoint_sink(completed))
            return completed, replace(init_result, checkpoint=completed, target_cid=target_cid)
        callback = _upload_callback(initialized)
        data = initialized.get("data") if isinstance(initialized.get("data"), dict) else initialized
        current = UploadCheckpoint(
            "",
            callback,
            endpoint=_oss_endpoint(data.get("endpoint")),
            object_key=_optional_text(data.get("object")),
            bucket=_optional_text(data.get("bucket")) or "fhnfile",
            receipt_name=source.name,
            receipt_size=source.size,
            receipt_sha1=sha1,
            target_cid=target_cid,
        )
        await maybe_await(checkpoint_sink(current))

        return current, None

    async def _upload_oss(self, content_file, source, checkpoint, token, reporthook, checkpoint_sink):
        from p115oss.oss import oss_multipart_part_iter, oss_multipart_upload_complete, oss_multipart_upload_init, oss_multipart_upload_part_iter, oss_upload

        current = checkpoint
        options = {
            "token": token,
            "bucket": current.bucket,
            "endpoint": current.endpoint or "https://oss-cn-shenzhen.aliyuncs.com",
            "async_": True,
            "timeout": 60,
            "retries": False,
            "follow_redirects": False,
        }
        if source.size == 0:
            return await self._finish_oss_upload(
                current,
                checkpoint_sink,
                lambda pending: oss_upload(pending.object_key, file=content_file, callback=pending.callback, reporthook=reporthook, **options),
            )
        parts = []
        completed_bytes = 0
        if current.upload_id:
            async for part in oss_multipart_part_iter(current.object_key, current.upload_id, **options):
                parts.append(part)
            parts.sort(key=lambda part: int(part["PartNumber"]))
            if any(
                int(part["PartNumber"]) != index + 1 or int(part["Size"]) <= 0 or (index < len(parts) - 1 and int(part["Size"]) < 100 * 1024)
                for index, part in enumerate(parts)
            ):
                raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "remote upload parts are inconsistent")
            completed_bytes = sum(int(part["Size"]) for part in parts)
            if completed_bytes > source.size:
                raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "remote upload exceeds source size")
            content_file.seek(completed_bytes)
            if completed_bytes:
                await reporthook(completed_bytes)
        else:
            upload_id = await maybe_await(oss_multipart_upload_init(current.object_key, **options))
            if not isinstance(upload_id, str) or not upload_id.strip():
                raise NetdiskRapidError("TARGET_UPLOAD_RESPONSE_INVALID", "OSS upload id is unavailable")
            current = replace(current, upload_id=upload_id)
            await maybe_await(checkpoint_sink(current))
        if completed_bytes < source.size:
            async for part in oss_multipart_upload_part_iter(
                current.object_key,
                upload_id=current.upload_id,
                file=content_file,
                partsize=current.part_size,
                part_number_start=len(parts) + 1,
                reporthook=reporthook,
                **options,
            ):
                parts.append(part)
        if sum(int(part["Size"]) for part in parts) != source.size:
            raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "OSS parts do not match source size")
        return await self._finish_oss_upload(
            current,
            checkpoint_sink,
            lambda pending: oss_multipart_upload_complete(pending.object_key, upload_id=pending.upload_id, parts=parts, callback=pending.callback, **options),
        )

    @staticmethod
    async def _finish_oss_upload(checkpoint, checkpoint_sink, operation):
        current = replace(checkpoint, completion_requested=True)
        await maybe_await(checkpoint_sink(current))
        try:
            payload = await maybe_await(operation(current))
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise NetdiskRapidError(
                "TARGET_UPLOAD_OUTCOME_UNKNOWN", "OSS completion result is unknown; preserve the checkpoint and verify the delivery"
            ) from exc
        return payload, current

    async def verify(self, result: TargetWriteResult, expected: ResolvedNativeSource) -> bool:
        if not result.success or not result.target_file_id or self._metadata_loader is None:
            return False
        try:
            metadata = await maybe_await(self._metadata_loader(result.target_file_id))
        except (NetdiskRapidError, OSError, RuntimeError, TypeError, ValueError):
            return False
        if not isinstance(metadata, dict):
            return False
        file_id = _optional_text(metadata.get("file_id") or metadata.get("id"))
        name = _optional_text(metadata.get("name") or metadata.get("file_name"))
        size = _optional_int(metadata.get("size") if "size" in metadata else metadata.get("file_size"))
        sha1 = _normalize_sha1(metadata.get("sha1"))
        expected_sha1 = _normalize_sha1(expected.hashes.sha1)
        if (file_id, name, size) != (result.target_file_id, expected.name, expected.size):
            return False
        if result.target_cid is not None and target_parent_id(metadata) != result.target_cid:
            return False
        return expected_sha1 is None or sha1 == expected_sha1

    async def cancel(self, checkpoint: UploadCheckpoint) -> None:
        if checkpoint.completion_requested and not checkpoint.target_file_id:
            raise NetdiskRapidError("TARGET_UPLOAD_OUTCOME_UNKNOWN", "OSS completion result must be verified before cancellation")
        if self._abort_upload is None and checkpoint.object_key and checkpoint.upload_id:
            from p115oss.oss import oss_multipart_upload_cancel

            token = await _load_upload_token()
            deleted = await maybe_await(
                oss_multipart_upload_cancel(
                    checkpoint.object_key,
                    checkpoint.upload_id,
                    token=token,
                    bucket=checkpoint.bucket,
                    endpoint=checkpoint.endpoint or "https://oss-cn-shenzhen.aliyuncs.com",
                    async_=True,
                    timeout=30,
                    retries=False,
                    follow_redirects=False,
                )
            )
            if deleted is not True:
                raise NetdiskRapidError("TARGET_UPLOAD_CANCEL_FAILED", "OSS upload cancellation failed")
            return
        if self._abort_upload is None:
            raise NetdiskRapidError("TARGET_UPLOAD_CANCEL_UNAVAILABLE", "target upload cancel transport is unavailable")
        await maybe_await(self._abort_upload(checkpoint))

    async def close(self) -> None:
        for name in ("aclose", "close"):
            closer = getattr(self._sdk_client, name, None)
            if callable(closer):
                await maybe_await(closer())
                return

    def _range_callback(self, source: ResolvedNativeSource, content_file: Any | None = None):
        async def read(sign_check: str) -> bytes:
            try:
                raw = str(sign_check).removeprefix("bytes=")
                start_text, end_text = raw.split("-", 1)
                start, end = int(start_text), int(end_text)
            except (TypeError, ValueError) as exc:
                raise NetdiskRapidError("PROOF_RANGE_PARSE_FAILED", "target upload proof range is invalid") from exc
            if end < start or source.content is None:
                raise NetdiskRapidError("PROOF_RANGE_PARSE_FAILED", "target upload proof range is invalid")
            if content_file is not None:
                position = content_file.tell()
                try:
                    content_file.seek(start)
                    content = content_file.read(end - start + 1)
                finally:
                    content_file.seek(position)
                if len(content) != end - start + 1:
                    raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "target upload proof range length mismatch")
                return content
            return await source.content.read_range(start, end - start + 1)

        return read

    def _result_from_payload(self, payload: object, source: ResolvedNativeSource) -> TargetWriteResult | None:
        if not isinstance(payload, dict) or _rapid_response_failure(payload) is not None:
            return None
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        if not isinstance(data, dict):
            return None
        if _rapid_response_failure(data) is not None:
            return None
        reused = payload.get("reuse") is True or data.get("reuse") is True
        file_id = _target_file_id(data, self._sdk_client)
        if file_id is None:
            return None
        return TargetWriteResult(
            True,
            file_id,
            _optional_text(data.get("file_name") or data.get("name")) or source.name,
            _optional_int(data.get("file_size") if "file_size" in data else data.get("size")) or source.size,
            _normalize_sha1(data.get("sha1")) or _normalize_sha1(source.hashes.sha1),
            reused=reused,
        )


def _raise_nested_cancel(exc):
    cause: BaseException | None = exc
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        if isinstance(cause, asyncio.CancelledError):
            raise cause from None
        seen.add(id(cause))
        cause = cause.__cause__ or cause.__context__


def _delivery_checkpoint(checkpoint, result, source, target_cid):
    return replace(
        checkpoint,
        target_file_id=result.target_file_id,
        receipt_name=source.name,
        receipt_size=source.size,
        receipt_sha1=source.hashes.sha1,
        receipt_reused=result.reused,
        target_cid=target_cid,
    )


def _target_file_id(payload: dict[str, object], sdk_client: Any) -> str | None:
    file_id = _optional_text(payload.get("file_id") or payload.get("fileid") or payload.get("id"))
    if file_id not in (None, "0"):
        return file_id
    # SDK reuse can return fileid=0; fs_file requires an ID, not a pickcode.
    pickcode = _optional_text(payload.get("pickcode") or payload.get("pick_code"))
    decoder = getattr(sdk_client, "to_id", None)
    if pickcode is None or not callable(decoder):
        return None
    try:
        decoded_id = decoder(pickcode)
    except (KeyError, TypeError, ValueError):
        return None
    if isinstance(decoded_id, bool) or not isinstance(decoded_id, int) or decoded_id <= 0:
        return None
    return str(decoded_id)


def _upload_callback(payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise NetdiskRapidError("TARGET_UPLOAD_RESPONSE_INVALID", "target upload init response is invalid")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    callback = data.get("callback") if isinstance(data, dict) else None
    if not isinstance(callback, dict) or not callback:
        raise NetdiskRapidError("TARGET_UPLOAD_RESPONSE_INVALID", "target upload init response has no callback")
    return callback


def _checkpoint_from_upload_error(exc: BaseException, fallback: UploadCheckpoint) -> UploadCheckpoint | None:
    state = exc.args[0] if exc.args and isinstance(exc.args[0], dict) else None
    if state is None:
        return fallback if fallback.upload_id else None
    upload_id = _optional_text(state.get("upload_id")) or fallback.upload_id
    callback = state.get("callback") if isinstance(state.get("callback"), dict) else fallback.callback
    return replace(fallback, upload_id=upload_id, callback=callback) if upload_id else None


def _oss_endpoint(value: object) -> str:
    endpoint = _optional_text(value) or "https://oss-cn-shenzhen.aliyuncs.com"
    if endpoint.startswith("http://"):
        endpoint = "https://" + endpoint[7:]
    if "://" not in endpoint:
        endpoint = "https://" + endpoint
    return endpoint


def _normalize_sha1(value: object) -> str | None:
    normalized = str(value or "").strip().upper()
    if len(normalized) != 40 or any(character not in "0123456789ABCDEF" for character in normalized):
        return None
    return normalized


def target_parent_id(metadata: dict) -> str | None:
    parents = set()
    for key in ("parent_id", "cid", "pid"):
        raw = metadata.get(key)
        if raw is None or isinstance(raw, str) and not raw.strip():
            continue
        if type(raw) is not int and not isinstance(raw, str):
            return None
        parent = str(raw).strip()
        if not parent.isascii() or not parent.isdecimal():
            return None
        parents.add(parent)
    return next(iter(parents)) if len(parents) == 1 else None


def _optional_text(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    text = str(value or "").strip()
    return text or None


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None
