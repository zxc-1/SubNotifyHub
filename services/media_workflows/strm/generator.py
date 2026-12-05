"""Resolve verified cloud identities to bounded batches of managed STRM paths."""

import hashlib
import json
import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, PlanAction
from domain.media_workflows.models import JobClaim
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.library.planner import organization_target
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.strm import StrmStore
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.paths import path_key, relative_parts, safe_output_path
from services.media_workflows.strm.templates import render_organized_filename
from services.media_workflows.strm.writer import ArtifactWriter

_PAGE_SIZE = 128
_MAX_PARENT_DEPTH = 128
_REVIEW_CODES = {"PATH_CONFLICT", "PATH_OUTSIDE_ALLOWED_ROOT", "SOURCE_CHANGED", "ANALYSIS_REVIEW_REQUIRED", "STRM_MAPPING_PENDING", "STRM_MAPPING_AMBIGUOUS"}


def raw_relative_path(cloud_relative_path: str, account_label: str | None = None) -> str:
    path = PurePosixPath(*relative_parts(cloud_relative_path))
    if account_label:
        filename = f"{path.stem}.{account_label}{path.suffix}.strm"
        if len(relative_parts(filename)) != 1 or len(filename.encode()) > 255:
            raise MediaWorkflowError("PATH_CONFLICT", "STRM 文件名过长或包含无效路径段")
        return path.with_name(filename).as_posix()
    return path.with_suffix(".strm").as_posix()


def write_progress(counts: dict, state: str = "running", *, pending: tuple[str, str] | None = None) -> dict:
    progress = {
        "state": state,
        "unit": "files",
        "processed": counts["verified_files"],
        "verified_files": counts["verified_files"],
        "committed_artifacts": counts["committed_artifacts"],
    }
    if pending is not None:
        progress["pending_artifact"] = {"file_id": pending[0], "relative_path": pending[1]}
    return progress


def _scope() -> MediaWorkflowError:
    return MediaWorkflowError("SCAN_SCOPE_MISMATCH", "the verified file scope does not cover this STRM profile")


def _cloud_changed() -> MediaWorkflowError:
    return MediaWorkflowError("SOURCE_CHANGED", "verified cloud file identity or ancestry has changed")


def _analysis_review() -> MediaWorkflowError:
    return MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "请确认覆盖全部目标文件的媒体分析版本")


def _final_metadata(match: dict) -> dict:
    if match["organization_state"] in {"partial", "failed", "unknown"}:
        raise _analysis_review()
    return match.get("organization_target") or match["metadata"]


def _organized_filename(profile: dict, match: dict, entry: CloudEntry) -> str:
    pattern = profile.get("active_naming_templates", {}).get(match["media_type"])
    if pattern is None:
        name = render_organized_filename(profile["filename_template"], match, entry.name)
    else:
        match = {**match, "metadata": {**match["metadata"], "name": entry.name}}
        rendered = organization_target(OrganizationConfig(), match, naming={}, rename=True, fallback_file_template=pattern)
        name = PurePosixPath(rendered["relative_path"]).with_suffix(".strm").name
    suffix = profile.get("refetch_suffix")
    if suffix is not None:
        if not isinstance(suffix, str) or not re.fullmatch(r"\.refetch-[a-f0-9]{8,64}", suffix):
            raise MediaWorkflowError("VALIDATION_ERROR", "重找 STRM 临时文件标记无效")
        name = PurePosixPath(name).stem + suffix + ".strm"
    return name


@dataclass(frozen=True)
class Mapping:
    profile_id: str
    cloud_root_id: str


def resolve_mapping(mappings: Sequence[Mapping], parents: Sequence[str]) -> Mapping | None:
    """The closest enabled parent wins before its name and size filters are applied."""
    by_root: dict[str, list[Mapping]] = {}
    for mapping in mappings:
        by_root.setdefault(mapping.cloud_root_id, []).append(mapping)
    for parent in parents:
        if matches := by_root.get(parent):
            if len(matches) != 1:
                raise MediaWorkflowError("STRM_MAPPING_AMBIGUOUS", "multiple enabled STRM mappings own this directory")
            return matches[0]
    return None


def _eligible(profile: dict, name: str, size: int) -> bool:
    return PurePosixPath(name).suffix.casefold() in profile["extensions"] and size >= profile["min_file_size_bytes"]


