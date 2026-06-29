from __future__ import annotations

from dataclasses import dataclass

from services.netdisk_rapid.models import HashBundle


@dataclass(frozen=True)
class TargetCapability:
    target_type: str
    accepted_hashes: frozenset[str]
    proof_required: bool = False
    metadata_copy: bool = False
    direct_link_only: bool = False


class TargetCapabilityRegistry:
    def __init__(self, capabilities: dict[str, TargetCapability]) -> None:
        self._capabilities = dict(capabilities)

    @classmethod
    def default(cls) -> TargetCapabilityRegistry:
        return cls(
            {
                "115_normal": TargetCapability("115_normal", frozenset({"sha1"}), proof_required=True),
                "115_open": TargetCapability("115_open", frozenset({"sha1"}), proof_required=True),
                "123": TargetCapability("123", frozenset({"md5", "sha1"})),
                "guangya": TargetCapability("guangya", frozenset({"md5", "gcid"})),
                "cd2_copy": TargetCapability("cd2_copy", frozenset(), metadata_copy=True),
                "direct_link": TargetCapability("direct_link", frozenset(), direct_link_only=True),
            }
        )

    def get(self, target_type: str) -> TargetCapability:
        return self._capabilities.get(str(target_type), TargetCapability(str(target_type), frozenset()))

    def requires_hashes(self, target_type: str) -> frozenset[str]:
        return self.get(target_type).accepted_hashes

    def can_use(self, hashes: HashBundle, target_type: str) -> bool:
        capability = self.get(target_type)
        if capability.metadata_copy or capability.direct_link_only:
            return True
        available = set()
        if hashes.sha1:
            available.add("sha1")
        if hashes.md5:
            available.add("md5")
        if hashes.gcid or hashes.provider_hash.get("gcid"):
            available.add("gcid")
        return bool(available & set(capability.accepted_hashes))
