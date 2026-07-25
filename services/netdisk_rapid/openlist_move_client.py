from __future__ import annotations

import math
import posixpath
from dataclasses import dataclass
from typing import Any

import httpx

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.sanitization import redact_sensitive_text

_SUCCESS_CODES = {0, 200, "0", "200"}
_SUCCEEDED_STATES = {"success", "succeeded"}
_TERMINAL_STATES = {*_SUCCEEDED_STATES, "failed", "canceled", "cancelled"}


@dataclass(frozen=True, slots=True)
class OpenListMoveTask:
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
class OpenListMoveSubmission:
    task: OpenListMoveTask | None


class OpenListMoveClient:
    def __init__(self, *, base_url: str, token: str, http_client: Any) -> None:
        self._base_url = str(base_url or "").rstrip("/")
        self._token = str(token or "")
        self._http_client = http_client

    async def submit(self, source_path: str, destination_dir: str) -> OpenListMoveSubmission:
        source = _absolute_path(source_path, file_path=True)
        destination = _absolute_path(destination_dir, file_path=False)
        payload = {
            "src_dir": posixpath.dirname(source),
            "dst_dir": destination,
            "names": [posixpath.basename(source)],
            "overwrite": False,
            "skip_existing": False,
        }
        body = await self._post("/api/fs/move", json=payload)
        data = body.get("data")
        if data is None:
            return OpenListMoveSubmission(task=None)
        if not isinstance(data, dict):
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move response data is invalid")
        tasks = data.get("tasks")
        if tasks is None:
            if "id" in data:
                return OpenListMoveSubmission(task=self._parse_task(data))
            return OpenListMoveSubmission(task=None)
        if not isinstance(tasks, list) or len(tasks) > 1 or any(not isinstance(item, dict) for item in tasks):
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task list is invalid")
        return OpenListMoveSubmission(task=self._parse_task(tasks[0]) if tasks else None)

    async def info(self, task_id: str) -> OpenListMoveTask:
        tid = _task_id(task_id)
        body = await self._post("/api/task/move/info", params={"tid": tid})
        data = body.get("data")
        if not isinstance(data, dict):
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task response is invalid")
        task_data = data.get("task", data)
        if not isinstance(task_data, dict):
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task response is invalid")
        return self._parse_task(task_data)

    async def cancel(self, task_id: str) -> None:
        await self._post("/api/task/move/cancel", params={"tid": _task_id(task_id)})

    async def retry(self, task_id: str) -> None:
        await self._post("/api/task/move/retry", params={"tid": _task_id(task_id)})

    async def _post(
        self,
        path: str,
        *,
        json: dict[str, object] | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, object]:
        if not self._base_url or not self._token:
            raise self._error("OPENLIST_MOVE_REQUEST_FAILED", "OpenList move transport is not configured")
        kwargs: dict[str, object] = {"headers": {"Authorization": self._token}}
        if json is not None:
            kwargs["json"] = json
        if params is not None:
            kwargs["params"] = params
        try:
            response = await maybe_await(self._http_client.post(self._base_url + path, **kwargs))
        except (httpx.HTTPError, OSError) as exc:
            raise self._error("OPENLIST_MOVE_REQUEST_FAILED", redact_sensitive_text(exc, extra_secrets=(self._token,))) from exc
        status_code = getattr(response, "status_code", None)
        if status_code in {401, 403}:
            raise self._error("OPENLIST_MOVE_AUTH_FAILED", "OpenList move authentication failed")
        if isinstance(status_code, int) and not isinstance(status_code, bool) and status_code >= 400:
            raise self._error("OPENLIST_MOVE_REQUEST_FAILED", f"OpenList move request failed with HTTP {status_code}")
        try:
            body = await maybe_await(response.json())
        except (TypeError, ValueError) as exc:
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move response is not valid JSON") from exc
        if not isinstance(body, dict):
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move response is not an object")
        if body.get("code") not in _SUCCESS_CODES:
            message = _message(body) or "OpenList move task request failed"
            raise self._error("OPENLIST_MOVE_TASK_FAILED", message)
        return body

    def _parse_task(self, payload: dict[str, object]) -> OpenListMoveTask:
        task_id = _optional_identifier(payload.get("id"))
        if task_id is None:
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task id is invalid")
        state = _optional_text(payload.get("state"))
        status = _optional_text(payload.get("status"))
        if state is None and status is None:
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task state is invalid")
        progress = _progress(payload.get("progress", 0))
        total_bytes = _non_negative_int(payload.get("total_bytes", 0))
        if progress is None or total_bytes is None:
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task progress is invalid")
        error_value = payload.get("error")
        if error_value is None:
            error = None
        elif isinstance(error_value, str):
            error = redact_sensitive_text(error_value, extra_secrets=(self._token,))
        else:
            raise self._error("OPENLIST_MOVE_RESPONSE_INVALID", "OpenList move task error is invalid")
        return OpenListMoveTask(
            task_id=task_id,
            state=state or status or "unknown",
            status=status or state or "unknown",
            progress=progress,
            total_bytes=total_bytes,
            error=error,
        )

    def _error(self, code: str, message: object) -> NetdiskRapidError:
        return NetdiskRapidError(code, redact_sensitive_text(message, extra_secrets=(self._token,)))


def _absolute_path(value: object, *, file_path: bool) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or not value.startswith("/"):
        raise NetdiskRapidError("OPENLIST_MOVE_REQUEST_INVALID", "OpenList move path must be absolute")
    if value != "/" and value.endswith("/"):
        raise NetdiskRapidError("OPENLIST_MOVE_REQUEST_INVALID", "OpenList move path has an invalid trailing separator")
    segments = value.split("/")[1:]
    if any(segment in {"", ".", ".."} for segment in segments):
        raise NetdiskRapidError("OPENLIST_MOVE_REQUEST_INVALID", "OpenList move path contains an invalid segment")
    if value == "/" or posixpath.normpath(value) != value:
        raise NetdiskRapidError("OPENLIST_MOVE_REQUEST_INVALID", "OpenList move path is invalid")
    if file_path and not posixpath.basename(value):
        raise NetdiskRapidError("OPENLIST_MOVE_REQUEST_INVALID", "OpenList move source file is invalid")
    return value


def _task_id(value: object) -> str:
    task_id = _optional_identifier(value)
    if task_id is None:
        raise NetdiskRapidError("OPENLIST_MOVE_REQUEST_INVALID", "OpenList move task id is required")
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
