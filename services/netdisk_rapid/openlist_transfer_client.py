from __future__ import annotations

import math
import posixpath
from dataclasses import dataclass
from typing import Any

import httpx

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import OpenListTransferOperation
from services.netdisk_rapid.sanitization import redact_sensitive_text

_SUCCESS_CODES = {0, 200, "0", "200"}
_SUCCEEDED_STATES = {"success", "succeeded"}
_TERMINAL_STATES = {*_SUCCEEDED_STATES, "failed", "canceled", "cancelled"}
_OPENLIST_V4_TASK_STATES = {
    0: "pending",
    1: "running",
    2: "succeeded",
    3: "canceling",
    4: "canceled",
    5: "errored",
    6: "failing",
    7: "failed",
    8: "waiting_retry",
    9: "before_retry",
}


@dataclass(frozen=True, slots=True)
class OpenListTransferTask:
    task_id: str
    state: str
    status: str
    progress: float
    total_bytes: int
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.state.strip().lower() in _SUCCEEDED_STATES

    @property
    def terminal(self) -> bool:
        return self.state.strip().lower() in _TERMINAL_STATES


@dataclass(frozen=True, slots=True)
class OpenListTransferSubmission:
    task: OpenListTransferTask | None


class OpenListTransferClient:
    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        http_client: Any,
        error_prefix: str = "OPENLIST_TRANSFER",
    ) -> None:
        self._base_url = str(base_url or "").rstrip("/")
        self._token = str(token or "")
        self._http_client = http_client
        self._error_prefix = error_prefix

    async def submit(
        self,
        operation: OpenListTransferOperation,
        source_path: str,
        destination_dir: str,
    ) -> OpenListTransferSubmission:
        operation = _operation(operation, error_prefix=self._error_prefix)
        source = _absolute_path(source_path, file_path=True, error_prefix=self._error_prefix)
        destination = _absolute_path(destination_dir, file_path=False, error_prefix=self._error_prefix)
        payload = {
            "src_dir": posixpath.dirname(source),
            "dst_dir": destination,
            "names": [posixpath.basename(source)],
            "overwrite": False,
            "skip_existing": False,
        }
        body = await self._post(_endpoint(operation, "submit"), json=payload)
        data = body.get("data")
        if data is None:
            return OpenListTransferSubmission(task=None)
        if not isinstance(data, dict):
            raise self._error("RESPONSE_INVALID", "OpenList transfer response data is invalid")
        if "tasks" not in data:
            if "id" in data:
                return OpenListTransferSubmission(task=self._parse_task(data))
            return OpenListTransferSubmission(task=None)
        task_data = self._single_task(data["tasks"], allow_empty=True)
        return OpenListTransferSubmission(task=self._parse_task(task_data) if task_data is not None else None)

    async def info(self, operation: OpenListTransferOperation, task_id: str) -> OpenListTransferTask:
        operation = _operation(operation, error_prefix=self._error_prefix)
        body = await self._post(_endpoint(operation, "info"), params={"tid": _task_id(task_id, error_prefix=self._error_prefix)})
        data = body.get("data")
        if not isinstance(data, dict):
            raise self._error("RESPONSE_INVALID", "OpenList transfer task response is invalid")
        if "tasks" in data:
            task_data = self._single_task(data["tasks"], allow_empty=False)
        else:
            task_data = data.get("task", data)
        if not isinstance(task_data, dict):
            raise self._error("RESPONSE_INVALID", "OpenList transfer task response is invalid")
        return self._parse_task(task_data)

    async def cancel(self, operation: OpenListTransferOperation, task_id: str) -> None:
        operation = _operation(operation, error_prefix=self._error_prefix)
        await self._post(_endpoint(operation, "cancel"), params={"tid": _task_id(task_id, error_prefix=self._error_prefix)})

    async def retry(self, operation: OpenListTransferOperation, task_id: str) -> None:
        operation = _operation(operation, error_prefix=self._error_prefix)
        await self._post(_endpoint(operation, "retry"), params={"tid": _task_id(task_id, error_prefix=self._error_prefix)})

    async def _post(
        self,
        path: str,
        *,
        json: dict[str, object] | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, object]:
        if not self._base_url or not self._token:
            raise self._error("REQUEST_FAILED", "OpenList transfer transport is not configured")
        kwargs: dict[str, object] = {"headers": {"Authorization": self._token}}
        if json is not None:
            kwargs["json"] = json
        if params is not None:
            kwargs["params"] = params
        try:
            response = await maybe_await(self._http_client.post(self._base_url + path, **kwargs))
        except (httpx.HTTPError, OSError) as exc:
            raise self._error("REQUEST_FAILED", redact_sensitive_text(exc, extra_secrets=(self._token,))) from exc
        status_code = getattr(response, "status_code", None)
        if status_code in {401, 403}:
            raise self._error("AUTH_FAILED", "OpenList transfer authentication failed")
        if isinstance(status_code, int) and not isinstance(status_code, bool) and status_code >= 400:
            raise self._error("REQUEST_FAILED", f"OpenList transfer request failed with HTTP {status_code}")
        try:
            body = await maybe_await(response.json())
        except (TypeError, ValueError) as exc:
            raise self._error("RESPONSE_INVALID", "OpenList transfer response is not valid JSON") from exc
        if not isinstance(body, dict):
            raise self._error("RESPONSE_INVALID", "OpenList transfer response is not an object")
        if body.get("code") not in _SUCCESS_CODES:
            raise self._error("TASK_FAILED", _message(body) or "OpenList transfer task request failed")
        return body

    def _parse_task(self, payload: dict[str, object]) -> OpenListTransferTask:
        task_id = _optional_identifier(payload.get("id"))
        if task_id is None:
            raise self._error("RESPONSE_INVALID", "OpenList transfer task id is invalid")
        raw_state = payload.get("state")
        state = _task_state(raw_state)
        status = _optional_text(payload.get("status"))
        state_missing = raw_state is None or (isinstance(raw_state, str) and not raw_state.strip())
        if state is None and (not state_missing or status is None):
            raise self._error("RESPONSE_INVALID", "OpenList transfer task state is invalid")
        progress = _progress(payload.get("progress", 0))
        total_bytes = _non_negative_int(payload.get("total_bytes", 0))
        if progress is None or total_bytes is None:
            raise self._error("RESPONSE_INVALID", "OpenList transfer task progress is invalid")
        error_value = payload.get("error")
        if error_value is None:
            error = None
        elif isinstance(error_value, str):
            error = redact_sensitive_text(error_value, extra_secrets=(self._token,))
        else:
            raise self._error("RESPONSE_INVALID", "OpenList transfer task error is invalid")
        return OpenListTransferTask(
            task_id=task_id,
            state=state or status or "unknown",
            status=status or state or "unknown",
            progress=progress,
            total_bytes=total_bytes,
            error=error,
        )

    def _single_task(self, value: object, *, allow_empty: bool) -> dict[str, object] | None:
        if not isinstance(value, list) or len(value) > 1 or (not allow_empty and len(value) != 1) or any(not isinstance(item, dict) for item in value):
            raise self._error("RESPONSE_INVALID", "OpenList transfer task list is invalid")
        return value[0] if value else None

    def _error(self, suffix: str, message: object) -> NetdiskRapidError:
        return NetdiskRapidError(f"{self._error_prefix}_{suffix}", redact_sensitive_text(message, extra_secrets=(self._token,)))


