"""Fail-closed rollout switches shared by remediation paths.

The module deliberately reads environment and the optional override file on
every call.  Workers and HTTP requests therefore observe an atomic rollback
without relying on process restarts or mutable global state.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, cast

from core.env_utils import env_bool, env_int, env_str

IndexMode = Literal["legacy", "shadow", "indexed"]
CleanMode = Literal["disabled", "preview", "canary", "enabled"]
DeliveryMode = Literal["disabled", "legacy", "dual", "v2"]


def _choice(value: object, allowed: set[str], fallback: str) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if normalized in allowed else fallback


def _env_choice(name: str, default: str, allowed: set[str], fallback: str) -> str:
    return _choice(env_str(name, default), allowed, fallback)


@dataclass(frozen=True, slots=True)
class RemediationRollout:
    release_id: str
    dedup_index_mode: IndexMode
    dedup_clean_mode: CleanMode
    dedup_clean_canary_percent: int
    crawler_delivery_mode: DeliveryMode
    crawler_explicit_enabled: bool

    @classmethod
    def from_env(cls) -> "RemediationRollout":
        return cls(
            release_id=env_str("REMEDIATION_RELEASE_ID", "dev") or "dev",
            dedup_index_mode=cast(
                IndexMode,
                _env_choice("DEDUP_INDEX_MODE", "shadow", {"legacy", "shadow", "indexed"}, "shadow"),
            ),
            dedup_clean_mode=cast(
                CleanMode,
                _env_choice("DEDUP_CLEAN_MODE", "disabled", {"disabled", "preview", "canary", "enabled"}, "disabled"),
            ),
            dedup_clean_canary_percent=max(0, min(100, env_int("DEDUP_CLEAN_CANARY_PERCENT", 0))),
            crawler_delivery_mode=cast(
                DeliveryMode,
                _env_choice("CRAWLER_DELIVERY_MODE", "disabled", {"disabled", "legacy", "dual", "v2"}, "disabled"),
            ),
            crawler_explicit_enabled=env_bool("CRAWLER_EXPLICIT_CANDIDATE_ENABLED", False),
        )

    def with_override_file(self, path: str) -> "RemediationRollout":
        """Apply a rollback override, never an enable override.

        Invalid or unreadable override content is treated as an empty override
        and therefore selects the conservative fallback for each controlled
        path.  This is intentional: a broken rollback file must stop writes.
        """

        if not str(path or "").strip():
            return self
        try:
            raw_value = json.loads(Path(path).read_text(encoding="utf-8"))
            raw = raw_value if isinstance(raw_value, dict) else {}
        except (OSError, ValueError, TypeError):
            raw = {}
        return replace(
            self,
            dedup_index_mode=cast(IndexMode, _choice(raw.get("dedup_index_mode"), {"legacy", "shadow"}, "shadow")),
            dedup_clean_mode=cast(CleanMode, _choice(raw.get("dedup_clean_mode"), {"disabled", "preview"}, "disabled")),
            crawler_delivery_mode=cast(DeliveryMode, _choice(raw.get("crawler_delivery_mode"), {"disabled", "legacy", "dual"}, "disabled")),
            # An override can never turn explicit candidate writes back on.
            crawler_explicit_enabled=False,
        )

    def clean_canary_allows(self, *, plan_id: str, ownership: str) -> bool:
        if ownership != "owned" or self.dedup_clean_mode == "disabled":
            return False
        if self.dedup_clean_mode == "preview":
            return False
        if self.dedup_clean_mode == "enabled":
            return True
        digest = hashlib.sha256(f"{self.release_id}:{plan_id}".encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:2], "big") % 100
        return bucket < self.dedup_clean_canary_percent


def get_rollout() -> RemediationRollout:
    flags = RemediationRollout.from_env()
    return flags.with_override_file(env_str("REMEDIATION_OVERRIDE_FILE", ""))
