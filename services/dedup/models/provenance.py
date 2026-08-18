"""Media provenance facts used by provenance-aware clean planning."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

DataSource = Literal["115", "emby", "local", "unknown"]
Ownership = Literal["owned", "shared_reference", "unresolved", "not_applicable"]


@dataclass(frozen=True, slots=True)
class MediaProvenance:
    """Immutable source/ownership facts for a media file."""

    data_source: DataSource
    strm_path: str | None
    playback_identity: str | None
    cloud115_file_id: str | None
    cloud115_parent_cid: int | None
    emby_item_id: str | None
    ownership: Ownership
    verified_account_identity: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "MediaProvenance | None":
        if data is None:
            return None
        return cls(
            data_source=str(data.get("data_source") or "unknown"),  # type: ignore[arg-type]
            strm_path=data.get("strm_path"),
            playback_identity=data.get("playback_identity"),
            cloud115_file_id=data.get("cloud115_file_id"),
            cloud115_parent_cid=data.get("cloud115_parent_cid"),
            emby_item_id=data.get("emby_item_id"),
            ownership=str(data.get("ownership") or "unresolved"),  # type: ignore[arg-type]
            verified_account_identity=data.get("verified_account_identity"),
        )
