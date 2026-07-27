from __future__ import annotations

import importlib
from typing import Any

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import OpenListTransferOperation

pytestmark = pytest.mark.asyncio


class FakeResponse:
    def __init__(self, payload: object, *, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def json(self) -> object:
        return self.payload


class FakeHttp:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append(("POST", url, kwargs))
        return self.responses.pop(0)


def transfer_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_transfer_client")
    except ModuleNotFoundError:
        pytest.fail("OpenList transfer client module is not implemented")


def build_client(http: FakeHttp):
    return transfer_module().OpenListTransferClient(
        base_url="https://openlist.example/",
        token="secret",
        http_client=http,
    )


def task_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": "copy-1",
        "state": 1,
        "status": "running",
        "progress": "25.5",
        "total_bytes": "4096",
        "error": "task-payload-marker token=secret",
    }
    payload.update(overrides)
    return payload


def assert_safe_response_error(exc: NetdiskRapidError, *, expected_message: str | None = None) -> None:
    assert exc.code == "OPENLIST_TRANSFER_RESPONSE_INVALID"
    if expected_message is not None:
        assert exc.message == expected_message
    error_text = str(exc).lower()
    for forbidden in ("secret", "response-body-marker", "task-payload-marker", "sensitive-task-id"):
        assert forbidden not in error_text


@pytest.mark.parametrize(
    ("operation", "task_id"),
    [
        (OpenListTransferOperation.COPY, "copy-1"),
        (OpenListTransferOperation.MOVE, "move-1"),
    ],
)
async def test_submit_uses_operation_endpoint_and_never_overwrites(operation, task_id) -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "tasks": [
                            {
                                "id": task_id,
                                "state": 0,
                                "status": "",
                                "progress": 0,
                                "total_bytes": 10,
                            }
                        ]
                    },
                }
            )
        ]
    )

    submission = await build_client(http).submit(operation, "/share/Movie.mkv", "/115网盘")

    assert http.calls == [
        (
            "POST",
            f"https://openlist.example/api/fs/{operation.value}",
            {
                "json": {
                    "src_dir": "/share",
                    "dst_dir": "/115网盘",
                    "names": ["Movie.mkv"],
                    "overwrite": False,
                    "skip_existing": False,
                },
                "headers": {"Authorization": "secret"},
            },
        )
    ]
    assert submission.task is not None
    assert submission.task.task_id == task_id
    assert submission.task.state == "pending"
    assert submission.task.status == "pending"


async def test_info_cancel_and_retry_keep_the_selected_copy_operation() -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "id": "copy-1",
                        "state": 2,
                        "status": "uploading",
                        "progress": 100,
                        "total_bytes": 10,
                    },
                }
            ),
            FakeResponse({"code": 200, "data": {}}),
            FakeResponse({"code": 200, "data": {}}),
        ]
    )
    client = build_client(http)

    task = await client.info(OpenListTransferOperation.COPY, "copy-1")
    await client.cancel(OpenListTransferOperation.COPY, "copy-1")
    await client.retry(OpenListTransferOperation.COPY, "copy-1")

    assert task.state == "succeeded"
    assert task.status == "uploading"
    assert task.progress == 100.0
    assert task.succeeded is True
    assert task.terminal is True
    assert [(call[1], call[2].get("params")) for call in http.calls] == [
        ("https://openlist.example/api/task/copy/info", {"tid": "copy-1"}),
        ("https://openlist.example/api/task/copy/cancel", {"tid": "copy-1"}),
        ("https://openlist.example/api/task/copy/retry", {"tid": "copy-1"}),
    ]


@pytest.mark.parametrize(
    ("raw_state", "expected_state", "terminal"),
    [
        (0, "pending", False),
        (1, "running", False),
        (2, "succeeded", True),
        (3, "canceling", False),
        (4, "canceled", True),
        (5, "errored", False),
        (6, "failing", False),
        (7, "failed", True),
        (8, "waiting_retry", False),
        (9, "before_retry", False),
    ],
)
async def test_info_maps_openlist_v4_numeric_task_states(raw_state: int, expected_state: str, terminal: bool) -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "id": "move-1",
                        "state": raw_state,
                        "status": "",
                        "progress": 0,
                        "total_bytes": 10,
                    },
                }
            )
        ]
    )

    task = await build_client(http).info(OpenListTransferOperation.MOVE, "move-1")

    assert task.state == expected_state
    assert task.status == expected_state
    assert task.terminal is terminal


