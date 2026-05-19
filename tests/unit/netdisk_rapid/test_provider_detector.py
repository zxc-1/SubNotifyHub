import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import ShareInput
from services.netdisk_rapid.provider_detector import ShareProviderDetector


def test_detects_115_share_url():
    detected = ShareProviderDetector().detect(ShareInput("https://115.com/s/swn123?password=abcd", "abcd"))

    assert detected.provider == "115_share"
    assert detected.share_id == "swn123"
    assert detected.password == "abcd"
    assert detected.confidence == "high"


def test_detects_quark_share_url():
    detected = ShareProviderDetector().detect(ShareInput("https://pan.quark.cn/s/abcDEF", None))

    assert detected.provider == "quark_share"
    assert detected.share_id == "abcDEF"


def test_provider_hint_overrides_with_medium_confidence():
    detected = ShareProviderDetector().detect(ShareInput("https://example.invalid/s/abc", None, provider_hint="baidu_share"))

    assert detected.provider == "baidu_share"
    assert detected.share_id == "abc"
    assert detected.confidence == "medium"


def test_rejects_malformed_url():
    with pytest.raises(NetdiskRapidError) as exc:
        ShareProviderDetector().detect(ShareInput("not a url", None))

    assert exc.value.code == "SOURCE_SHARE_PARSE_FAILED"
