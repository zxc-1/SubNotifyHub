import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import ShareInput
from services.netdisk_rapid.provider_detector import ShareProviderDetector


def test_rejects_115_share_url():
    with pytest.raises(NetdiskRapidError) as exc:
        ShareProviderDetector().detect(ShareInput("https://115.com/s/swn123?password=abcd", "abcd"))

    assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"


def test_detects_quark_share_url():
    detected = ShareProviderDetector().detect(ShareInput("https://pan.quark.cn/s/abcDEF", None))

    assert detected.provider == "quark_share"
    assert detected.share_id == "abcDEF"


@pytest.mark.parametrize(
    ("url", "provider", "share_id", "password"),
    [
        ("https://pan.baidu.com/s/1AbCd?pwd=9527", "baidu_share", "1AbCd", "9527"),
        ("https://cloud.189.cn/t/share?code=CODE123&access_code=7788", "189_share", "CODE123", "7788"),
        ("https://cloud.189.cn/t/7n2myiVrIri2", "189_share", "7n2myiVrIri2", None),
        ("https://pan.xunlei.com/s/XL_123?password=abcd", "thunder_share", "XL_123", "abcd"),
        ("https://www.guangyapan.com/s/abc_DEF-123?pwd=gy88", "guangya_share", "abc_DEF-123", "gy88"),
    ],
)
def test_detects_powerlist_share_urls(url: str, provider: str, share_id: str, password: str | None) -> None:
    detected = ShareProviderDetector().detect(ShareInput(url, None))

    assert (detected.provider, detected.share_id, detected.password) == (provider, share_id, password)


def test_explicit_password_overrides_password_from_query() -> None:
    detected = ShareProviderDetector().detect(ShareInput("https://pan.baidu.com/s/1AbCd?pwd=query", "explicit"))

    assert detected.password == "explicit"


@pytest.mark.parametrize(
    "url",
    [
        "https://pan.baidu.com/not-share/1AbCd",
        "https://cloud.189.cn/t/",
        "https://pan.xunlei.com/not-share/XL_123",
        "https://www.guangyapan.com/s/",
    ],
)
def test_rejects_malformed_powerlist_share_urls(url: str) -> None:
    with pytest.raises(NetdiskRapidError) as exc:
        ShareProviderDetector().detect(ShareInput(url, None))

    assert exc.value.code == "SOURCE_SHARE_PARSE_FAILED"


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


@pytest.mark.parametrize("host", ["alipan.com", "www.alipan.com", "aliyundrive.com", "www.aliyundrive.com"])
def test_aliyun_folder_link_separates_share_identity_from_directory(host):
    detected = ShareProviderDetector().detect(ShareInput(f"https://{host}/s/StableShare/folder/folder-01?pwd=only-test"))

    assert (detected.provider, detected.share_id, detected.root_entry_ref, detected.password) == ("aliyun_share", "StableShare", "folder-01", "only-test")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.alipan.com/s/StableShare/folder",
        "https://www.alipan.com/s/StableShare/folder/root",
        "https://www.alipan.com/s/StableShare/folder/0",
        "https://www.alipan.com/s/StableShare/folder/%2e%2e",
        "https://www.alipan.com/s/StableShare/folder/known/file/extra",
        "https://www.alipan.com/s/StableShare/file/file-01",
        "https://www.alipan.com/s/StableShare//folder/folder-01",
        "https://www.alipan.com/s/StableShare;unsafe",
        "https://www.alipan.com.evil.test/s/StableShare/folder/folder-01",
        "https://user@www.alipan.com/s/StableShare/folder/folder-01",
    ],
)
def test_aliyun_folder_rejects_ambiguous_or_off_origin_urls_even_with_hint(url):
    with pytest.raises(NetdiskRapidError, match="share"):
        ShareProviderDetector().detect(ShareInput(url, provider_hint="aliyun_share"))


def test_rejects_malformed_url():
    with pytest.raises(NetdiskRapidError) as exc:
        ShareProviderDetector().detect(ShareInput("not a url", None))

    assert exc.value.code == "SOURCE_SHARE_PARSE_FAILED"


def test_rejects_115_share_url_with_explicit_port():
    with pytest.raises(NetdiskRapidError) as exc:
        ShareProviderDetector().detect(ShareInput("https://115.com:443/s/swn123?password=abcd", "abcd"))

    assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"
