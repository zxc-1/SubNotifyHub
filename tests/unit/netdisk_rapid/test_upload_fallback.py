import pytest

from services.netdisk_rapid.models import RapidUploadResult
from services.netdisk_rapid.upload_fallback import DisabledUploadFallback, UploadFallbackPolicy

pytestmark = pytest.mark.asyncio


async def test_upload_fallback_policy_is_disabled_by_default():
    policy = UploadFallbackPolicy(enabled=False, max_bytes=1024)

    assert policy.can_upload(100) is False


async def test_upload_fallback_policy_respects_size_limit_when_enabled():
    policy = UploadFallbackPolicy(enabled=True, max_bytes=1024)

    assert policy.can_upload(1024) is True
    assert policy.can_upload(1025) is False


async def test_upload_fallback_policy_rejects_boolean_size():
    policy = UploadFallbackPolicy(enabled=True, max_bytes=1024)

    assert policy.can_upload(False) is False
    assert policy.can_upload(True) is False


async def test_upload_fallback_policy_rejects_noninteger_size():
    policy = UploadFallbackPolicy(enabled=True, max_bytes=1024)

    assert policy.can_upload("1") is False


async def test_disabled_uploader_returns_stable_error():
    result = await DisabledUploadFallback().upload("source-1", None, "0")

    assert result == RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_DISABLED", "rapid_then_upload is disabled")
