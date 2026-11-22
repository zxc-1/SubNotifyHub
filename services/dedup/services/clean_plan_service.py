"""Build immutable clean plans from file ids and provenance facts."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from inspect import isawaitable
from typing import Any, Callable

from services.dedup.core.episode_identity import file_episode_identity, version_key
from services.dedup.models.clean_plan import CleanPlan, CleanPlanItem, CleanPlanSummary, CleanRequest
from services.dedup.models.media import MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services.local_quarantine import LocalQuarantine, QuarantinePolicyError, QuarantinePreview
from services.dedup.stores.clean_plan_store import CleanPlanStore

# 修复按集分组之前物化的旧快照里，同一部剧的不同集可能还在一个重复组；重新扫描前清理要拦下别的集。
# 和其它拦截原因一样给错误码，中文由前端 cleanPlanView 的 WARNING_TEXT 翻译。
_OTHER_EPISODE_WARNING = "DIFFERENT_EPISODE_FROM_KEPT"
# 认不出集号的文件同样可能是别的集（1x02、裸集号、CD2、花絮）：和保留的文件版本键不同、又不是同一份字节时也拦下。
_UNVERIFIED_EPISODE_WARNING = "EPISODE_UNVERIFIED_AGAINST_KEPT"


class CleanPlanValidationError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class CleanPlanService:
    def __init__(
        self,
        *,
        index: Any,
        resolver: Any,
        store: CleanPlanStore,
        quarantine: LocalQuarantine,
        clock: Callable[[], datetime] | None = None,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        self._index = index
        self._resolver = resolver
        self._store = store
        self._quarantine = quarantine
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._id_factory = id_factory or (lambda: str(uuid.uuid4()))

    @staticmethod
    def _validate_request(request: CleanRequest) -> None:
        if not request.file_ids:
            raise CleanPlanValidationError("FILE_IDS_REQUIRED")
        if len(set(request.file_ids)) != len(request.file_ids):
            raise CleanPlanValidationError("DUPLICATE_FILE_IDS")
        if request.action not in {"move", "trash"}:
            raise CleanPlanValidationError("PERMANENT_DELETE_UNSUPPORTED")
        if request.local_action not in {"none", "quarantine"}:
            raise CleanPlanValidationError("LOCAL_ACTION_INVALID")
        if request.action == "move":
            raw = str(request.target_dir or "").strip()
            if not raw.isdecimal() or int(raw) < 0:
                raise CleanPlanValidationError("TARGET_CID_REQUIRED")

    async def preview(self, request: CleanRequest) -> CleanPlan:
        self._validate_request(request)
        request = await self._bind_task_id(request)
        plan_id = self._id_factory()
        items: list[CleanPlanItem] = []
        for file_id in request.file_ids:
            file = await self._index.get_file(request.task_id, file_id)
            if file is None:
                items.append(self._blocked_missing_item(file_id))
                continue
            provenance = await self._resolver.resolve(file, task_id=request.task_id)
            episode_warning = await self._episode_block_reason(request.task_id, file)
            if episode_warning is not None:
                items.append(self._blocked_episode_item(file, provenance, episode_warning))
                continue
            items.append(await self._plan_item(plan_id=plan_id, file=file, provenance=provenance, request=request))

        now = self._clock()
        plan = CleanPlan(
            plan_id=plan_id,
            task_id=request.task_id,
            request=request,
            items=tuple(items),
            summary=CleanPlanSummary.from_items(items),
            status="planned",
            created_at=now.isoformat(),
            expires_at=(now + timedelta(minutes=15)).isoformat(),
        )
        await self._store.save(plan)
        return plan

    async def _bind_task_id(self, request: CleanRequest) -> CleanRequest:
        """Freeze the index snapshot used by a plan when the caller omits task_id."""

        if request.task_id is not None:
            state = await self.index_state(request.task_id)
            if state is not None:
                state_task_id = str(getattr(state, "task_id", "") or "").strip()
                if getattr(state, "status", None) != "ready" or state_task_id != request.task_id:
                    raise CleanPlanValidationError("NO_SCAN_RESULT")
            return request
        state = await self.index_state(None)
        if state is None:
            return request
        task_id = str(getattr(state, "task_id", "") or "").strip()
        if getattr(state, "status", None) != "ready" or not task_id:
            raise CleanPlanValidationError("NO_SCAN_RESULT")
        return replace(request, task_id=task_id)

    async def load(self, plan_id: str) -> CleanPlan | None:
        return await self._store.load(plan_id)

    async def index_state(self, task_id: str | None) -> Any:
        """Return the state of the exact SQL snapshot used to build plans."""

        state_getter = getattr(self._index, "state", None)
        if not callable(state_getter):
            return None
        state = state_getter(task_id)
        return await state if isawaitable(state) else state

    async def _plan_item(self, *, plan_id: str, file: MediaFile, provenance: MediaProvenance, request: CleanRequest) -> CleanPlanItem:
        warnings: list[str] = []
        if provenance.ownership == "owned" and provenance.cloud115_file_id:
            remote_action = request.action
        elif provenance.ownership in {"shared_reference", "unresolved"}:
            remote_action = "blocked"
            warnings.append("REMOTE_OWNERSHIP_UNVERIFIED")
        else:
            remote_action = "none"

        local_action = "none"
        local_preview: QuarantinePreview | None = None
        local_quarantine_failed = False
        if request.local_action == "quarantine" and provenance.strm_path:
            try:
                local_preview = await self._quarantine.preview(provenance.strm_path, plan_id)
                local_action = "quarantine"
            except QuarantinePolicyError as exc:
                local_action = "blocked"
                local_quarantine_failed = True
                warnings.append(exc.code)

        if local_quarantine_failed and remote_action in {"move", "trash"}:
            remote_action = "blocked"
            warnings.append("LOCAL_QUARANTINE_REQUIRED")

        if file.is_recommended:
            remote_action = "blocked"
            local_action = "blocked" if provenance.strm_path else "none"
            warnings.append("RECOMMENDED_FILE_NOT_CLEANABLE")

        allowed = remote_action in {"move", "trash"} or local_action == "quarantine"
        return CleanPlanItem(
            file_id=file.file_id,
            provenance=provenance,
            remote_action=remote_action,  # type: ignore[arg-type]
            local_action=local_action,  # type: ignore[arg-type]
            allowed=allowed,
            warnings=tuple(warnings),
            original_path=local_preview.original_path if local_preview else None,
            quarantine_path=local_preview.quarantine_path if local_preview else None,
            source_fingerprint=local_preview.fingerprint if local_preview else None,
            size_bytes=file.size,
            status="planned" if allowed else "blocked",
        )

    async def _episode_block_reason(self, task_id: str | None, file: MediaFile) -> str | None:
        """要清理的文件不是保留文件的重复版本时给出拦截原因。

        两边集号都认得出：不同就是别的集。至少一边认不出：同一份字节（sha1 一致）照旧放行；
        版本键不同（一边有集号、裸集号 / CD 号 / 花絮名不同）断定不了是同一份内容，拦下。
        """
        if file.is_recommended:
            return None
        kept = await self._index.get_kept_file(task_id, file.file_id)
        if kept is None or kept.file_id == file.file_id:
            return None
        identity = file_episode_identity(file)
        kept_identity = file_episode_identity(kept)
        if identity is not None and kept_identity is not None:
            return _OTHER_EPISODE_WARNING if identity.differs_from(kept_identity) else None
        if file.sha1 and file.sha1 == kept.sha1:
            return None
        return _UNVERIFIED_EPISODE_WARNING if version_key(file) != version_key(kept) else None

    @staticmethod
    def _blocked_episode_item(file: MediaFile, provenance: MediaProvenance, warning: str) -> CleanPlanItem:
        return CleanPlanItem(
            file_id=file.file_id,
            provenance=provenance,
            remote_action="blocked",
            local_action="blocked" if provenance.strm_path else "none",
            allowed=False,
            warnings=(warning,),
            original_path=None,
            quarantine_path=None,
            source_fingerprint=None,
            size_bytes=file.size,
            status="blocked",
        )

    @staticmethod
    def _blocked_missing_item(file_id: str) -> CleanPlanItem:
        return CleanPlanItem(
            file_id=file_id,
            provenance=MediaProvenance(
                data_source="unknown",
                strm_path=None,
                playback_identity=None,
                cloud115_file_id=None,
                cloud115_parent_cid=None,
                emby_item_id=None,
                ownership="unresolved",
            ),
            remote_action="blocked",
            local_action="none",
            allowed=False,
            warnings=("FILE_NOT_IN_INDEX",),
            original_path=None,
            quarantine_path=None,
            source_fingerprint=None,
            size_bytes=0,
            status="blocked",
        )


_clean_plan_service: CleanPlanService | None = None


def set_clean_plan_service(service: CleanPlanService | None) -> None:
    global _clean_plan_service
    _clean_plan_service = service


def get_clean_plan_service() -> CleanPlanService | None:
    return _clean_plan_service


__all__ = [
    "CleanPlanService",
    "CleanPlanValidationError",
    "get_clean_plan_service",
    "set_clean_plan_service",
]
