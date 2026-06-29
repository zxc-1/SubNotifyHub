from __future__ import annotations

from dataclasses import dataclass

from services.netdisk_rapid.models import RapidUploadResult, SourceObject


@dataclass(frozen=True)
class FallbackAction:
    name: str
    terminal_success: bool = False


class FallbackPlanner:
    def plan(
        self,
        *,
        source: SourceObject,
        target_type: str,
        rapid_result: RapidUploadResult,
        allow_upload_fallback: bool,
    ) -> tuple[FallbackAction, ...]:
        if rapid_result.success:
            return ()
        actions: list[FallbackAction] = []
        if rapid_result.error_code == "TARGET_RAPID_MISS":
            if target_type == "115_normal" and source.provider in {"115_share", "115"} and source.capability.can_direct_receive:
                actions.append(FallbackAction("same_provider_receive", terminal_success=True))
            if source.capability.can_get_download_link:
                actions.append(FallbackAction("direct_link_only", terminal_success=False))
            if allow_upload_fallback:
                actions.append(FallbackAction("upload_fallback", terminal_success=True))
        actions.append(FallbackAction("reject", terminal_success=False))
        return tuple(actions)
