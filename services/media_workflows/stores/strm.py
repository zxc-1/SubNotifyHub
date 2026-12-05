"""Persistence for STRM profiles and artifact ownership."""

import json
import re
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, Field, NonNegativeInt, PositiveInt, StringConstraints, field_validator

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from services.media_workflows.config import ConfigSection, PostprocessConfig, ServiceUrl
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import timestamp, wall_time_ms
from services.media_workflows.stores.legacy_links import imported_schedule_review
from services.media_workflows.stores.schedules import CronSchedule
from services.media_workflows.strm.templates import DEFAULT_FILENAME_TEMPLATE, validate_filename_template

_NONTERMINAL = "'queued','running','waiting_retry','waiting_external','waiting_review','reconciling','cancel_requested'"
_STRUCTURAL = ("binding_id", "cloud_root_id", "output_root", "mode", "filename_template", "simple_naming")
_ID = Annotated[str, StringConstraints(min_length=1, max_length=256)]
_EXT = Annotated[str, StringConstraints(pattern=r"^\.[A-Za-z0-9]{1,15}$")]
_ARTIFACT_FIELDS = """a.artifact_id,a.profile_id,a.binding_id,a.file_id,
    CASE WHEN a.state='revoked' THEN (SELECT json_extract(r.intent_json,'$.relative_path')
                                    FROM mw_operation_receipts r WHERE r.operation_key=a.operation_key)
         ELSE a.relative_path END AS relative_path,a.absolute_path,
    a.content_sha256 AS content_hash,a.state,a.revision,a.committed_at_ms,
    CASE WHEN a.state='committed' AND EXISTS(SELECT 1 FROM mw_playback_grants g WHERE g.artifact_id=a.artifact_id
                    AND g.revoked_at_ms IS NULL AND (g.expires_at_ms IS NULL OR g.expires_at_ms>?))
         THEN 'configured' ELSE 'revoked' END AS playback"""


class StrmAnalysisRef(ConfigSection):
    analysis_id: _ID
    revision: PositiveInt


class StrmSchedule(ConfigSection):
    enabled: bool = False
    cron: str = "0 */6 * * *"
    timezone: str = "Asia/Shanghai"

    @field_validator("cron")
    @classmethod
    def valid_cron(cls, value: str) -> str:
        try:
            CronSchedule(value, "UTC")
        except MediaWorkflowError as exc:
            raise ValueError(exc.message) from None
        return value

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("expected an IANA timezone") from exc
        return value


class StrmProfile(ConfigSection):
    name: _ID
    binding_id: _ID
    cloud_root_id: _ID
    output_root: _ID
    mode: Literal["raw", "organized"] = "raw"
    simple_naming: bool = True
    enabled: bool = True
    base_url: ServiceUrl
    play_mode: Literal["auto", "redirect", "proxy"] = "auto"
    extensions: list[_EXT] = Field(default_factory=lambda: [".mkv", ".mp4", ".m2ts"], min_length=1, max_length=64)
    min_file_size_bytes: NonNegativeInt = 0
    analysis_ref: StrmAnalysisRef | None = None
    filename_template: Annotated[str, AfterValidator(validate_filename_template)] = DEFAULT_FILENAME_TEMPLATE
    schedule: StrmSchedule = Field(default_factory=StrmSchedule)
    task_timeout_seconds: PositiveInt | None = None
    postprocess: PostprocessConfig = Field(default_factory=PostprocessConfig)
    mapping_set_id: _ID | None = None

    @field_validator("base_url")
    @classmethod
    def required_base_url(cls, value: str) -> str:
        if not value or any(character.isspace() or ord(character) < 32 for character in value):
            raise ValueError("expected an HTTP(S) playback base URL")
        return value.rstrip("/")

    @field_validator("extensions")
    @classmethod
    def normalize_extensions(cls, extensions: list[str]) -> list[str]:
        result = [extension.lower() for extension in extensions]
        if len(set(result)) != len(result):
            raise ValueError("duplicate extension")
        return result


class StrmProfileCreate(StrmProfile):
    base_url: ServiceUrl = Field(default="", validate_default=False)


def _profile_view(row) -> dict:
    profile = dict(row)
    profile.update(json.loads(profile.pop("options_json")))
    profile.setdefault("simple_naming", True)
    profile.setdefault("raw_account_label", None)
    profile.pop("legacy_schedule_review", None)
    profile["enabled"] = bool(profile["enabled"])
    for key in ("created", "updated", "archived", "last_run", "next_run"):
        profile[f"{key}_at"] = timestamp(profile.pop(f"{key}_at_ms", None))
    if isinstance(profile.get("last_outcome"), str):
        profile["last_outcome"] = profile["last_error"] or json.loads(profile["last_outcome"]).get("outcome") or profile["last_state"]
    else:
        profile["last_outcome"] = profile["last_error"] or profile["last_state"]
    profile.pop("last_error", None)
    profile.pop("last_state", None)
    return profile


