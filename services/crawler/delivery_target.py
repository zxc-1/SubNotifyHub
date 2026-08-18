from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping

from core.bool_flags import parse_bool_flag


class DeliveryTargetError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class DeliveryTarget:
    provider: Literal["115", "cd2"]
    directory_cid: int | None = None
    save_path: str | None = None

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any], *, cfg: Any) -> "DeliveryTarget":
        raw_provider = str(payload.get("provider") or payload.get("deliver_to") or "").strip().lower()
        if raw_provider not in {"115", "cd2"}:
            raise DeliveryTargetError("INVALID_DELIVERY_TARGET", "unknown_delivery_target")

        enabled = parse_bool_flag(getattr(cfg, f"deliver_{raw_provider}_enabled", False), default=False)
        if not enabled:
            raise DeliveryTargetError("DELIVER_TARGET_DISABLED", f"{raw_provider}_disabled")

        if raw_provider == "115":
            raw_cid = payload.get("directory_cid")
            if raw_cid in (None, ""):
                return cls(provider="115", directory_cid=None, save_path=None)
            try:
                cid = int(str(raw_cid).strip())
            except (TypeError, ValueError) as exc:
                raise DeliveryTargetError("INVALID_DIRECTORY_CID", "directory_cid_must_be_non_negative") from exc
            if cid < 0:
                raise DeliveryTargetError("INVALID_DIRECTORY_CID", "directory_cid_must_be_non_negative")
            return cls(provider="115", directory_cid=cid, save_path=None)

        save_path = str(payload.get("save_path") or "").strip()
        if not save_path:
            raise DeliveryTargetError("SAVE_PATH_REQUIRED", "cd2_save_path_required")
        return cls(provider="cd2", directory_cid=None, save_path=save_path)

    @property
    def target_key(self) -> str:
        if self.provider == "115":
            if self.directory_cid is None:
                return "115:default"
            return f"115:cid:{self.directory_cid}"
        return f"cd2:path:{self.save_path or ''}"

    def to_payload(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "directory_cid": self.directory_cid,
            "save_path": self.save_path,
        }
