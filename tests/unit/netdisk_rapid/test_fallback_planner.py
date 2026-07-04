from services.netdisk_rapid.fallback_planner import FallbackPlanner
from services.netdisk_rapid.models import HashBundle, RapidUploadResult, SourceCapability, SourceObject


def source(provider="115_share", can_direct_receive=True, can_get_download_link=True):
    return SourceObject(
        provider=provider,
        identity="src-1",
        path="/a.mkv",
        name="a.mkv",
        size=1,
        is_dir=False,
        hashes=HashBundle(sha1="A" * 40),
        capability=SourceCapability(can_direct_receive=can_direct_receive, can_get_download_link=can_get_download_link),
    )


def test_planner_tries_same_provider_receive_after_rapid_miss_for_115_share():
    actions = FallbackPlanner().plan(
        source=source(),
        target_type="115_normal",
        rapid_result=RapidUploadResult(False, None, 0, False, "TARGET_RAPID_MISS", "miss"),
        allow_upload_fallback=False,
    )

    assert [a.name for a in actions] == ["same_provider_receive", "direct_link_only", "reject"]


def test_planner_does_not_mark_direct_link_as_transfer_success():
    actions = FallbackPlanner().plan(
        source=source(can_direct_receive=False, can_get_download_link=True),
        target_type="115_normal",
        rapid_result=RapidUploadResult(False, None, 0, False, "TARGET_RAPID_MISS", "miss"),
        allow_upload_fallback=False,
    )

    assert [a.name for a in actions] == ["direct_link_only", "reject"]
    assert actions[0].terminal_success is False


def test_planner_rejects_transient_upstream_failure_without_any_fallback():
    # 瞬时上游错误(5xx)绝不放行 upload/receive/direct_link fallback：只 reject 以便重试，
    # 避免把可重试的临时失败当成确定性未命中而误触发全量上传。
    actions = FallbackPlanner().plan(
        source=source(can_direct_receive=True, can_get_download_link=True),
        target_type="115_normal",
        rapid_result=RapidUploadResult(False, None, 502, False, "TARGET_RAPID_UPSTREAM_FAILED", "upstream"),
        allow_upload_fallback=True,
    )

    assert [a.name for a in actions] == ["reject"]
