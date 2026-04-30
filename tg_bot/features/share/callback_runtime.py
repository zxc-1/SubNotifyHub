from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

StageHandling = Literal["degraded_continue", "user_visible_fail", "hard_fail"]


@dataclass(frozen=True, slots=True)
class StagePolicy:
    name: str
    stage: str
    handling: StageHandling
    user_visible: bool
    notes: str


_STAGE_POLICIES: dict[str, StagePolicy] = {
    "share115_cookie_missing": StagePolicy(
        name="share115_cookie_missing",
        stage="share115_scan",
        handling="degraded_continue",
        user_visible=False,
        notes="缺少 115 Cookie 时跳过签名校验，继续订阅流程。",
    ),
    "share115_signature_mismatch": StagePolicy(
        name="share115_signature_mismatch",
        stage="share115_sig_check",
        handling="user_visible_fail",
        user_visible=True,
        notes="分享内容签名变化时停止提交，并提示用户重新识别。",
    ),
    "tmdb_detail_timeout": StagePolicy(
        name="tmdb_detail_timeout",
        stage="tmdb_detail",
        handling="degraded_continue",
        user_visible=False,
        notes="TMDB 详情补全超时只影响学习缓存质量，不阻断订阅。",
    ),
    "persist_share_mapping_failed": StagePolicy(
        name="persist_share_mapping_failed",
        stage="persist_mapping",
        handling="hard_fail",
        user_visible=True,
        notes="share->TMDB 强绑定写入失败会影响后续识别一致性，必须终止。",
    ),
    "persist_title_mapping_failed": StagePolicy(
        name="persist_title_mapping_failed",
        stage="persist_mapping",
        handling="degraded_continue",
        user_visible=False,
        notes="标题学习缓存失败只影响下次自动识别，当前订阅继续。",
    ),
    "persist_series_mapping_failed": StagePolicy(
        name="persist_series_mapping_failed",
        stage="persist_mapping",
        handling="degraded_continue",
        user_visible=False,
        notes="剧集学习缓存失败只影响下次自动识别，当前订阅继续。",
    ),
}


def stage_policy(name: str) -> StagePolicy:
    return _STAGE_POLICIES[str(name)]


def stage_policy_log_fields(name: str) -> dict[str, str | bool]:
    policy = stage_policy(name)
    return {
        "stage": policy.stage,
        "stage_policy": policy.name,
        "handling_semantics": policy.handling,
        "user_visible": policy.user_visible,
    }


__all__ = ["StagePolicy", "stage_policy", "stage_policy_log_fields"]