async def checked_snapshot(db: Db | SqlTransaction, profile: dict, snapshot_id: str | None) -> dict:
    if not snapshot_id:
        raise _scope()
    row = await db.fetchone("SELECT * FROM mw_snapshots WHERE snapshot_id=?", (snapshot_id,))
    if not row:
        raise MediaWorkflowError("NOT_FOUND", "STRM source snapshot was not found")
    if row["state"] != "complete":
        raise MediaWorkflowError("SCAN_INCOMPLETE", "STRM requires a complete source snapshot")
    scope = json.loads(row["scope_json"])
    if (
        row["binding_id"] != profile["binding_id"]
        or row["root_id"] != profile["cloud_root_id"]
        or scope.get("root_id") != row["root_id"]
        or scope.get("recursive") is not True
        or scope.get("filters") != {}
    ):
        raise _scope()
    return dict(row)


async def cloud_parents(drive: MediaDrivePort, file: CloudEntry, stop_at: str | None = None) -> tuple[CloudEntry, ...]:
    parents = []
    seen = {file.file_id}
    directory_id = file.parent_id
    while directory_id not in seen and len(parents) < _MAX_PARENT_DEPTH:
        if directory_id == "0":
            parents.append(CloudEntry(file.binding_id, "0", "0", "", True, 0, None, None, None))
            return tuple(parents)
        seen.add(directory_id)
        try:
            directory = await drive.stat(file.binding_id, directory_id)
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND":
                raise _cloud_changed() from None
            raise
        if directory.binding_id != file.binding_id or directory.file_id != directory_id or not directory.is_dir:
            raise _cloud_changed()
        _component(directory.name)
        parents.append(directory)
        if directory_id == stop_at:
            return tuple(parents)
        directory_id = directory.parent_id
    raise _cloud_changed()


def _component(name: str) -> str:
    if len(relative_parts(name)) != 1:
        raise _cloud_changed()
    return name


