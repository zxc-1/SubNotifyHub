"""Build and refresh the materialized STRM catalog."""

from __future__ import annotations

import asyncio
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from inspect import isawaitable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from core.time_utils import utc_now_iso_z
from ports.media_workflows.catalog import ArtifactCatalogPort

from ..models.index import StrmCatalogRow
from ..stores.strm_catalog_store import StrmCatalogStore
from .strm_resolver import (
    _default_roots,
    _find_poster,
    _iter_strm_paths,
    _loose_media_name_key,
    _media_name_key,
    _playback_identity,
    _read_strm_target,
    native_artifact_id,
)


class StrmCatalogBuilder:
    """Scan ``.strm`` roots once and persist a frozen catalog snapshot."""

    def __init__(
        self,
        *,
        catalog: Any | None = None,
        roots: Iterable[str | Path] | None = None,
        account_identity: str = "",
        ownership_facts: Callable[[str], Any] | None = None,
        clock: Callable[[], Any] | None = None,
        artifact_catalog: Callable[[], ArtifactCatalogPort | None] | None = None,
    ) -> None:
        self._catalog = catalog or StrmCatalogStore()
        self._roots = tuple(Path(root) for root in (_default_roots() if roots is None else roots))
        self._account_identity = str(account_identity or "").strip()
        self._ownership_facts = ownership_facts
        self._clock = clock
        self._artifact_catalog = artifact_catalog

    @property
    def roots(self) -> tuple[Path, ...]:
        return self._roots

    async def rebuild(self, *, connection: Any | None = None) -> list[StrmCatalogRow]:
        rows = await self._build_rows()
        await self._catalog.replace_snapshot(rows, connection=connection)
        return rows

    async def _build_rows(self) -> list[StrmCatalogRow]:
        indexed_at = _normalize_indexed_at(self._clock)
        base_rows = await asyncio.to_thread(_build_unowned_rows, self._roots, indexed_at)
        rows: list[StrmCatalogRow] = []
        for index, row in enumerate(base_rows, start=1):
            rows.append(await self._with_ownership(row))
            if index % 256 == 0:
                await asyncio.sleep(0)
        rows.sort(key=lambda row: row.strm_path)
        return rows

    async def _build_row(self, strm_path: Path, *, indexed_at: str) -> StrmCatalogRow | None:
        row = await asyncio.to_thread(_build_unowned_row, strm_path, indexed_at)
        return await self._with_ownership(row) if row is not None else None

    async def _with_ownership(self, row: StrmCatalogRow) -> StrmCatalogRow:
        if artifact := native_artifact_id(row.target_url):
            catalog = self._artifact_catalog() if self._artifact_catalog else None
            if catalog is None or not self._account_identity:
                return row
            entry = await catalog.resolve_artifact(artifact, absolute_path=row.strm_path)
            if entry is None or entry.is_dir or not entry.file_id.isdecimal() or not entry.parent_id.isdecimal():
                return row
            return replace(
                row,
                cloud115_file_id=entry.file_id,
                cloud115_parent_cid=int(entry.parent_id),
                ownership_hint="owned",
                verified_account_identity=self._account_identity,
            )
        ownership_hint, verified_account_identity, cloud115_file_id, cloud115_parent_cid = await _resolve_ownership(
            self._ownership_facts,
            row.target_url,
            account_identity=self._account_identity,
            cloud115_reference=row.cloud115_reference or "",
            cloud115_file_id=row.cloud115_file_id,
            cloud115_parent_cid=row.cloud115_parent_cid,
            ownership_candidates=_strm_cloud_path_candidates(row.strm_path, self._roots),
        )
        return replace(
            row,
            cloud115_file_id=cloud115_file_id,
            cloud115_parent_cid=cloud115_parent_cid,
            ownership_hint=ownership_hint,
            verified_account_identity=verified_account_identity,
        )


def _build_unowned_rows(roots: tuple[Path, ...], indexed_at: str) -> list[StrmCatalogRow]:
    rows: list[StrmCatalogRow] = []
    for strm_path in _iter_catalog_paths(roots):
        row = _build_unowned_row(strm_path, indexed_at)
        if row is not None:
            rows.append(row)
    return rows


def _build_unowned_row(strm_path: Path, indexed_at: str) -> StrmCatalogRow | None:
    try:
        resolved = strm_path.resolve()
        stat_result = resolved.stat()
    except OSError:
        return None

    target_url = _read_strm_target(resolved)
    if artifact := native_artifact_id(target_url):
        target_url = f"/media/play/{artifact}"
    query = _query_params(target_url)
    playback_identity = _playback_identity(target_url)
    cloud115_reference = _first_query_value(query, "fileId", "file_id")
    cloud115_parent_cid = _first_query_int(query, "parentCid", "parent_cid")

    return StrmCatalogRow(
        strm_path=str(resolved),
        target_url=target_url,
        playback_identity=playback_identity,
        cloud115_reference=cloud115_reference or None,
        cloud115_file_id=cloud115_reference if cloud115_reference.isdecimal() else None,
        cloud115_parent_cid=cloud115_parent_cid,
        ownership_hint="unresolved",
        verified_account_identity=None,
        media_key=_media_name_key(resolved.name.removesuffix(".strm")),
        loose_key=_loose_media_name_key(resolved.name.removesuffix(".strm")),
        poster_path=_find_poster(resolved),
        mtime_ns=stat_result.st_mtime_ns,
        size_bytes=stat_result.st_size,
        indexed_at=indexed_at,
    )


def _iter_catalog_paths(roots: tuple[Path, ...]) -> list[Path]:
    seen: set[str] = set()
    paths: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for path in _iter_strm_paths(root):
            try:
                resolved = path.resolve()
            except OSError:
                continue
            key = str(resolved)
            if key in seen:
                continue
            seen.add(key)
            paths.append(resolved)
    paths.sort(key=lambda path: str(path))
    return paths


