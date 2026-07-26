from __future__ import annotations

import importlib
from typing import Any

import pytest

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
                                "state": "pending",
                                "status": "queued",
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


async def test_info_cancel_and_retry_keep_the_selected_copy_operation() -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "id": "copy-1",
                        "state": "running",
                        "status": "copying",
                        "progress": 50,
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

    assert task.progress == 50.0
    assert [(call[1], call[2].get("params")) for call in http.calls] == [
        ("https://openlist.example/api/task/copy/info", {"tid": "copy-1"}),
        ("https://openlist.example/api/task/copy/cancel", {"tid": "copy-1"}),
        ("https://openlist.example/api/task/copy/retry", {"tid": "copy-1"}),
    ]
