from services.netdisk_rapid.models import HashBundle
from services.netdisk_rapid.target_capabilities import TargetCapabilityRegistry


def test_115_targets_require_sha1():
    registry = TargetCapabilityRegistry.default()

    assert registry.can_use(HashBundle(sha1="A" * 40), "115_normal") is True
    assert registry.can_use(HashBundle(md5="b" * 32), "115_normal") is False
    assert registry.can_use(HashBundle(gcid="GCID"), "115_normal") is False


def test_guangya_target_accepts_md5_or_gcid():
    registry = TargetCapabilityRegistry.default()

    assert registry.can_use(HashBundle(md5="b" * 32), "guangya") is True
    assert registry.can_use(HashBundle(gcid="GCID"), "guangya") is True
    assert registry.can_use(HashBundle(), "guangya") is False


def test_123_target_accepts_md5_or_sha1():
    registry = TargetCapabilityRegistry.default()

    assert registry.can_use(HashBundle(md5="b" * 32), "123") is True
    assert registry.can_use(HashBundle(sha1="A" * 40), "123") is True