def _query_params(target_url: str) -> dict[str, list[str]]:
    raw = str(target_url or "").strip()
    if not raw:
        return {}
    try:
        query = urlsplit(raw).query
    except ValueError:
        return {}
    try:
        return parse_qs(query, keep_blank_values=True)
    except ValueError:
        return {}


def _normalize_cloud_path(value: object) -> str:
    """Normalize a plain STRM/cloud path without treating remote URLs as owned paths."""

    raw = str(value or "").strip().replace("\\", "/")
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme or parsed.netloc:
        return ""
    decoded = unicodedata.normalize("NFC", unquote(parsed.path)).strip()
    segments = [segment for segment in decoded.split("/") if segment]
    if not segments or any(segment in {".", ".."} for segment in segments):
        return ""
    return "/".join(segments)


def _strm_cloud_path_candidates(strm_path: str, roots: tuple[Path, ...]) -> tuple[str, ...]:
    try:
        resolved = Path(strm_path).resolve()
    except OSError:
        return ()
    candidates: list[str] = []
    for root in roots:
        try:
            relative = resolved.relative_to(root.resolve())
        except (OSError, ValueError):
            continue
        raw = relative.as_posix()
        if raw.lower().endswith(".strm"):
            raw = raw[: -len(".strm")]
        candidate = _normalize_cloud_path(raw)
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    return tuple(candidates)


def _first_query_value(query: Mapping[str, list[str]], *keys: str) -> str:
    for key in keys:
        value = query.get(key, [""])
        if value:
            text = str(value[0] or "").strip()
            if text:
                return text
    return ""


def _first_query_int(query: Mapping[str, list[str]], *keys: str) -> int | None:
    raw = _first_query_value(query, *keys)
    if not raw:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


async def _resolve_ownership(
    ownership_facts: Callable[[str], Any] | None,
    target_url: str,
    *,
    account_identity: str,
    cloud115_reference: str,
    cloud115_file_id: str | None,
    cloud115_parent_cid: int | None,
    ownership_candidates: Iterable[str] = (),
) -> tuple[str, str | None, str | None, int | None]:
    # MediaHelp uses the authenticated file's pick code in ``fileId`` for
    # account-owned STRMs, while shared URLs commonly carry a numeric file id.
    # Either form is usable only when the authenticated scan explicitly saw it.
    reference = str(cloud115_reference or "").strip()
    canonical_file_id = str(cloud115_file_id or "").strip()
    if not canonical_file_id.isdecimal():
        canonical_file_id = reference if reference.isdecimal() else ""
    facts = await _call_ownership_facts(ownership_facts, target_url)
    if not isinstance(facts, Mapping):
        facts = await _ownership_facts_from_path_candidates(ownership_facts, ownership_candidates)
    if isinstance(facts, Mapping):
        verified = str(facts.get("verified_account_identity") or "").strip() or None
        explicit_hint = str(facts.get("ownership_hint") or facts.get("ownership") or "").strip().lower()
        fact_file_id = str(facts.get("cloud115_file_id") or "").strip()
        if fact_file_id.isdecimal():
            canonical_file_id = fact_file_id
        fact_parent_cid = _optional_nonnegative_int(facts.get("cloud115_parent_cid"))
        if fact_parent_cid is not None:
            cloud115_parent_cid = fact_parent_cid
        if verified and account_identity and verified == account_identity and canonical_file_id:
            return "owned", verified, canonical_file_id, cloud115_parent_cid
        if explicit_hint == "shared_reference":
            return "shared_reference", None, canonical_file_id or None, cloud115_parent_cid
        if explicit_hint == "owned":
            return "unresolved", None, canonical_file_id or None, cloud115_parent_cid

    if not reference:
        return "unresolved", None, None, None

    share_code = _share_code_from_target(target_url)
    if share_code and account_identity and share_code != account_identity:
        return "shared_reference", None, canonical_file_id or None, cloud115_parent_cid
    return "unresolved", None, canonical_file_id or None, cloud115_parent_cid


async def _ownership_facts_from_path_candidates(
    ownership_facts: Callable[[str], Any] | None,
    candidates: Iterable[str],
) -> Mapping[str, Any] | None:
    matched: Mapping[str, Any] | None = None
    matched_file_id = ""
    for candidate in candidates:
        facts = await _call_ownership_facts(ownership_facts, candidate)
        if not isinstance(facts, Mapping):
            continue
        file_id = str(facts.get("cloud115_file_id") or "").strip()
        if not file_id.isdecimal():
            continue
        if matched is not None and file_id != matched_file_id:
            return None
        matched = facts
        matched_file_id = file_id
    return matched


def _optional_nonnegative_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


async def _call_ownership_facts(
    ownership_facts: Callable[[str], Any] | None,
    target_url: str,
) -> Any:
    if ownership_facts is None:
        return None
    result = ownership_facts(target_url)
    if isawaitable(result):
        result = await result
    return result


def _share_code_from_target(target_url: str) -> str:
    raw = str(target_url or "").strip()
    if not raw:
        return ""
    try:
        query = parse_qs(urlsplit(raw).query)
    except ValueError:
        return ""
    return str(query.get("shareCode", [""])[0] or "").strip()


def _normalize_indexed_at(clock: Callable[[], Any] | None) -> str:
    if clock is None:
        return utc_now_iso_z(timespec="seconds")
    value = clock()
    if hasattr(value, "isoformat"):
        isoformat = value.isoformat
        if callable(isoformat):
            return str(isoformat())
    return str(value)


__all__ = ["StrmCatalogBuilder"]
