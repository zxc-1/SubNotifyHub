from __future__ import annotations

from dataclasses import asdict

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import OpenListTransferOperation
from services.netdisk_rapid.openlist_transfer_client import OpenListTransferClient, OpenListTransferSubmission, OpenListTransferTask

pytestmark = pytest.mark.asyncio


class NoAccess:
    def __getattr__(self, name):
        pytest.fail(f"retired transfer accessed transport or token: {name}")

    def __str__(self):
        pytest.fail("retired transfer evaluated token")


@pytest.mark.parametrize("operation", [OpenListTransferOperation.COPY, OpenListTransferOperation.MOVE])
@pytest.mark.parametrize("method", ["submit", "info", "cancel", "retry"])
@pytest.mark.parametrize("error_prefix", ["OPENLIST_TRANSFER", "POWERLIST_TRANSFER"])
async def test_retired_transfer_operations_never_access_http_or_token(operation, method, error_prefix):
    client = OpenListTransferClient(base_url=NoAccess(), token=NoAccess(), http_client=NoAccess(), error_prefix=error_prefix)
    args = (operation, "/source/movie.mkv", "/destination") if method == "submit" else (operation, "historic-task")

    with pytest.raises(NetdiskRapidError) as error:
        await getattr(client, method)(*args)

    assert error.value.code == "OPENLIST_RETIRED"
    assert "Python Rapid" in error.value.message


@pytest.mark.parametrize(
    ("state", "succeeded", "terminal"),
    [
        ("success", True, True),
        ("succeeded", True, True),
        ("failed", False, True),
        ("canceled", False, True),
        ("cancelled", False, True),
        ("running", False, False),
        ("pending", False, False),
        (" SUCCEEDED ", True, True),
    ],
)
async def test_historical_transfer_receipts_preserve_terminal_state_semantics(state, succeeded, terminal):
    task = OpenListTransferTask(**{"task_id": "historic-task", "state": state, "status": "history", "progress": 100.0, "total_bytes": 4096})
    receipt = OpenListTransferSubmission(task)

    assert receipt.task.task_id == "historic-task"
    assert task.succeeded is succeeded
    assert task.terminal is terminal
    assert asdict(task)["total_bytes"] == 4096
    assert OpenListTransferSubmission(None).task is None
