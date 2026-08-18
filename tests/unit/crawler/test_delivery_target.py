from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.crawler.delivery_target import DeliveryTarget, DeliveryTargetError


def _cfg(*, d115: bool | str = True, cd2: bool | str = True) -> SimpleNamespace:
    return SimpleNamespace(
        deliver_115_enabled=d115,
        deliver_cd2_enabled=cd2,
    )


def test_115_without_directory_is_a_valid_default_target() -> None:
    target = DeliveryTarget.from_payload(
        {"provider": "115", "directory_cid": None},
        cfg=_cfg(),
    )

    assert target == DeliveryTarget(provider="115", directory_cid=None, save_path=None)
    assert target.target_key == "115:default"
    assert target.to_payload() == {"provider": "115", "directory_cid": None, "save_path": None}


def test_115_explicit_directory_cid_builds_stable_target_key() -> None:
    target = DeliveryTarget.from_payload(
        {"provider": "115", "directory_cid": "42"},
        cfg=_cfg(),
    )

    assert target == DeliveryTarget(provider="115", directory_cid=42, save_path=None)
    assert target.target_key == "115:cid:42"


@pytest.mark.parametrize("raw_cid", ["abc", "-1"])
def test_115_rejects_invalid_directory_cid(raw_cid: str) -> None:
    with pytest.raises(DeliveryTargetError) as exc_info:
        DeliveryTarget.from_payload({"provider": "115", "directory_cid": raw_cid}, cfg=_cfg())

    assert exc_info.value.code == "INVALID_DIRECTORY_CID"
    assert exc_info.value.message == "directory_cid_must_be_non_negative"


def test_explicit_provider_disabled_never_falls_back() -> None:
    with pytest.raises(DeliveryTargetError) as exc_info:
        DeliveryTarget.from_payload({"provider": "115"}, cfg=_cfg(d115="false", cd2=True))

    assert exc_info.value.code == "DELIVER_TARGET_DISABLED"
    assert exc_info.value.message == "115_disabled"


def test_cd2_requires_payload_path_even_when_provider_is_enabled() -> None:
    with pytest.raises(DeliveryTargetError) as exc_info:
        DeliveryTarget.from_payload({"provider": "cd2", "save_path": ""}, cfg=_cfg(cd2=True))

    assert exc_info.value.code == "SAVE_PATH_REQUIRED"
    assert exc_info.value.message == "cd2_save_path_required"


def test_cd2_target_key_uses_frozen_payload_path() -> None:
    target = DeliveryTarget.from_payload({"provider": "cd2", "save_path": " /downloads "}, cfg=_cfg())

    assert target == DeliveryTarget(provider="cd2", directory_cid=None, save_path="/downloads")
    assert target.target_key == "cd2:path:/downloads"
