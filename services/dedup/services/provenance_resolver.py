"""Resolve immutable media provenance facts for clean planning."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from services.dedup.models.media import MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services.strm_resolver import _playback_identity


def _is_numeric_id(value: object) -> bool:
    return str(value or "").strip().isdecimal()


def _source_for(file: MediaFile) -> Literal["115", "emby", "local", "unknown"]:
    source = str(getattr(file, "data_source", "") or "").strip().lower()
    if source == "115":
        return "115"
    if source == "emby":
        return "emby"
    if source == "local":
        return "local"
    return "unknown"


def _emby_id(file: MediaFile) -> str | None:
    file_id = str(file.file_id or "")
    if file_id.startswith("emby:"):
        return file_id.split(":", 1)[1] or None
    return file_id if _source_for(file) == "emby" else None


def _strm_path_for(file: MediaFile) -> str | None:
    raw = str(getattr(file, "path", "") or "").strip()
    if not raw:
        return None
    try:
        path = Path(raw)
    except TypeError:
        return None
    if path.suffix.lower() != ".strm":
        return None
    return str(path.resolve())


def _classify_owner(
    *,
    ownership_hint: str,
    verified_account_identity: str | None,
    account_identity: str,
    cloud115_file_id: str | None,
) -> Literal["owned", "shared_reference", "unresolved"]:
    if ownership_hint == "shared_reference":
        return "shared_reference"
    if (
        ownership_hint == "owned"
        and bool(str(cloud115_file_id or "").strip())
        and bool(str(account_identity or "").strip())
        and verified_account_identity == account_identity
    ):
        return "owned"
    return "unresolved"


class ProvenanceResolver:
    """Resolve source/ownership facts without using fuzzy matching as ownership proof."""

    def __init__(self, *, catalog: Any, account_identity: str = "") -> None:
        self._catalog = catalog
        self._account_identity = account_identity

    async def resolve(self, file: MediaFile, *, task_id: str | None = None) -> MediaProvenance:
        del task_id
        if file.data_source == "115" and _is_numeric_id(file.file_id):
            return MediaProvenance(
                data_source="115",
                strm_path=None,
                playback_identity=None,
                cloud115_file_id=str(file.file_id),
                cloud115_parent_cid=file.parent_id,
                emby_item_id=None,
                ownership="owned",
            )

        strm_path = _strm_path_for(file)
        row = await self._catalog.get_by_path(strm_path) if strm_path else None
        if row is None:
            return MediaProvenance(
                data_source=_source_for(file),
                strm_path=strm_path,
                playback_identity=None,
                cloud115_file_id=None,
                cloud115_parent_cid=None,
                emby_item_id=_emby_id(file),
                ownership="unresolved" if strm_path else "not_applicable",
            )

        target_url = str(getattr(row, "target_url", "") or "")
        identity = str(getattr(row, "playback_identity", "") or "") or _playback_identity(target_url) or None
        cloud115_file_id = getattr(row, "cloud115_file_id", None)
        owner = _classify_owner(
            ownership_hint=str(getattr(row, "ownership_hint", "") or ""),
            verified_account_identity=getattr(row, "verified_account_identity", None),
            account_identity=self._account_identity,
            cloud115_file_id=cloud115_file_id,
        )
        if owner != "owned" or not cloud115_file_id:
            return MediaProvenance(
                data_source=_source_for(file),
                strm_path=str(getattr(row, "strm_path", "") or strm_path),
                playback_identity=identity,
                cloud115_file_id=None,
                cloud115_parent_cid=None,
                emby_item_id=_emby_id(file),
                ownership=owner,
            )
        return MediaProvenance(
            data_source=_source_for(file),
            strm_path=str(getattr(row, "strm_path", "") or strm_path),
            playback_identity=identity,
            cloud115_file_id=str(cloud115_file_id),
            cloud115_parent_cid=getattr(row, "cloud115_parent_cid", None),
            emby_item_id=_emby_id(file),
            ownership="owned",
        )
