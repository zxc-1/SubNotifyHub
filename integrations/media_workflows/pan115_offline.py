"""Send one BTIH transfer to an owned 115 directory and verify remote output."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict
from typing import NamedTuple
from urllib.parse import parse_qsl, urlsplit

from domain.media_workflows.acquisition import CloudDownloadReceipt, CloudDownloadRequest, normalize_infohash
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, JobClaim
from domain.media_workflows.search import SearchQuery
from integrations.cloud115.extract import _extract_magnet_btih, _pick_btih_hash
from ports.media_workflows.cloud_download import OfflineDrive
from services.media_workflows.config import OfflineConfig
from services.media_workflows.library.parser import normalized_title, parse_media_name
from services.media_workflows.library.planner import cloud_identity
from services.media_workflows.library.verification import relative_directory_names, verified_files
from services.media_workflows.search.normalizer import offline_file_evidence
from services.media_workflows.stores.external_tasks import ExternalTaskStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore

_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"
_VIDEO = frozenset({".mkv", ".mp4", ".avi", ".mov", ".m4v", ".webm", ".ts", ".m2ts", ".mpg", ".wmv"})
_PROGRESS_ORDER = {"pending": 1, "running": 2, "complete": 3}
_ED2K_HASH = re.compile(r"[0-9a-f]{32}", re.IGNORECASE | re.ASCII)
_ED2K_FILE = re.compile(r"ed2k://\|file\|[^|\x00\r\n]+\|[0-9]{1,20}\|([0-9a-f]{32})\|(?:h=[a-z2-7]{32}\|)?/", re.IGNORECASE | re.ASCII)


def _unproven_remote_task() -> MediaWorkflowError:
    return MediaWorkflowError("OFFLINE_LIST_INCOMPLETE", "115 离线任务缺少一致的链接与摘要证据")


def _common_btih(hashes: tuple[str, ...]) -> str:
    candidates = set()
    for value in hashes:
        canonical = _pick_btih_hash(value)
        if not canonical or canonical.casefold() != value.casefold():
            raise _unproven_remote_task()
        candidates.add(normalize_infohash(canonical))
    if len(candidates) != 1:
        raise _unproven_remote_task()
    return candidates.pop()


def _magnet_topics(url: str) -> tuple[str, ...]:
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise _unproven_remote_task() from None
    if parsed.scheme != "magnet" or parsed.netloc or parsed.path or parsed.fragment:
        raise _unproven_remote_task()
    topics = tuple(topic[9:] for field, topic in parse_qsl(parsed.query) if field.casefold() == "xt" and topic[:9].casefold() == "urn:btih:")
    if not topics:
        raise _unproven_remote_task()
    return topics


def _remote_task_btih(task: Mapping) -> str | None:
    hashes = tuple(task[key] for key in ("info_hash", "infohash") if key in task)
    if not hashes or any(not isinstance(value, str) or not value for value in hashes):
        raise _unproven_remote_task()
    url = task.get("url")
    if url in (None, ""):
        # Some list versions omit the URL. A 32-hex field alone can belong to either protocol.
        if any(_ED2K_HASH.fullmatch(value) for value in hashes):
            raise _unproven_remote_task()
        return _common_btih(hashes)
    if not isinstance(url, str):
        raise _unproven_remote_task()
    if ed2k := _ED2K_FILE.fullmatch(url):
        if any(value.casefold() != ed2k[1].casefold() for value in hashes):
            raise _unproven_remote_task()
        return None
    return _common_btih((*hashes, *_magnet_topics(url)))


def task_state(task: Mapping) -> str:
    status = task.get("status")
    if type(status) is int or isinstance(status, str):
        return {
            "0": "pending",
            "1": "running",
            "2": "complete",
            "-1": "failed",
            "3": "failed",
            "pending": "pending",
            "running": "running",
            "complete": "complete",
            "failed": "failed",
        }.get(str(status).lower(), "unrecognized")
    return "unrecognized"


def _download_percent(value: object) -> float | None:
    if not isinstance(value, (int, float, str)) or isinstance(value, bool):
        return None
    try:
        percent = float(value)
    except (ValueError, OverflowError):
        return None
    return percent if 0 <= percent <= 100 else None


def _view(
    intent: dict,
    key: str,
    state: str,
    remote: str,
    *,
    code: str | None = None,
    targets: tuple[CloudEntry, ...] = (),
    complete: bool = False,
    external: str | None = None,
    parent_names_by_file: dict[str, tuple[str, ...]] | None = None,
) -> CloudDownloadReceipt:
    return CloudDownloadReceipt(key, state, remote, intent["infohash"], external, targets, complete, code, parent_names_by_file or {})


def _offline_intent(request: CloudDownloadRequest, infohash: str) -> dict:
    intent = {
        "binding_id": request.target_binding_id,
        "target_parent_id": request.staging_parent_id,
        "infohash": infohash,
        "secret_ref": request.candidate.magnet_secret_ref,
        "owner_key": request.owner_key,
        "evidence": asdict(request.candidate.evidence),
    }
    if request.candidate.expected_file is not None:
        intent["expected_file"] = request.candidate.expected_file
    if request.query is not None:
        intent["query"] = asdict(request.query)
    return json.loads(json.dumps(intent))


def _settled_view(receipt: Mapping, operation_key: str) -> CloudDownloadReceipt | None:
    """The recorded outcome of a confirmed, rejected or never-dispatched operation; None while it is in flight."""
    intent = receipt["intent"]
    saved = receipt["receipt"] or {}
    if receipt["state"] == "confirmed":
        if saved.get("terminal") == "failed":
            return _view(intent, operation_key, "failed", "failed", code="OFFLINE_FAILED")
        targets = tuple(CloudEntry(**entry, pickcode=None, modified_at_ms=None) for entry in saved["targets"])
        parents = {file_id: tuple(names) for file_id, names in saved.get("parent_names_by_file", {}).items()}
        return _view(
            intent, operation_key, "verified", "complete", targets=targets, complete=True, external=saved["external_task_id"], parent_names_by_file=parents
        )
    if receipt["state"] == "rejected":
        return _view(intent, operation_key, "failed", "rejected", code=saved.get("error_code"))
    if receipt["state"] == "prepared":
        return _view(intent, operation_key, "unknown", "prepared", code=_UNKNOWN)
    return None


class _Observation(NamedTuple):
    state: str
    code: str | None
    percent_done: float | None = None
    finished: CloudDownloadReceipt | None = None


class Pan115OfflineAdapter:
    def __init__(
        self,
        drive: OfflineDrive,
        jobs: JobStore,
        receipts: ReceiptStore,
        secrets: SecretsStore,
        external: ExternalTaskStore,
        claim: JobClaim,
        *,
        polling: OfflineConfig | None = None,
    ) -> None:
        self.drive = drive
        self.jobs = jobs
        self.receipts = receipts
        self.secrets = secrets
        self.external = external
        self.claim = claim
        self.polling = polling if polling is not None else OfflineConfig()

    async def _find_remote(self, binding: str, infohash: str) -> dict | None:
        matches = []
        for number in range(1, 201):
            response = await self.drive.offline_page(binding, number)
            content = response.get("data", response)
            if not isinstance(content, Mapping) or not isinstance(content.get("tasks"), list):
                raise MediaWorkflowError("OFFLINE_LIST_INCOMPLETE", "115 离线任务列表未完整返回")
            tasks = content["tasks"]
            page_number = content.get("page", number)
            count = content.get("page_count", content.get("pageCount"))
            if str(page_number) != str(number) or count is not None and not str(count).isdecimal():
                raise MediaWorkflowError("OFFLINE_LIST_INCOMPLETE", "115 离线任务分页身份不一致")
            for task in tasks:
                if not isinstance(task, Mapping):
                    raise MediaWorkflowError("OFFLINE_LIST_INCOMPLETE", "115 离线任务无法识别")
                if _remote_task_btih(task) == infohash:
                    matches.append(task)
            last = number >= int(count) if count is not None else len(tasks) < 30
            if last:
                if len(matches) > 1:
                    raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "115 离线任务存在多个相同 BTIH")
                return dict(matches[0]) if matches else None
        raise MediaWorkflowError("OFFLINE_LIST_INCOMPLETE", "115 离线任务列表超出核验分页范围")

    async def ensure_submitted(self, request: CloudDownloadRequest) -> CloudDownloadReceipt:
        infohash = normalize_infohash(request.candidate.infohash)
        key = request.operation_key
        intent = _offline_intent(request, infohash)
        if (resumed := await self._resume(key, intent)) is not None:
            return resumed

        await self._owned_stage(intent)
        magnet = await self._sealed_magnet(request, infohash)
        await self._prepare(request, key, intent)
        try:
            remote = await self._find_remote(request.target_binding_id, infohash)
        except MediaWorkflowError as exc:
            if exc.code != "PROVIDER_RATE_LIMITED":
                raise
            external = await self._poll_marker(key, intent, "unproven", 0, code=exc.code, retry_at_ms=(exc.details or {}).get("retry_at_ms"))
            return _view(intent, key, "unknown", "unproven", code=exc.code, external=external)
        if remote is not None:
            return _view(intent, key, "unknown", "preexisting", code="OFFLINE_DESTINATION_UNPROVEN")
        return await self._submit(request, key, intent, magnet)

    async def _resume(self, key: str, intent: dict) -> CloudDownloadReceipt | None:
        """Continue an operation this claim already prepared; None means the magnet still has to be sent."""
        existing = await self.receipts.get(key)
        if existing and (existing["job_id"] != self.claim.job_id or existing["kind"] != "offline.add" or intent != existing["intent"]):
            raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "115 磁力意图与原始操作不一致")
        if existing and existing["state"] != "prepared":
            return await self.reconcile(key)
        if existing and (tracking := await self.external.get(key)):
            marker = tracking["receipt"] or {}
            if marker.get("next_check_ms", 0) > self.jobs.clock():
                return _view(intent, key, "unknown", tracking["state"], code=marker.get("error_code"), external=tracking["external_task_id"])
        return None

    async def _sealed_magnet(self, request: CloudDownloadRequest, infohash: str) -> str:
        secret = await self.secrets.get(
            request.candidate.magnet_secret_ref,
            purpose="share_access",
            owner_ref=request.owner_key,
            now_ms=self.jobs.clock(),
        )
        magnet = secret.get("magnet")
        if not isinstance(magnet, str) or urlsplit(magnet).scheme != "magnet" or normalize_infohash(_extract_magnet_btih(magnet)) != infohash:
            raise MediaWorkflowError("MAGNET_UNSUPPORTED", "密封磁力与预期 BTIH 不一致")
        return magnet

    async def _prepare(self, request: CloudDownloadRequest, key: str, intent: dict) -> None:
        digest = hashlib.sha256(json.dumps(intent, sort_keys=True).encode()).hexdigest()
        async with self.receipts.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, self.claim, for_dispatch=True)
            if job["owner_key"] != request.owner_key:
                raise MediaWorkflowError("NOT_FOUND", "离线任务不属于当前授权库")
            await self.jobs.checkpoint_in(tx, self.claim, "offline_add", {"state": "running"})
            await self.receipts.prepare_in(tx, key, self.claim.job_id, "offline_add", "offline.add", intent, digest)

    async def _submit(self, request: CloudDownloadRequest, key: str, intent: dict, magnet: str) -> CloudDownloadReceipt:
        await self.receipts.mark_dispatched(self.claim, key)
        result, code, retry_at_ms = "accepted", None, None
        try:
            await self.drive.offline_submit(request.target_binding_id, magnet, request.staging_parent_id)
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            if exc.code == "TARGET_SPACE_LOW":
                await self.receipts.reject(self.claim, key, exc.code)
                return _view(intent, key, "failed", "rejected", code=exc.code)
            result = "unknown"
            retry_at_ms = (exc.details or {}).get("retry_at_ms")
            code = exc.code if exc.code == "PROVIDER_RATE_LIMITED" else _UNKNOWN
        except OSError:
            result, code = "unknown", _UNKNOWN
        external = await self._poll_marker(key, intent, result, 0, code=code, retry_at_ms=retry_at_ms)
        if result == "unknown":
            await self.receipts.mark_unknown(self.claim, key, _UNKNOWN)
        return _view(intent, key, result, "submitted", code=code, external=external)

    async def _owned_stage(self, intent: dict) -> CloudEntry:
        parent = intent["target_parent_id"]
        binding = intent["binding_id"]
        row = await self.receipts.db.fetchone(
            """SELECT receipt_json FROM mw_operation_receipts WHERE job_id=? AND binding_id=? AND kind='staging.mkdir'
               AND state='confirmed' AND json_extract(receipt_json,'$.file_id')=?""",
            (self.claim.job_id, binding, parent),
        )
        if row is None or parent == "0":
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "115 磁力需要非根受管目录")
        expected = json.loads(row["receipt_json"])
        actual = await self.drive.stat(binding, parent)
        if (actual.binding_id, actual.file_id, actual.parent_id, actual.name, actual.is_dir) != (
            binding,
            parent,
            expected["parent_id"],
            expected["name"],
            True,
        ):
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "115 磁力暂存目录身份已变化")
        return actual

    async def _poll_marker(
        self, key: str, intent: dict, state: str, count: int, *, code: str | None = None, retry_at_ms: int | None = None, percent_done: float | None = None
    ) -> str:
        external_id = f"{intent['binding_id']}:{intent['infohash']}"
        now = self.jobs.clock()
        delay_ms = self.polling.poll_delay_ms(count)
        old = await self.external.get(key)
        marker = (old["receipt"] or {}) if old else {}
        progress = marker.get("progress_state", old["state"] if old else None)
        last_progress_at_ms = marker.get("last_progress_at_ms")
        if _PROGRESS_ORDER.get(state, 0) > _PROGRESS_ORDER.get(progress, 0):
            progress, last_progress_at_ms = state, now
        elif old is None or state in {"accepted", "unknown"}:
            last_progress_at_ms = now
        best_percent = marker.get("percent_done")
        if percent_done is not None:
            if percent_done > (best_percent or 0):
                last_progress_at_ms = now
            best_percent = max(percent_done, best_percent or 0)
        await self.external.observe(
            key,
            external_id,
            state=state,
            engine="pan115_offline",
            receipt={
                "poll_count": count,
                "next_check_ms": max(now + delay_ms, retry_at_ms if type(retry_at_ms) is int else 0),
                "error_code": code,
                "progress_state": progress,
                "last_progress_at_ms": last_progress_at_ms,
                "percent_done": best_percent,
            },
        )
        return external_id

    async def reconcile(self, operation_key: str) -> CloudDownloadReceipt:
        receipt = await self.receipts.get(operation_key)
        if receipt is None or receipt["job_id"] != self.claim.job_id or receipt["kind"] != "offline.add":
            raise MediaWorkflowError("NOT_FOUND", "115 离线操作不属于当前任务")
        intent = receipt["intent"]
        if (settled := _settled_view(receipt, operation_key)) is not None:
            return settled

        tracking = await self.external.get(operation_key)
        marker = (tracking["receipt"] or {}) if tracking else {}
        previous = marker.get("poll_count", 0)
        if tracking and marker.get("next_check_ms", 0) > self.jobs.clock():
            remote_state = tracking["state"]
            return _view(
                intent,
                operation_key,
                "running" if remote_state in {"pending", "running"} else "unknown",
                remote_state,
                code=marker.get("error_code"),
                external=tracking["external_task_id"],
            )
        retry_at_ms = None
        percent_done = None
        try:
            observed = await self._observe(operation_key, intent, previous)
            if observed.finished is not None:
                return observed.finished
            state, code, percent_done = observed.state, observed.code, observed.percent_done
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            state, code = "unproven", exc.code
            retry_at_ms = (exc.details or {}).get("retry_at_ms")
        external = await self._poll_marker(operation_key, intent, state, previous + 1, code=code, retry_at_ms=retry_at_ms, percent_done=percent_done)
        return _view(intent, operation_key, "running" if state in {"running", "pending"} else "unknown", state, code=code, external=external)

    async def _observe(self, operation_key: str, intent: dict, previous: int) -> _Observation:
        """Read the remote task once; a verified or failed task is recorded and finished here."""
        remote = await self._find_remote(intent["binding_id"], intent["infohash"])
        if remote is None:
            return _Observation("not_visible", _UNKNOWN)
        if str(remote.get("wp_path_id", "")) != intent["target_parent_id"]:
            return _Observation("unproven_destination", "OFFLINE_DESTINATION_UNPROVEN")
        await self._owned_stage(intent)
        state = task_state(remote)
        if state == "running":
            return _Observation(state, None, _download_percent(remote.get("percentDone")))
        if state == "complete":
            targets, parents = await self._targets(intent)
            if not targets:
                return _Observation(state, "OFFLINE_OUTPUT_NO_MATCH")
            external = await self._poll_marker(operation_key, intent, "verified", previous + 1)
            await self.receipts.confirm(
                self.claim,
                operation_key,
                {
                    "targets": [cloud_identity(entry) for entry in targets],
                    "parent_names_by_file": parents,
                    "external_task_id": external,
                },
            )
            view = _view(intent, operation_key, "verified", state, targets=targets, complete=True, external=external, parent_names_by_file=parents)
            return _Observation(state, None, finished=view)
        if state == "failed":
            await self._poll_marker(operation_key, intent, "failed", previous + 1)
            await self.receipts.confirm(self.claim, operation_key, {"terminal": "failed"})
            return _Observation(state, None, finished=_view(intent, operation_key, "failed", state, code="OFFLINE_FAILED"))
        return _Observation(state, None)

    async def _targets(self, intent: dict) -> tuple[tuple[CloudEntry, ...], dict[str, tuple[str, ...]]]:
        binding, root = intent["binding_id"], intent["target_parent_id"]
        files = await verified_files(self.drive, binding, root)
        expected = intent["evidence"]
        title = normalized_title(expected["title"])
        identities = {(item["media_type"], item["tmdb_id"]) for item in expected["episodes"]}
        if not title or len(identities) > 1:
            return (), {}
        query = None
        if identities:
            ((media_type, tmdb_id),) = identities
            query = (
                SearchQuery(**intent["query"])
                if intent.get("query")
                else SearchQuery(media_type, tmdb_id, expected["title"], None, expected["year"], (), (), (), (), (), ("magnet",), False)
            )
            if (query.media_type, query.tmdb_id) != (media_type, tmdb_id):
                return (), {}
        targets = []
        parents = {}
        for entry in files:
            suffix = "." + entry.name.rsplit(".", 1)[-1].lower()
            if suffix not in _VIDEO or not entry.sha1 or type(entry.size) is not int or entry.size <= 0:
                continue
            path = await relative_directory_names(self.drive, binding, entry.parent_id, root)
            if path is None:
                continue
            if query is None:
                # Older intents can lack catalog identity; require the original title and year.
                parsed = parse_media_name(entry.name, path)
                if (
                    parsed.explicit_tmdb_ids
                    or parsed.explicit_tmdb_id is not None
                    or parsed.season_episodes
                    or parsed.year is None
                    or parsed.year != expected["year"]
                ):
                    continue
                if normalized_title(parsed.title) != title:
                    continue
            else:
                if offline_file_evidence(entry, path, query, intent.get("expected_file")) is None:
                    continue
            targets.append(entry)
            parents[entry.file_id] = path
        return tuple(targets), parents