class StrmStore:
    def __init__(self, db: Db, *, current_credential_ref: Callable[[], str] | None = None):
        self.db = db
        self.current_credential_ref = current_credential_ref

    async def create(
        self,
        profile: StrmProfile,
        *,
        tx: SqlTransaction | None = None,
        legacy_schedule_review: str | None = None,
    ) -> dict:
        if tx is None:
            async with self.db.transaction() as transaction:
                return await self.create(profile, tx=transaction, legacy_schedule_review=legacy_schedule_review)
        await self._binding(tx, profile.binding_id)
        profile_id = f"profile_{uuid4().hex}"
        now = wall_time_ms()
        await tx.execute(
            """INSERT INTO mw_strm_profiles(profile_id,name,binding_id,cloud_root_id,output_root,mode,options_json,enabled,
                     created_at_ms,updated_at_ms) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                profile_id,
                profile.name,
                profile.binding_id,
                profile.cloud_root_id,
                profile.output_root,
                profile.mode,
                self._options(profile, legacy_schedule_review, await self._account_label(tx, profile)),
                int(profile.enabled),
                now,
                now,
            ),
        )
        return await self.get(profile_id, tx=tx)

    @staticmethod
    async def _binding(tx: SqlTransaction, binding_id: str) -> None:
        binding = await tx.fetchone("SELECT state FROM mw_bindings WHERE binding_id=?", (binding_id,))
        if not binding:
            raise MediaWorkflowError("NOT_FOUND", "cloud binding was not found")
        if binding["state"] == "identity_changed":
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "cloud binding identity has changed")
        if binding["state"] != "verified":
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "cloud binding is unavailable")

    @staticmethod
    def _options(profile: StrmProfile, legacy_schedule_review: str | None, account_label: str | None) -> str:
        fields = {"name", "binding_id", "cloud_root_id", "output_root", "mode", "enabled"}
        options = profile.model_dump(mode="json", exclude=fields)
        options["legacy_schedule_review"] = legacy_schedule_review
        options["raw_account_label"] = account_label
        return json.dumps(options, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    async def _account_label(tx, profile):
        if profile.simple_naming or profile.mode != "raw":
            return None
        row = await tx.fetchone(
            """SELECT b.provider_id,a.name FROM mw_bindings b LEFT JOIN mw_cloud_accounts a USING(binding_id)
                                 WHERE b.binding_id=?""",
            (profile.binding_id,),
        )
        name = row["name"] or ""
        if name and name.strip(" .") == name and ".." not in name and len(name.encode()) <= 80 and not re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', name):
            return name
        return row["provider_id"] + "-" + sha256(profile.binding_id.encode()).hexdigest()[:12]

    @staticmethod
    async def _legacy_schedule_review(tx: SqlTransaction, profile_id: str) -> str | None:
        stored = await tx.fetchone(
            """SELECT json_type(options_json,'$.legacy_schedule_review') AS recorded,
                      json_extract(options_json,'$.legacy_schedule_review') AS reason
               FROM mw_strm_profiles WHERE profile_id=?""",
            (profile_id,),
        )
        if stored["recorded"] is not None:
            return stored["reason"]

        return await imported_schedule_review(tx, "strm_profile", profile_id)

    async def get(self, profile_id: str, *, tx: SqlTransaction | None = None) -> dict:
        executor = tx if tx is not None else self.db
        row = await executor.fetchone(
            """SELECT p.*,j.job_id AS last_job_id,run.created_at_ms AS last_run_at_ms,
                       j.result_json AS last_outcome,j.state AS last_state,j.error_code AS last_error,
                       CASE WHEN p.enabled=1 AND s.enabled=1 AND s.next_run_at_ms>=0
                                 AND (SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1)=0 THEN s.next_run_at_ms END AS next_run_at_ms
               FROM mw_strm_profiles p
               LEFT JOIN mw_jobs run ON run.job_id=(SELECT j2.job_id FROM mw_jobs j2
                   WHERE j2.subject_ref=p.profile_id AND (
                       j2.kind='strm.repair' OR
                       j2.kind='strm.generate' AND (j2.parent_job_id IS NULL OR j2.dedupe_key<>'strm-followup:' || j2.parent_job_id) OR
                       j2.kind='library.scan' AND json_extract(j2.input_json,'$.strm_followup.profile_id')=p.profile_id
                   )
                   ORDER BY j2.created_at_ms DESC,j2.job_id DESC LIMIT 1)
               LEFT JOIN mw_jobs generation ON generation.kind='strm.generate' AND generation.parent_job_id=run.job_id
                   AND generation.dedupe_key='strm-followup:' || run.job_id
               LEFT JOIN mw_jobs j ON j.job_id=COALESCE(generation.job_id,run.job_id)
               LEFT JOIN mw_schedules s ON s.subject_type='strm_profile' AND s.subject_id=p.profile_id
               WHERE p.profile_id=?""",
            (profile_id,),
        )
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "STRM profile was not found")
        return _profile_view(row)

    async def list_profiles(self, *, cursor: str | None = None, limit: int = 50) -> dict:
        rows = await self.db.fetchall(
            "SELECT profile_id FROM mw_strm_profiles WHERE archived_at_ms IS NULL AND profile_id>? ORDER BY profile_id LIMIT ?",
            (cursor or "", limit + 1),
        )
        total = await self.db.fetchone("SELECT count(*) FROM mw_strm_profiles WHERE archived_at_ms IS NULL")
        return {
            "items": [await self.get(row["profile_id"]) for row in rows[:limit]],
            "next_cursor": rows[limit - 1]["profile_id"] if len(rows) > limit else None,
            "total": total[0],
        }

    async def update(
        self,
        profile_id: str,
        profile: StrmProfile,
        expected_revision: int,
        *,
        tx: SqlTransaction,
        schedule_confirmed: bool = False,
    ) -> dict:
        old = await self.get(profile_id, tx=tx)
        self.check_revision(old, expected_revision)
        if old["archived_at"] is not None:
            raise MediaWorkflowError("INVALID_STATE", "archived STRM profiles cannot be edited")
        if any(old[field] != getattr(profile, field) for field in _STRUCTURAL):
            changes_ownership = any(old[field] != getattr(profile, field) for field in _STRUCTURAL if field not in {"cloud_root_id", "output_root"})
            if changes_ownership and await tx.fetchone("SELECT 1 FROM mw_artifacts WHERE profile_id=? AND state<>'revoked' LIMIT 1", (profile_id,)):
                raise MediaWorkflowError("PROFILE_REQUIRES_NEW", "create a new profile to change artifact ownership")
            await self.check_idle(tx, profile_id)
        review = None if schedule_confirmed else await self._legacy_schedule_review(tx, profile_id)
        starting_schedule = profile.enabled and profile.schedule.enabled and not (old["enabled"] and old["schedule"]["enabled"])
        if review and starting_schedule:
            raise MediaWorkflowError("LEGACY_SCHEDULE_REVIEW_REQUIRED", "请选择旧 STRM 任务的计划表达式和时区", details={"reason": review})
        await self._binding(tx, profile.binding_id)
        label = old.get("raw_account_label")
        if profile.binding_id != old["binding_id"] or not label or profile.simple_naming or profile.mode != "raw":
            label = await self._account_label(tx, profile)
        await tx.execute(
            """UPDATE mw_strm_profiles SET name=?,binding_id=?,cloud_root_id=?,output_root=?,mode=?,options_json=?,enabled=?,
               revision=revision+1,updated_at_ms=? WHERE profile_id=?""",
            (
                profile.name,
                profile.binding_id,
                profile.cloud_root_id,
                profile.output_root,
                profile.mode,
                self._options(profile, review, label),
                int(profile.enabled),
                wall_time_ms(),
                profile_id,
            ),
        )
        return await self.get(profile_id, tx=tx)

    async def archive(self, profile_id: str, *, tx: SqlTransaction) -> None:
        await self.get(profile_id, tx=tx)
        await self.check_idle(tx, profile_id)
        now = wall_time_ms()
        await tx.execute(
            """UPDATE mw_strm_profiles SET enabled=0,revision=revision+1,updated_at_ms=?,archived_at_ms=?
               WHERE profile_id=? AND archived_at_ms IS NULL""",
            (now, now, profile_id),
        )

    @staticmethod
    def check_revision(row: dict, revision: int) -> None:
        if row["revision"] != revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "STRM revision has changed")

    @staticmethod
    async def check_idle(tx: SqlTransaction, profile_id: str) -> None:
        if await tx.fetchone(
            f"""SELECT 1 FROM mw_jobs WHERE state IN ({_NONTERMINAL}) AND
                (subject_ref=? OR json_extract(input_json,'$.profile_id')=? OR
                 kind='strm.task' AND EXISTS(SELECT 1 FROM json_each(input_json,'$.profiles')
                    WHERE json_extract(value,'$.profile_id')=?) OR
                 kind='plan.execute' AND subject_ref IN(
                   SELECT plan_id FROM mw_plans WHERE json_extract(input_json,'$.inputs.profile_id')=?
                 )) LIMIT 1""",
            (profile_id, profile_id, profile_id, profile_id),
        ):
            raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "the STRM profile has an active job")

    async def lookup_playback(self, artifact_id: str) -> dict | None:
        row = await self.db.fetchone(
            """SELECT a.artifact_id,a.profile_id,a.binding_id,a.file_id,a.state,
                      COALESCE(json_extract(p.options_json,'$.play_mode'),'auto') AS play_mode
               FROM mw_artifacts a JOIN mw_strm_profiles p USING(profile_id)
               WHERE a.artifact_id=? AND a.state='committed'""",
            (artifact_id,),
        )
        return dict(row) if row else None

    async def get_artifact(self, artifact_id: str, *, tx: SqlTransaction | None = None) -> dict:
        executor = tx if tx is not None else self.db
        row = await executor.fetchone(f"SELECT {_ARTIFACT_FIELDS} FROM mw_artifacts a WHERE a.artifact_id=?", (wall_time_ms(), artifact_id))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "STRM artifact was not found")
        return self._artifact_view(row)

    @staticmethod
    def _artifact_view(row) -> dict:
        item = dict(row)
        item["committed_at"] = timestamp(item.pop("committed_at_ms"))
        return item

    async def list_artifacts(self, *, profile_id: str | None = None, state: str | None = None, cursor: str | None = None, limit: int = 50) -> dict:
        where = "WHERE (? IS NULL OR a.profile_id=?) AND (? IS NULL OR a.state=?)"
        filters = (profile_id, profile_id, state, state)
        rows = await self.db.fetchall(
            f"SELECT {_ARTIFACT_FIELDS} FROM mw_artifacts a {where} AND a.artifact_id>? ORDER BY a.artifact_id LIMIT ?",
            (wall_time_ms(), *filters, cursor or "", limit + 1),
        )
        total = await self.db.fetchone(f"SELECT count(*) FROM mw_artifacts a {where}", filters)
        return {
            "items": [self._artifact_view(row) for row in rows[:limit]],
            "next_cursor": rows[limit - 1]["artifact_id"] if len(rows) > limit else None,
            "total": total[0],
        }

    async def path_for_file(self, binding_id: str, file_id: str) -> Path | None:
        row = await self.db.fetchone(
            """SELECT absolute_path FROM mw_artifacts WHERE binding_id=? AND file_id=? AND state='committed'
               ORDER BY profile_id LIMIT 1""",
            (binding_id, file_id),
        )
        return Path(row["absolute_path"]) if row else None

    @staticmethod
    async def mappings(executor: Db | SqlTransaction, profile: dict) -> list[dict]:
        if not profile.get("mapping_set_id"):
            return [{"profile_id": profile["profile_id"], "cloud_root_id": profile["cloud_root_id"]}]
        rows = await executor.fetchall(
            """SELECT profile_id,cloud_root_id FROM mw_strm_profiles
               WHERE binding_id=? AND enabled=1 AND archived_at_ms IS NULL
               AND json_extract(options_json,'$.mapping_set_id')=? ORDER BY profile_id""",
            (profile["binding_id"], profile["mapping_set_id"]),
        )
        return [dict(row) for row in rows]

    async def adopted_path(self, profile_id: str, binding_id: str, file_id: str) -> str | None:
        row = await self.db.fetchone(
            """SELECT a.relative_path FROM mw_artifacts a WHERE a.profile_id=? AND a.binding_id=? AND a.file_id=?
               AND a.state IN ('committed','missing','conflict') AND EXISTS(
                 SELECT 1 FROM mw_operation_receipts r WHERE r.kind='adopt_strm' AND r.state='confirmed'
                   AND r.binding_id=a.binding_id AND json_extract(r.intent_json,'$.artifact_id')=a.artifact_id
                   AND json_extract(r.intent_json,'$.relative_path')=a.relative_path
               )""",
            (profile_id, binding_id, file_id),
        )
        return row["relative_path"] if row else None

    async def resolve_artifact(self, artifact_id: str, *, absolute_path: str | None = None) -> CloudEntry | None:
        reference = self.current_credential_ref() if self.current_credential_ref else None
        row = await self.db.fetchone(
            """SELECT f.binding_id,f.file_id,f.parent_id,f.name,f.is_dir,f.size,f.sha1,f.pickcode,f.modified_at_ms
               FROM mw_artifacts a JOIN mw_cloud_files f ON (a.binding_id,a.file_id)=(f.binding_id,f.file_id)
               JOIN mw_bindings b ON b.binding_id=a.binding_id
               LEFT JOIN mw_cloud_accounts c ON c.binding_id=b.binding_id
               WHERE a.artifact_id=? AND a.state='committed' AND f.state='present' AND f.verified_at_ms IS NOT NULL
               AND b.state='verified' AND (c.enabled=1 OR c.binding_id IS NULL AND (? IS NULL OR b.credential_ref=?))
               AND (? IS NULL OR a.absolute_path=?)""",
            (artifact_id, reference, reference, absolute_path, absolute_path),
        )
        return CloudEntry(**{**dict(row), "is_dir": bool(row["is_dir"])}) if row else None