def _endpoint(operation: OpenListTransferOperation, action: str) -> str:
    if action == "submit":
        return f"/api/fs/{operation.value}"
    return f"/api/task/{operation.value}/{action}"


def _operation(value: object, *, error_prefix: str) -> OpenListTransferOperation:
    if not isinstance(value, OpenListTransferOperation):
        raise NetdiskRapidError(f"{error_prefix}_REQUEST_INVALID", "OpenList transfer operation is invalid")
    return value


def _absolute_path(value: object, *, file_path: bool, error_prefix: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or not value.startswith("/"):
        raise NetdiskRapidError(f"{error_prefix}_REQUEST_INVALID", "OpenList transfer path must be absolute")
    if value != "/" and value.endswith("/"):
        raise NetdiskRapidError(f"{error_prefix}_REQUEST_INVALID", "OpenList transfer path has an invalid trailing separator")
    segments = value.split("/")[1:]
    if any(segment in {"", ".", ".."} for segment in segments):
        raise NetdiskRapidError(f"{error_prefix}_REQUEST_INVALID", "OpenList transfer path contains an invalid segment")
    if value == "/" or posixpath.normpath(value) != value:
        raise NetdiskRapidError(f"{error_prefix}_REQUEST_INVALID", "OpenList transfer path is invalid")
    if file_path and not posixpath.basename(value):
        raise NetdiskRapidError(f"{error_prefix}_REQUEST_INVALID", "OpenList transfer source file is invalid")
    return value


def _task_id(value: object, *, error_prefix: str) -> str:
    task_id = _optional_identifier(value)
    if task_id is None:
        raise NetdiskRapidError(f"{error_prefix}_REQUEST_INVALID", "OpenList transfer task id is required")
    return task_id


def _optional_identifier(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, str | int):
        return None
    text = str(value).strip()
    return text or None


def _optional_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _task_state(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return _OPENLIST_V4_TASK_STATES.get(value)
    text = _optional_text(value)
    if text is None:
        return None
    if text.lstrip("-").isdigit():
        return _OPENLIST_V4_TASK_STATES.get(int(text))
    return text.lower()


def _progress(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return min(100.0, max(0.0, number))


def _non_negative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _message(payload: dict[str, object]) -> str | None:
    for key in ("message", "msg", "error"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None
