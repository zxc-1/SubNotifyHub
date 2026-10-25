from __future__ import annotations

import hashlib

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidUploadRequest
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class FakeSdk:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []

    async def upload_init(self, form, *, async_):
        assert async_ is True
        self.calls.append(dict(form))
        assert not any("cookie" in key.lower() or "token" in key.lower() for key in form)
        assert "UID=secret" not in repr(form)
        return self.payloads.pop(0)


class Reader:
    def __init__(self):
        self.reads = []

    async def read_range(self, offset, length):
        self.reads.append((offset, length))
        return b"abcdef"[offset : offset + length]


def request():
    return RapidUploadRequest("a.mkv", 6, "a" * 40, "b" * 40, "100", "source-1")


def strategy(sdk):
    return Pan115NormalRapidStrategy(
        cookie="UID=secret",
        sdk_client=sdk,
        proof_builder=ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver()),
    )


@pytest.mark.parametrize("sign_check", ["1-3", "bytes=1-3"])
@pytest.mark.parametrize("reuse", [None, True])
async def test_normal_sdk_builds_init_form_and_retries_inclusive_701_sign_check(sign_check, reuse):
    success = {"status": 2, "fileid": "target-fid"}
    if reuse is not None:
        success["reuse"] = reuse
    sdk = FakeSdk([{"status": 7, "statuscode": 701, "sign_key": "challenge", "sign_check": sign_check}, success])
    reader = Reader()

    result = await strategy(sdk).rapid_upload(request(), reader)

    assert result.success is True
    assert result.target_file_id == "target-fid"
    assert result.reuse is True
    assert sdk.calls[0] == {
        "filename": "a.mkv",
        "filesize": "6",
        "fileid": "A" * 40,
        "preid": "b" * 40,
        "target": "U_1_100",
        "sign_key": "",
        "sign_val": "",
    }
    assert sdk.calls[1] == {**sdk.calls[0], "sign_key": "challenge", "sign_val": hashlib.sha1(b"bcd").hexdigest().upper()}
    assert reader.reads == [(1, 3)]


@pytest.mark.parametrize("file_id", [None, "", True, False, 0, "0"])
async def test_normal_success_requires_a_real_target_file_id(file_id):
    sdk = FakeSdk([{"status": "2", "reuse": True, "file_id": file_id}])

    result = await strategy(sdk).rapid_upload(request(), None)

    assert result.success is False
    assert result.target_file_id is None
    assert result.error_code == "TARGET_RAPID_MISSING_TARGET_FILE_ID"
    assert len(sdk.calls) == 1


@pytest.mark.parametrize("status", [True, False, "ok", None, [], {}])
async def test_normal_ambiguous_status_is_upstream_failure_not_upload_miss(status):
    sdk = FakeSdk([{"status": status, "file_id": "target-fid"}])

    result = await strategy(sdk).rapid_upload(request(), Reader())

    assert result.success is False
    assert result.reuse is False
    assert result.error_code == "TARGET_RAPID_UPSTREAM_FAILED"


@pytest.mark.parametrize("failure", [{"state": False}, {"success": False}, {"errno": 99}, {"_http_status": 502}, {"statuscode": 701}])
async def test_normal_rejection_takes_precedence_over_success_and_reuse(failure):
    sdk = FakeSdk([{"status": 2, "reuse": True, "fileid": "target-fid", **failure}])

    result = await strategy(sdk).rapid_upload(request(), Reader())

    assert result.success is False
    assert result.reuse is False
    assert result.target_file_id is None
    assert result.error_code == "TARGET_RAPID_UPSTREAM_FAILED"


async def test_normal_sign_check_requires_source_range():
    sdk = FakeSdk([{"status": 7, "statuscode": 701, "sign_key": "challenge", "sign_check": "1-3"}])

    result = await strategy(sdk).rapid_upload(request(), None)

    assert result.error_code == "TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE"
    assert len(sdk.calls) == 1


async def test_normal_cookie_stays_out_of_sdk_form_and_error():
    sdk = FakeSdk([{"status": 0, "debug": "UID=secret"}])

    result = await strategy(sdk).rapid_upload(request(), None)

    assert result.error_code == "TARGET_RAPID_UPSTREAM_FAILED"
    assert "UID=secret" not in repr(sdk.calls)
    assert "secret" not in str(result.error_message)


class NoAccess:
    def __getattr__(self, name):
        pytest.fail(f"retired 115 Open used a transport, token provider, or proof: {name}")


@pytest.mark.parametrize(
    "credentials",
    [
        {"access_token": "access-secret", "refresh_token": "refresh-secret"},
        {"access_token": ""},
        pytest.param({"token_provider": NoAccess()}, id="token-provider"),
    ],
)
@pytest.mark.parametrize("reader", [None, pytest.param(NoAccess(), id="unreadable-range")])
async def test_open_target_is_retired_before_http_token_refresh_or_range_read(credentials, reader):
    target = Pan115OpenRapidStrategy(**credentials, http_client=NoAccess(), proof_builder=NoAccess())

    with pytest.raises(NetdiskRapidError) as error:
        await target.rapid_upload(request(), reader)

    assert error.value.code == "TARGET_TYPE_RETIRED"
    assert "115 Cookie" in error.value.message
    assert "access-secret" not in str(error.value)
    assert "refresh-secret" not in str(error.value)
