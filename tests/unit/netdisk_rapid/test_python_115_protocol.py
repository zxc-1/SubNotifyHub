from __future__ import annotations

import hashlib
import inspect
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.models import RapidUploadRequest
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class Reader:
    def __init__(self) -> None:
        self.reads: list[tuple[int, int]] = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.reads.append((offset, length))
        return b"abcdef"[offset : offset + length]


def strategy(payloads: list[dict[str, object]], calls: list[dict[str, str]]) -> Pan115NormalRapidStrategy:
    async def upload_init(form, *, async_):
        assert async_ is True
        calls.append(dict(form))
        return payloads.pop(0)

    async def post(url, *, data, headers):
        calls.append(dict(data))
        return SimpleNamespace(json=lambda: payloads.pop(0))

    return Pan115NormalRapidStrategy(
        cookie="UID=synthetic",
        **(
            {"sdk_client": SimpleNamespace(upload_init=upload_init)}
            if "sdk_client" in inspect.signature(Pan115NormalRapidStrategy).parameters
            else {"http_client": SimpleNamespace(post=post)}
        ),
        proof_builder=ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver()),
    )


async def test_115_701_challenge_uses_sdk_and_inclusive_range() -> None:
    calls: list[dict[str, str]] = []
    target = strategy(
        [
            {"status": 7, "statuscode": 701, "sign_key": "challenge", "sign_check": "1-3"},
            {"status": 2, "statuscode": 0, "fileid": "123"},
        ],
        calls,
    )
    reader = Reader()

    result = await target.rapid_upload(RapidUploadRequest("a.bin", 6, "A" * 40, "B" * 40, "100", "source"), reader)

    assert result.success and result.reuse and result.target_file_id == "123"
    assert reader.reads == [(1, 3)]
    assert calls[0]["target"] == "U_1_100"
    assert calls[1]["sign_val"] == hashlib.sha1(b"bcd").hexdigest().upper()


@pytest.mark.parametrize("failure", [{"state": False}, {"statuscode": 403}, {"errno": 99}, {"_http_status": 502}])
async def test_115_rejection_cannot_be_overwritten_by_success(failure) -> None:
    calls: list[dict[str, str]] = []
    target = strategy([{"status": 2, "reuse": True, "fileid": "123", **failure}], calls)

    result = await target.rapid_upload(RapidUploadRequest("a.bin", 6, "A" * 40, "B" * 40, "100", "source"), Reader())

    assert result.success is False
    assert result.reuse is False
    assert result.target_file_id is None
    assert result.error_code != "TARGET_RAPID_MISS"
    assert len(calls) == 1
