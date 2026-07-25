from __future__ import annotations

import importlib
from typing import Any

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError

pytestmark = pytest.mark.asyncio


class FakeResponse:
    def __init__(self, payload: object, *, status_code: int = 200, json_error: ValueError | None = None) -> None:
        self.payload = payload
        self.status_code = status_code
        self.json_error = json_error

    def json(self) -> object:
        if self.json_error is not None:
            raise self.json_error
        return self.payload


class FakeHttp:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append(("POST", url, kwargs))
        return self.responses.pop(0)


def move_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_move_client")
    except ModuleNotFoundError:
        pytest.fail("OpenList move client module is not implemented")


def build_client(http: FakeHttp, *, token: str = "secret"):
    return move_module().OpenListMoveClient(base_url="https://openlist.example/", token=token, http_client=http)


async def test_submit_move_uses_one_exact_name_without_overwrite() -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "tasks": [
                            {
                                "id": "move-1",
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

    submission = await build_client(http).submit("/夸克网盘/tmp/Movie.mkv", "/115网盘/秒传")

    assert http.calls == [
        (
            "POST",
            "https://openlist.example/api/fs/move",
            {
                "json": {
                    "src_dir": "/夸克网盘/tmp",
                    "dst_dir": "/115网盘/秒传",
                    "names": ["Movie.mkv"],
                    "overwrite": False,
                    "skip_existing": False,
                },
                "headers": {"Authorization": "secret"},
            },
        )
    ]
    assert submission.task is not None
    assert submission.task.task_id == "move-1"
    assert submission.task.total_bytes == 10


async def test_submit_accepts_synchronous_completion_without_task() -> None:
    http = FakeHttp([FakeResponse({"code": 200, "data": {"tasks": []}})])

    submission = await build_client(http).submit("/夸克网盘/tmp/a.mkv", "/115网盘")

    assert submission.task is None


async def test_info_uses_tid_query_and_clamps_numeric_progress() -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "id": "move-1",
                        "state": "running",
                        "status": "uploading",
                        "progress": "125.5",
                        "total_bytes": "100",
                        "error": None,
                    },
                }
            )
        ]
    )

    task = await build_client(http).info("move-1")

    assert http.calls[0] == (
        "POST",
        "https://openlist.example/api/task/move/info",
        {"params": {"tid": "move-1"}, "headers": {"Authorization": "secret"}},
    )
    assert task.progress == 100.0
    assert task.total_bytes == 100


async def test_cancel_and_retry_use_the_bound_task_id_only() -> None:
    http = FakeHttp([FakeResponse({"code": 200, "data": {}}), FakeResponse({"code": 200, "data": {}})])
    client = build_client(http)

    await client.cancel("move-1")
    await client.retry("move-1")

    assert [(call[1], call[2].get("params")) for call in http.calls] == [
        ("https://openlist.example/api/task/move/cancel", {"tid": "move-1"}),
        ("https://openlist.example/api/task/move/retry", {"tid": "move-1"}),
    ]


@pytest.mark.parametrize(
    "source,destination",
    [
        ("relative/a.mkv", "/115网盘"),
        ("/", "/115网盘"),
        ("/夸克/../a.mkv", "/115网盘"),
        ("/夸克/a.mkv/", "/115网盘"),
        ("/夸克/a.mkv", "relative"),
        ("/夸克/a.mkv", "/115/../root"),
    ],
)
async def test_submit_rejects_ambiguous_paths_before_request(source: str, destination: str) -> None:
    http = FakeHttp([])

    with pytest.raises(NetdiskRapidError) as exc:
        await build_client(http).submit(source, destination)

    assert exc.value.code == "OPENLIST_MOVE_REQUEST_INVALID"
    assert http.calls == []


async def test_info_rejects_non_object_task_data_without_leaking_token() -> None:
    http = FakeHttp([FakeResponse({"code": 200, "data": ["secret"]})])

    with pytest.raises(NetdiskRapidError) as exc:
        await build_client(http).info("move-1")

    assert exc.value.code == "OPENLIST_MOVE_RESPONSE_INVALID"
    assert "secret" not in exc.value.message


async def test_info_rejects_boolean_progress_and_total() -> None:
    http = FakeHttp(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "id": "move-1",
                        "state": "running",
                        "status": "uploading",
                        "progress": True,
                        "total_bytes": False,
                    },
                }
            )
        ]
    )

    with pytest.raises(NetdiskRapidError) as exc:
        await build_client(http).info("move-1")

    assert exc.value.code == "OPENLIST_MOVE_RESPONSE_INVALID"


async def test_auth_failure_uses_stable_error_without_token() -> None:
    http = FakeHttp([FakeResponse({"code": 401, "message": "secret denied"}, status_code=401)])

    with pytest.raises(NetdiskRapidError) as exc:
        await build_client(http).info("move-1")

    assert exc.value.code == "OPENLIST_MOVE_AUTH_FAILED"
    assert "secret" not in exc.value.message


async def test_business_failure_is_sanitized() -> None:
    http = FakeHttp([FakeResponse({"code": 500, "message": "move failed token=secret"})])

    with pytest.raises(NetdiskRapidError) as exc:
        await build_client(http).retry("move-1")

    assert exc.value.code == "OPENLIST_MOVE_TASK_FAILED"
    assert "secret" not in exc.value.message


async def test_invalid_json_is_a_stable_response_error() -> None:
    http = FakeHttp([FakeResponse(None, json_error=ValueError("secret malformed"))])

    with pytest.raises(NetdiskRapidError) as exc:
        await build_client(http).info("move-1")

    assert exc.value.code == "OPENLIST_MOVE_RESPONSE_INVALID"
    assert "secret" not in exc.value.message