class StrmGenerator:
    def __init__(
        self,
        db: Db,
        store: StrmStore,
        writer: ArtifactWriter,
        grants: GrantService,
        drive: MediaDrivePort,
        *,
        analyses: AnalysisStore | None = None,
    ):
        self.db = db
        self.store = store
        self.writer = writer
        self.grants = grants
        self.drive = drive
        self.analyses = analyses

    async def mapping_snapshot(self, profile: dict, *, tx: SqlTransaction | None = None) -> list[dict]:
        return await self.store.mappings(tx if tx is not None else self.db, profile)

    async def _staging_roots(self, profile: dict) -> set[str]:
        binding, root = profile["binding_id"], profile["cloud_root_id"]
        rows = await self.db.fetchall(
            """WITH staging_receipts AS (
                   SELECT binding_id, json_extract(intent_json,'$.parent_id') AS parent_id,
                          CASE kind WHEN 'mkdir' THEN json_extract(receipt_json,'$.entry') ELSE receipt_json END AS entry
                   FROM mw_operation_receipts
                   WHERE state='confirmed' AND binding_id=? AND json_extract(intent_json,'$.binding_id')=binding_id
                     AND (kind='staging.mkdir' OR (kind='mkdir' AND json_type(intent_json,'$.staging')='true'
                          AND json_type(receipt_json,'$.entry')='object'))
               )
               SELECT DISTINCT json_extract(entry,'$.file_id') FROM staging_receipts
               WHERE json_extract(entry,'$.binding_id')=binding_id AND json_extract(entry,'$.is_dir')=1
                 AND json_extract(entry,'$.parent_id')=parent_id
                 AND json_type(entry,'$.file_id')='text' AND json_extract(entry,'$.file_id') NOT IN ('', '0')""",
            (binding,),
        )
        staging = {row[0] for row in rows}
        if staging and root != "0" and root not in staging:
            directory = await self.drive.stat(binding, root)
            if (directory.binding_id, directory.file_id, directory.is_dir) != (binding, root, True):
                raise _scope()
            if any(parent.file_id in staging for parent in await cloud_parents(self.drive, directory)):
                staging.add(root)
        return staging

    async def verify_incremental(self, profile: dict, file_refs: Sequence[dict]) -> list[tuple[CloudEntry, tuple[CloudEntry, ...]]]:
        if not file_refs:
            raise _scope()
        binding, root = profile["binding_id"], profile["cloud_root_id"]
        await self.drive.verify_binding(binding)
        verified = {}
        for ref in file_refs:
            file_id = ref.get("file_id")
            if not isinstance(file_id, str) or not file_id or ref.get("binding_id") != binding:
                raise _scope()
            if file_id in verified:
                entry, _ = verified[file_id]
                if any(key in ref and ref[key] != getattr(entry, key) for key in ("size", "sha1")):
                    raise _cloud_changed()
                continue
            persisted = await self.db.fetchone(
                """SELECT * FROM mw_cloud_files WHERE binding_id=? AND file_id=? AND state='present'
                   AND verified_at_ms IS NOT NULL AND is_dir=0""",
                (binding, file_id),
            )
            if not persisted:
                raise _cloud_changed()
            entry = await self.drive.stat(binding, file_id)
            if (entry.binding_id, entry.file_id, entry.is_dir) != (binding, file_id, False):
                raise _cloud_changed()
            if any(ref.get(key, persisted[key]) != getattr(entry, key) or persisted[key] != getattr(entry, key) for key in ("size", "sha1")):
                raise _cloud_changed()
            _component(entry.name)
            parents = await cloud_parents(self.drive, entry, stop_at=root)
            if not any(parent.file_id == root for parent in parents):
                raise _scope()
            verified[file_id] = (entry, parents)
        await self._store_verified_entries(verified)
        return list(verified.values())

    async def _store_verified_entries(self, verified: dict[str, tuple[CloudEntry, tuple[CloudEntry, ...]]]) -> None:
        async with self.db.transaction() as tx:
            for entry, parents in verified.values():
                for observed in (entry, *parents):
                    if observed.file_id == "0":
                        continue
                    values = asdict(observed)
                    values.pop("binding_id")
                    values.pop("file_id")
                    now = self.writer.jobs.clock()
                    await tx.execute(
                        """UPDATE mw_cloud_files SET parent_id=?,name=?,is_dir=?,size=?,sha1=?,pickcode=?,
                           modified_at_ms=?,verified_at_ms=?,state='present' WHERE binding_id=? AND file_id=?""",
                        (*values.values(), now, observed.binding_id, observed.file_id),
                    )

    async def _verify_snapshot_entry(self, snapshot_id: str, binding_id: str, file_id: str) -> dict:
        row = await self.db.fetchone(
            """SELECT e.metadata_json,f.parent_id,f.name,f.is_dir,f.size,f.sha1,f.modified_at_ms,f.state
               FROM mw_snapshot_entries e JOIN mw_cloud_files f USING(binding_id,file_id)
               WHERE e.snapshot_id=? AND e.binding_id=? AND e.file_id=?""",
            (snapshot_id, binding_id, file_id),
        )
        if not row or row["state"] != "present":
            raise _cloud_changed()
        frozen = json.loads(row["metadata_json"])
        if any(row[name] != frozen[name] for name in ("parent_id", "name", "is_dir", "size", "sha1", "modified_at_ms")):
            raise _cloud_changed()
        return frozen

    async def verify_snapshot_path(self, profile: dict, snapshot_id: str, file_id: str, *, parents: tuple[str, ...] | None = None) -> None:
        binding = profile["binding_id"]
        frozen = await self._verify_snapshot_entry(snapshot_id, binding, file_id)
        if parents is None:
            parents = await self._snapshot_parents(snapshot_id, frozen["parent_id"], profile["cloud_root_id"])
        for parent in parents[:-1]:
            await self._verify_snapshot_entry(snapshot_id, binding, parent)

    async def _snapshot_candidates(self, profile: dict, snapshot_id: str) -> AsyncIterator[tuple[str, str | MediaWorkflowError, int, tuple[str, ...]]]:
        root = profile["cloud_root_id"]
        cursor = ""
        while True:
            rows = await self.db.fetchall(
                """SELECT file_id,relative_path,metadata_json FROM mw_snapshot_entries WHERE snapshot_id=? AND file_id>?
                   AND json_extract(metadata_json,'$.is_dir')=0 ORDER BY file_id LIMIT ?""",
                (snapshot_id, cursor, _PAGE_SIZE),
            )
            if not rows:
                return
            for row in rows:
                metadata = json.loads(row["metadata_json"])
                parents = await self._snapshot_parents(snapshot_id, metadata["parent_id"], root)
                try:
                    await self.verify_snapshot_path(profile, snapshot_id, row["file_id"], parents=parents)
                except MediaWorkflowError as exc:
                    yield row["file_id"], exc, 0, ()
                else:
                    yield row["file_id"], row["relative_path"], metadata["size"], tuple(parents)
            cursor = rows[-1]["file_id"]

    async def _snapshot_parents(self, snapshot_id: str, parent_id: str, root: str) -> tuple[str, ...]:
        parents = [parent_id]
        while parents[-1] != root and len(parents) < _MAX_PARENT_DEPTH:
            parent = await self.db.fetchone(
                """SELECT json_extract(metadata_json,'$.parent_id') AS parent_id
                   FROM mw_snapshot_entries WHERE snapshot_id=? AND file_id=? AND json_extract(metadata_json,'$.is_dir')=1""",
                (snapshot_id, parents[-1]),
            )
            if not parent or parent["parent_id"] in parents:
                raise _scope()
            parents.append(parent["parent_id"])
        if parents[-1] != root:
            raise _scope()
        return tuple(parents)

    async def _candidates(
        self,
        profile: dict,
        mode: str,
        snapshot_id: str | None,
        file_refs: Sequence[dict],
    ) -> AsyncIterator[tuple[str, str | MediaWorkflowError, int, tuple[str, ...]]]:
        if mode == "full":
            await checked_snapshot(self.db, profile, snapshot_id)
            await self.drive.verify_binding(profile["binding_id"])
            async for candidate in self._snapshot_candidates(profile, snapshot_id):
                yield candidate
            return
        if mode == "incremental":
            for entry, parents in await self.verify_incremental(profile, file_refs):
                names = [parent.name for parent in parents[:-1]]
                yield entry.file_id, "/".join([*reversed(names), entry.name]), entry.size, tuple(parent.file_id for parent in parents)
            return
        raise MediaWorkflowError("VALIDATION_ERROR", "unknown STRM run mode")

    async def _artifacts(self, profile_id: str, artifact_id: str | None = None) -> AsyncIterator[dict]:
        cursor = ""
        while True:
            rows = await self.db.fetchall(
                """SELECT a.artifact_id,a.file_id,a.relative_path,
                          (f.state='present' AND f.verified_at_ms IS NOT NULL AND f.is_dir=0) AS source_verified
                   FROM mw_artifacts a JOIN mw_cloud_files f USING(binding_id,file_id)
                   WHERE a.profile_id=? AND a.artifact_id>? AND (? IS NULL OR a.artifact_id=?)
                     AND a.state IN ('committed','missing','writing','conflict') ORDER BY a.artifact_id LIMIT ?""",
                (profile_id, cursor, artifact_id, artifact_id, _PAGE_SIZE),
            )
            if not rows:
                return
            for row in rows:
                yield dict(row)
            cursor = rows[-1]["artifact_id"]

    @staticmethod
    def target(profile: dict, mappings: Sequence[Mapping], relative: str, size: int, parents: Sequence[str]) -> str | None:
        owner = resolve_mapping(mappings, parents)
        if owner and owner.profile_id == profile["profile_id"] and _eligible(profile, relative, size):
            return raw_relative_path(relative, profile.get("raw_account_label") if not profile.get("simple_naming", True) else None)
        return None

    async def _confirmed(
        self,
        profile: dict,
        ref: dict | None,
        ids: Sequence[str],
        *,
        tx: SqlTransaction | None = None,
    ) -> list[dict]:
        if self.analyses is None or not isinstance(ref, dict) or not isinstance(ref.get("analysis_id"), str) or type(ref.get("revision")) is not int:
            raise _analysis_review()
        try:
            return await self.analyses.confirmed_matches(ref["analysis_id"], ref["revision"], binding_id=profile["binding_id"], file_ids=ids, tx=tx)
        except MediaWorkflowError as exc:
            if exc.code in {"NOT_FOUND", "ANALYSIS_REVIEW_REQUIRED"}:
                raise _analysis_review() from None
            raise

    async def _organized_snapshot_batches(self, profile, mappings, snapshot_id, staging):
        after = ""
        while rows := await self.db.fetchall(
            """SELECT file_id,relative_path,metadata_json FROM mw_snapshot_entries
               WHERE snapshot_id=? AND file_id>? AND json_extract(metadata_json,'$.is_dir')=0 ORDER BY file_id LIMIT ?""",
            (snapshot_id, after, _PAGE_SIZE),
        ):
            batch = []
            for row in rows:
                metadata = json.loads(row["metadata_json"])
                if not _eligible(profile, metadata["name"], metadata["size"]):
                    continue
                parent_ids = await self._snapshot_parents(snapshot_id, metadata["parent_id"], profile["cloud_root_id"])
                if not staging.isdisjoint(parent_ids):
                    continue
                owner = resolve_mapping(mappings, parent_ids)
                if owner is not None and owner.profile_id == profile["profile_id"]:
                    batch.append({**metadata, "relative_path": row["relative_path"]})
            if batch:
                yield batch
            after = rows[-1]["file_id"]

    async def _organized_batches(self, profile, mappings, mode, snapshot_id, file_refs, staging):
        if mode == "full":
            async for batch in self._organized_snapshot_batches(profile, mappings, snapshot_id, staging):
                yield batch
        else:
            for start in range(0, len(file_refs), _PAGE_SIZE):
                yield file_refs[start : start + _PAGE_SIZE]

    async def _organized_pairs(self, profile, mappings, mode, snapshot_id, file_refs, analysis_ref, staging):
        async for batch in self._organized_batches(profile, mappings, mode, snapshot_id, file_refs, staging):
            ids = [item.get("file_id") for item in batch]
            if any(not isinstance(fid, str) or not fid or item.get("binding_id") != profile["binding_id"] for fid, item in zip(ids, batch, strict=True)):
                raise _analysis_review()
            matches = await self._confirmed(profile, analysis_ref, ids)
            matches_by_file = {}
            for match in matches:
                for file_id in {match["file_id"], _final_metadata(match)["file_id"]}:
                    matches_by_file.setdefault(file_id, []).append(match)
            for observed in batch:
                candidates = matches_by_file.get(observed["file_id"], ())
                if len(candidates) != 1:
                    raise _analysis_review()
                match = candidates[0]
                target = _final_metadata(match)
                observed_target = target if target["file_id"] == observed["file_id"] else match["metadata"]
                name_fields = ("name", "parent_id", "modified_at_ms", "size", "sha1") if mode == "full" else ("size", "sha1")
                if any(field in observed_target and field in observed and observed[field] != observed_target[field] for field in name_fields):
                    raise _analysis_review()
                yield match, observed

    async def _check_organized_scope(self, profile, mode, snapshot_id, file_refs, analysis_ref) -> None:
        if mode == "full":
            await checked_snapshot(self.db, profile, snapshot_id)
        elif mode != "incremental" or not file_refs:
            raise _analysis_review()
        await self._confirmed(profile, analysis_ref, [])
        try:
            await self.drive.verify_binding(profile["binding_id"])
        except MediaWorkflowError as exc:
            if exc.code in {"ACCOUNT_IDENTITY_CHANGED", "NOT_FOUND"}:
                raise _analysis_review() from None
            raise

    async def _organized_targets(self, profile, mappings, mode, snapshot_id, file_refs, analysis_ref, used_templates=None):
        await self._check_organized_scope(profile, mode, snapshot_id, file_refs, analysis_ref)
        # Complete coverage is checked in bounded batches before any artifact is written.
        staging = await self._staging_roots(profile)
        async for _ in self._organized_pairs(profile, mappings, mode, snapshot_id, file_refs, analysis_ref, staging):
            pass
        published = set()
        async for match, observed in self._organized_pairs(profile, mappings, mode, snapshot_id, file_refs, analysis_ref, staging):
            expected = _final_metadata(match)
            file_id = expected["file_id"]
            if file_id != observed["file_id"] and mode == "full":
                own_target = await self.db.fetchone(
                    "SELECT 1 FROM mw_snapshot_entries WHERE snapshot_id=? AND binding_id=? AND file_id=?",
                    (snapshot_id, profile["binding_id"], file_id),
                )
                if own_target:
                    continue
            if mode == "incremental":
                if file_id in published:
                    continue
                published.add(file_id)
            entry, parents, directory = await self._verify_organized_file(profile, match)
            if not staging.isdisjoint(parents):
                continue
            owner = resolve_mapping(mappings, parents)
            if owner is None or owner.profile_id != profile["profile_id"] or not _eligible(profile, entry.name, entry.size):
                continue
            adopted = await self.store.adopted_path(profile["profile_id"], profile["binding_id"], file_id)
            if adopted:
                yield file_id, adopted
                continue
            if used_templates is not None and "active_naming_templates" in profile:
                media_type = match["media_type"]
                used_templates[media_type] = profile["active_naming_templates"].get(media_type)
            name = _organized_filename(profile, match, entry)
            target = f"{directory}/{name}" if directory else name
            yield file_id, target

    async def _verify_organized_file(self, profile: dict, match: dict) -> tuple[CloudEntry, tuple[str, ...], str]:
        expected = _final_metadata(match)
        binding, file_id, root = profile["binding_id"], expected["file_id"], profile["cloud_root_id"]
        if expected["binding_id"] != binding:
            raise _analysis_review()
        persisted = await self.db.fetchone(
            """SELECT * FROM mw_cloud_files WHERE binding_id=? AND file_id=? AND state='present' AND verified_at_ms IS NOT NULL AND is_dir=0""",
            (binding, file_id),
        )
        if persisted is None:
            raise _analysis_review()
        try:
            entry = await self.drive.stat(binding, file_id)
            if (entry.binding_id, entry.file_id, entry.is_dir) != (binding, file_id, False):
                raise _analysis_review()
            parents = await cloud_parents(self.drive, entry, stop_at=root)
        except MediaWorkflowError as exc:
            if exc.code in {"NOT_FOUND", "ACCOUNT_IDENTITY_CHANGED", "SOURCE_CHANGED", "PATH_OUTSIDE_ALLOWED_ROOT"}:
                raise _analysis_review() from None
            raise
        fields = ("name", "parent_id", "size", "sha1", "modified_at_ms")
        if any(persisted[field] != getattr(entry, field) or field in expected and expected[field] != getattr(entry, field) for field in fields):
            raise _analysis_review()
        if not parents or parents[-1].file_id != root:
            raise _analysis_review()
        names = tuple(parent.name for parent in reversed(parents[:-1]))
        observed = (*names, _component(entry.name))
        frozen = relative_parts(expected.get("relative_path", match["relative_path"]))
        overlap = min(len(observed), len(frozen))
        if observed[-overlap:] != tuple(frozen[-overlap:]):
            raise _analysis_review()
        return entry, tuple(parent.file_id for parent in parents), "/".join(names)

    async def require_confirmed_analysis(self, profile: dict, analysis_ref: dict | None, *, tx: SqlTransaction | None = None) -> None:
        await self._confirmed(profile, analysis_ref, [], tx=tx)

    async def verify_organized_action(
        self,
        profile: dict,
        analysis_ref: dict | None,
        file_id: str,
        *,
        relative_path: str | None = None,
    ) -> None:
        matches = await self._confirmed(profile, analysis_ref, [file_id])
        if len(matches) != 1 or _final_metadata(matches[0])["file_id"] != file_id:
            raise _analysis_review()
        entry, parents, directory = await self._verify_organized_file(profile, matches[0])
        if not (await self._staging_roots(profile)).isdisjoint(parents):
            raise _analysis_review()
        if relative_path is not None:
            adopted = await self.store.adopted_path(profile["profile_id"], profile["binding_id"], file_id)
            if adopted is None:
                name = _organized_filename(profile, matches[0], entry)
                adopted = f"{directory}/{name}" if directory else name
            if adopted != relative_path:
                raise _analysis_review()

    async def _repairs(self, profile: dict, artifact_id: str | None, analysis_ref: dict | None):
        organized = profile["mode"] == "organized"
        staging = set() if organized else await self._staging_roots(profile)
        if organized:
            await self._confirmed(profile, analysis_ref, [])
            await self.drive.verify_binding(profile["binding_id"])
        async for item in self._artifacts(profile["profile_id"], artifact_id):
            file_id = item["file_id"]
            if organized:
                await self.verify_organized_action(profile, analysis_ref, file_id)
            elif await self.is_staged_file(profile, file_id, staging=staging):
                yield file_id, _cloud_changed(), False
                continue
            # Raw repair can restore a registered local path while its cloud inventory is unknown.
            yield file_id, item["relative_path"], organized or bool(item["source_verified"])

    async def is_staged_file(self, profile: dict, file_id: str, *, staging: set[str] | None = None) -> bool:
        staging = await self._staging_roots(profile) if staging is None else staging
        if not staging:
            return False
        binding, root = profile["binding_id"], profile["cloud_root_id"]
        entry = await self.drive.stat(binding, file_id)
        if (entry.binding_id, entry.file_id, entry.is_dir) != (binding, file_id, False):
            raise _cloud_changed()
        return any(parent.file_id in staging for parent in await cloud_parents(self.drive, entry, stop_at=root))

    async def run(
        self,
        claim: JobClaim,
        profile_id: str,
        mode: str,
        snapshot_id: str | None,
        file_refs: Sequence[dict],
        analysis_ref: dict | None = None,
        *,
        profile: dict | None = None,
        mappings: Sequence[dict] | None = None,
        artifact_id: str | None = None,
    ) -> dict:
        profile = profile or await self.store.get(profile_id)
        counts = {"verified_files": 0, "committed_artifacts": 0, "skipped": 0, "changed": 0, "conflicts": 0}
        first_error = None
        candidates = await self._run_candidates(profile, mode, snapshot_id, file_refs, analysis_ref, mappings, artifact_id)
        jobs = self.writer.jobs
        step = f"write.{claim.attempt_no}"
        await jobs.checkpoint(claim, step, write_progress(counts))
        try:
            async for file_id, relative, source_verified in candidates:
                if isinstance(relative, MediaWorkflowError):
                    first_error = first_error or relative.code
                    counts["conflicts"] += 1
                    continue
                counts["verified_files"] += source_verified
                if relative is None:
                    counts["skipped"] += 1
                    if counts["verified_files"] % _PAGE_SIZE == 0:
                        await jobs.checkpoint(claim, step, write_progress(counts))
                    continue
                await jobs.checkpoint(claim, step, write_progress(counts, pending=(file_id, relative)))
                try:
                    artifact = await self.writer.write(claim, profile, file_id, relative)
                except MediaWorkflowError as exc:
                    if exc.code not in _REVIEW_CODES:
                        raise
                    first_error = first_error or exc.code
                    counts["conflicts"] += 1
                    continue
                counts["committed_artifacts"] += 1
                counts["changed"] += artifact["changed"]
                await jobs.checkpoint(claim, step, write_progress(counts))
        except MediaWorkflowError as exc:
            if profile["mode"] != "organized" or exc.code not in _REVIEW_CODES | {"ACCOUNT_IDENTITY_CHANGED"}:
                raise
            first_error = first_error or "ANALYSIS_REVIEW_REQUIRED"
            counts["conflicts"] += 1
        if first_error:
            counts["error_code"] = first_error
        await jobs.checkpoint(claim, step, write_progress(counts, "waiting" if first_error else "confirmed"))
        return counts

    async def _run_candidates(self, profile, mode, snapshot_id, file_refs, analysis_ref, mappings, artifact_id):
        """Return the (file ID, relative path or error, source verified) stream for one run mode."""
        if mode == "repair":
            return self._repairs(profile, artifact_id, analysis_ref)
        if not profile["enabled"]:
            raise MediaWorkflowError("INVALID_STATE", "STRM generation requires an enabled profile")
        mappings = mappings if mappings is not None else await self.mapping_snapshot(profile)
        if profile["mode"] == "organized":
            targets = self._organized_targets(profile, [Mapping(**entry) for entry in mappings], mode, snapshot_id, file_refs, analysis_ref)
        else:
            targets = self._targets(profile, [Mapping(**entry) for entry in mappings], mode, snapshot_id, file_refs)
        return ((file_id, relative, not isinstance(relative, MediaWorkflowError)) async for file_id, relative in targets)

    async def _targets(self, profile, mappings, mode, snapshot_id, file_refs):
        staging = await self._staging_roots(profile)
        async for file_id, relative, size, parents in self._candidates(profile, mode, snapshot_id, file_refs):
            try:
                if isinstance(relative, MediaWorkflowError):
                    raise relative
                if not staging.isdisjoint(parents):
                    yield file_id, None
                    continue
                target = self.target(profile, mappings, relative, size, parents)
                if target is not None:
                    target = await self.store.adopted_path(profile["profile_id"], profile["binding_id"], file_id) or target
            except MediaWorkflowError as exc:
                yield file_id, exc
            else:
                yield file_id, target

    async def preview(
        self,
        profile: dict,
        snapshot_id: str,
        mappings: Sequence[dict],
        *,
        job_id: str,
        analysis_ref: dict | None = None,
        used_templates: dict | None = None,
    ) -> tuple[list[PlanAction], list[dict]]:
        if not profile["enabled"]:
            raise MediaWorkflowError("INVALID_STATE", "STRM preview requires an enabled profile")
        actions, conflicts = [], []
        used: dict[str, tuple[str, str]] = {}
        contested: set[str] = set()
        root = Path(profile["output_root"])
        roots = [Mapping(**item) for item in mappings]
        candidates = (
            self._organized_targets(profile, roots, "full", snapshot_id, [], analysis_ref, used_templates)
            if profile["mode"] == "organized"
            else self._targets(profile, roots, "full", snapshot_id, [])
        )
        async for file_id, relative in candidates:
            if relative is None:
                continue
            try:
                if isinstance(relative, MediaWorkflowError):
                    raise relative
                key, before, relocating = await self._preview_target(profile, root, file_id, relative, used, contested, conflicts)
                used[key] = (file_id, relative)
                actions.append(
                    action(
                        job_id,
                        len(actions),
                        "relocate_strm" if relocating else "write_strm",
                        profile["binding_id"],
                        file_id,
                        before,
                        {"relative_path": relative},
                    )
                )
            except MediaWorkflowError as exc:
                conflict = {"file_id": file_id, "code": exc.code}
                if not isinstance(relative, MediaWorkflowError):
                    conflict["relative_path"] = relative
                conflicts.append(conflict)
        if contested:
            accepted = (item for item in actions if path_key(root / item.after["relative_path"]) not in contested)
            actions = [
                action(job_id, ordinal, item.kind, item.file_ref["binding_id"], item.file_ref["file_id"], item.before, item.after)
                for ordinal, item in enumerate(accepted)
            ]
        return actions, conflicts

    async def _preview_target(
        self,
        profile: dict,
        root: Path,
        file_id: str,
        relative: str,
        used: dict[str, tuple[str, str]],
        contested: set[str],
        conflicts: list[dict],
    ) -> tuple[str, dict, bool]:
        """Check one previewed STRM path against managed and unmanaged files: (path key, before, relocating)."""
        path = safe_output_path(root, relative, self.writer.roots)
        match = await self.db.fetchone("SELECT * FROM mw_artifacts WHERE path_key=?", (path_key(path),))
        existing = await self.db.fetchone(
            """SELECT * FROM mw_artifacts WHERE profile_id=? AND binding_id=? AND file_id=?""",
            (profile["profile_id"], profile["binding_id"], file_id),
        )
        occupied = self.writer.inspect(root, relative)
        key = path_key(path)
        if key in used:
            if key not in contested:
                first_id, first_path = used[key]
                conflicts.append({"file_id": first_id, "relative_path": first_path, "code": "PATH_CONFLICT"})
            contested.add(key)
            raise MediaWorkflowError("PATH_CONFLICT", "multiple files target the same STRM path")
        if match and (not existing or match["artifact_id"] != existing["artifact_id"]):
            raise MediaWorkflowError("PATH_CONFLICT", "multiple files target the same STRM path")
        if occupied and (not existing or existing["relative_path"] != relative or occupied.digest != existing["content_sha256"]):
            raise MediaWorkflowError("PATH_CONFLICT", "STRM output path has unmanaged content")
        relocating = bool(existing and existing["state"] == "committed" and existing["relative_path"] != relative)
        before = {field: existing[field] for field in ("artifact_id", "relative_path", "revision", "content_sha256")} if existing else {"artifact_id": None}
        if relocating:
            old = self.writer.inspect(root, existing["relative_path"])
            if old and old.digest != existing["content_sha256"]:
                raise MediaWorkflowError("PATH_CONFLICT", "previous STRM path has modified content")
        return key, before, relocating


def action(job_id: str, ordinal: int, kind: str, binding_id: str, file_id: str, before: dict, after: dict) -> PlanAction:
    stable = f"{job_id}\0{kind}\0{binding_id}\0{file_id}\0{ordinal}"
    return PlanAction(
        f"action_{ordinal}", kind, {"binding_id": binding_id, "file_id": file_id}, before, after, "strm_" + hashlib.sha256(stable.encode()).hexdigest(), ordinal
    )
