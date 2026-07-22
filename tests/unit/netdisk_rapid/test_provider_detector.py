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


def test_provider_hint_still_uses_provider_specific_share_id_parser():
    detected = ShareProviderDetector().detect(ShareInput("https://cloud.189.cn/t/share?code=CODE123", None, provider_hint="189_share"))

    assert detected.provider == "189_share"
    assert detected.share_id == "CODE123"
    assert detected.confidence == "medium"


def test_provider_hint_must_still_exist_in_fixed_registry() -> None:
    detector = ShareProviderDetector()
    share = ShareInput("https://pan.quark.cn/s/qid", None, "forged_provider")

    with pytest.raises(NetdiskRapidError) as exc:
        detector.detect(share)

    assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"


def test_detects_aliyun_share_url():
    detected = ShareProviderDetector().detect(ShareInput("https://www.alipan.com/s/aBc123XyZ", None))

    assert detected.provider == "aliyun_share"
    assert detected.share_id == "aBc123XyZ"
    assert detected.confidence == "high"


def test_detects_aliyun_share_url_with_password_query():
    detected = ShareProviderDetector().detect(ShareInput("https://www.alipan.com/s/aBc123XyZ?pwd=9527", "9527"))

    assert detected.provider == "aliyun_share"
    assert detected.share_id == "aBc123XyZ"
    assert detected.password == "9527"


def test_rejects_malformed_url():
    with pytest.raises(NetdiskRapidError) as exc:
        ShareProviderDetector().detect(ShareInput("not a url", None))

    assert exc.value.code == "SOURCE_SHARE_PARSE_FAILED"


def test_detects_supported_share_url_with_explicit_port():
    detected = ShareProviderDetector().detect(ShareInput("https://115.com:443/s/swn123?password=abcd", "abcd"))

    assert detected.provider == "115_share"
    assert detected.share_id == "swn123"
