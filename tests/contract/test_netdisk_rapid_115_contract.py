from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidUploadRequest
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class FakeSdk:
    def __init__(self, responses):
        self.responses = list(responses)
        self.forms = []

    def upload_init(self, form, *, async_):
        assert async_ is True
        self.forms.append(dict(form))
        assert "UID=secret" not in repr(form)
        assert "Cookie" not in form
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def request():
    return RapidUploadRequest("a.mkv", 6, "a" * 40, "b" * 40, "0", "source-1")


def strategy(sdk):
    return Pan115NormalRapidStrategy(
        cookie="UID=secret",
        sdk_client=sdk,
        proof_builder=ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver()),
    )


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        ({"state": False, "errno": 401}, "TARGET_AUTH_FAILED"),
        ({"_http_status": 403}, "TARGET_AUTH_FAILED"),
        ({"status": 429}, "TARGET_RATE_LIMITED"),
        ({"statuscode": "429"}, "TARGET_RATE_LIMITED"),
        ({"_http_status": 502}, "TARGET_RAPID_UPSTREAM_FAILED"),
        ({"errno": 99}, "TARGET_RAPID_UPSTREAM_FAILED"),
    ],
)
async def test_normal_stable_error_priority_overrides_nominal_rapid_success(failure, code):
    sdk = FakeSdk([{"status": 2, "reuse": True, "file_id": "target-fid", "error": "UID=secret", **failure}])

    result = await strategy(sdk).rapid_upload(request(), None)

    assert result.success is False
    assert result.reuse is False
    assert result.target_file_id is None
    assert result.error_code == code
    assert "secret" not in str(result.error_message)
    assert len(sdk.forms) == 1


@pytest.mark.parametrize("payload", [None, [], "invalid", {"status": True}, {"status": "ok"}, {"state": False}, {"status": 7}])
async def test_normal_invalid_sdk_response_is_upstream_failure(payload):
    result = await strategy(FakeSdk([payload])).rapid_upload(request(), None)

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_UPSTREAM_FAILED"


@pytest.mark.parametrize("status", [2, "2"])
async def test_normal_sdk_receipt_requires_file_id_for_success(status):
    sdk = FakeSdk([{"status": status, "file_id": "target-fid"}])

    result = await strategy(sdk).rapid_upload(request(), None)

    assert result.success is True
    assert result.target_file_id == "target-fid"
    assert result.status_code == 2


@pytest.mark.parametrize("payload", [{"status": 2}, {"status": "2", "file_id": True}])
async def test_normal_sdk_receipt_without_real_file_id_fails(payload):
    result = await strategy(FakeSdk([payload])).rapid_upload(request(), None)

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISSING_TARGET_FILE_ID"


async def test_normal_legitimate_status_one_remains_rapid_miss():
    result = await strategy(FakeSdk([{"status": 1, "statuscode": 0}])).rapid_upload(request(), None)

    assert result.success is False
    assert result.error_code == "TARGET_RAPID_MISS"


class NoAccess:
    def __getattr__(self, name):
        pytest.fail(f"retired Open target touched external dependency: {name}")


@pytest.mark.parametrize(
    "credentials",
    [
        {"access_token": "access-secret", "refresh_token": "refresh-secret"},
        {"access_token": "access-secret"},
        {"token_provider": NoAccess()},
        {},
    ],
)
async def test_open_target_contract_rejects_all_credential_modes_without_side_effects(credentials):
    target = Pan115OpenRapidStrategy(**credentials, http_client=NoAccess(), proof_builder=NoAccess())

    with pytest.raises(NetdiskRapidError) as error:
        await target.rapid_upload(request(), NoAccess())

    assert error.value.code == "TARGET_TYPE_RETIRED"
    assert "access-secret" not in str(error.value)
    assert "refresh-secret" not in str(error.value)