async def test_info_parses_powerlist_v4_single_task_list_with_state_precedence() -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "message": "response-body-marker token=secret",
                    "data": {
                        "tasks": [
                            task_payload(
                                id="copy-v4-1",
                                state=2,
                                status="running",
                                progress="87.5",
                                total_bytes="8192",
                                error=None,
                            )
                        ]
                    },
                }
            )
        ]
    )

    task = await build_client(http).info(OpenListTransferOperation.COPY, "copy-v4-1")

    assert task.task_id == "copy-v4-1"
    assert task.state == "succeeded"
    assert task.status == "running"
    assert task.progress == 87.5
    assert task.total_bytes == 8192
    assert task.succeeded is True


async def test_info_retains_single_task_object_compatibility() -> None:
    http = FakeHttp([FakeResponse({"code": 200, "data": {"task": task_payload(error=None)}})])

    task = await build_client(http).info(OpenListTransferOperation.COPY, "copy-1")

    assert task.task_id == "copy-1"
    assert task.state == "running"
    assert task.progress == 25.5
    assert task.total_bytes == 4096


@pytest.mark.parametrize("wrapper", ["task", "direct"])
@pytest.mark.parametrize("raw_state", ["", "   "])
async def test_info_blank_state_falls_back_to_status(wrapper: str, raw_state: str) -> None:
    payload = task_payload(state=raw_state, status="running", error=None)
    data = {"task": payload} if wrapper == "task" else payload
    http = FakeHttp([FakeResponse({"code": 200, "data": data})])

    task = await build_client(http).info(OpenListTransferOperation.COPY, "copy-1")

    assert task.state == "running"
    assert task.status == "running"


@pytest.mark.parametrize("raw_state", [10, "10", -1, "-1"])
async def test_info_rejects_unknown_numeric_state_even_with_valid_status(raw_state: int | str) -> None:
    payload = task_payload(state=raw_state, status="running")
    http = FakeHttp([FakeResponse({"code": 200, "data": payload})])

    with pytest.raises(NetdiskRapidError) as exc_info:
        await build_client(http).info(OpenListTransferOperation.COPY, "copy-1")

    assert_safe_response_error(exc_info.value, expected_message="OpenList transfer task state is invalid")


@pytest.mark.parametrize(
    "tasks",
    [
        [],
        [task_payload(), task_payload(id="copy-2")],
        "task-payload-marker",
        ["task-payload-marker"],
    ],
)
async def test_info_rejects_non_single_task_list_with_safe_error(tasks: object) -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "message": "response-body-marker token=secret",
                    "data": {"tasks": tasks},
                }
            )
        ]
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await build_client(http).info(OpenListTransferOperation.COPY, "copy-1")

    assert_safe_response_error(exc_info.value, expected_message="OpenList transfer task list is invalid")


async def test_submit_retains_empty_task_list_as_synchronous_completion() -> None:
    http = FakeHttp([FakeResponse({"code": 200, "data": {"tasks": []}})])

    submission = await build_client(http).submit(OpenListTransferOperation.COPY, "/share/Movie.mkv", "/115")

    assert submission.task is None


@pytest.mark.parametrize(
    "tasks",
    [
        None,
        {},
        [task_payload(), task_payload(id="copy-2")],
        ["task-payload-marker"],
    ],
)
async def test_submit_rejects_malformed_task_lists_with_safe_error(tasks: object) -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "message": "response-body-marker token=secret",
                    "data": {"tasks": tasks},
                }
            )
        ]
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await build_client(http).submit(OpenListTransferOperation.COPY, "/share/Movie.mkv", "/115")

    assert_safe_response_error(exc_info.value, expected_message="OpenList transfer task list is invalid")


@pytest.mark.parametrize(
    "payload",
    [
        task_payload(progress=float("nan")),
        task_payload(progress=float("inf")),
        task_payload(progress="NaN"),
        task_payload(total_bytes=-1),
        task_payload(total_bytes=1.5),
        task_payload(total_bytes="1.5"),
        task_payload(id=True),
        task_payload(state=True),
        task_payload(progress=True),
        task_payload(total_bytes=True),
        {key: value for key, value in task_payload(id="sensitive-task-id").items() if key != "id"},
    ],
)
async def test_info_rejects_invalid_task_fields_without_payload_leak(payload: dict[str, object]) -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "message": "response-body-marker token=secret",
                    "data": {"task": payload},
                }
            )
        ]
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await build_client(http).info(OpenListTransferOperation.COPY, "copy-1")

    assert_safe_response_error(exc_info.value)
