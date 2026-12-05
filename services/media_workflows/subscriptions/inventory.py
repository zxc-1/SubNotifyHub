"""Derive wanted episodes and reusable files from verified inventory."""

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, EpisodeKey, MediaEvidence
from domain.media_workflows.policies import evaluate_quality
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.config import SubscriptionQuality
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.library.parser import VIDEO_EXTENSIONS, parse_media_name
from services.media_workflows.library.verification import relative_directory_names
from services.media_workflows.search.selector import episode_allowed, quality_order


def missing_episodes(expected: frozenset[EpisodeKey], verified: frozenset[EpisodeKey]) -> frozenset[EpisodeKey]:
    return expected - verified


@dataclass(frozen=True)
class InventoryDemand:
    wanted: frozenset[EpisodeKey]
    waiting: frozenset[EpisodeKey]
    missing: frozenset[EpisodeKey]
    completion: str


def plan_inventory(
    selection: dict,
    episodes: Mapping[EpisodeKey, int | None],
    *,
    verified: frozenset[EpisodeKey],
    now_ms: int,
    ended: bool,
    total_known: bool,
) -> InventoryDemand:
    selected = frozenset(episode for episode in episodes if episode_allowed(episode, selection))
    wanted = frozenset(episode for episode in selected if episode.media_type == "movie" or episodes[episode] is not None and episodes[episode] <= now_ms)
    waiting, missing = selected - wanted, missing_episodes(wanted, verified)
    completion = "unknown" if not total_known or not selected else "complete" if ended and not waiting and not missing else "incomplete"
    return InventoryDemand(wanted, waiting, missing, completion)


@dataclass(frozen=True)
class InventoryView:
    satisfying: dict[EpisodeKey, dict]
    unknown: frozenset[EpisodeKey]
    other_versions: dict[EpisodeKey, tuple[dict, ...]]


# Only the subscription that actually delivered through this approved plan can widen
# its inventory past the configured base folder. The resolved cloud path is re-read.
_ABSOLUTE_CLASSIFICATION = """
    SELECT DISTINCT p.binding_id,
        json_extract(r.receipt_json,'$.entry.file_id') AS file_id,
        json_extract(r.receipt_json,'$.entry.parent_id') AS parent_id,
        coalesce(json_extract(renamed.receipt_json,'$.entry.name'),json_extract(r.receipt_json,'$.entry.name')) AS name,
        json_extract(r.receipt_json,'$.entry.size') AS size,
        json_extract(r.receipt_json,'$.entry.sha1') AS sha1,
        CASE WHEN renamed.operation_key IS NULL THEN json_extract(a.after_json,'$.relative_path')
             ELSE json_extract(a.after_json,'$.replacement.destination') END AS relative_path
    FROM mw_plans p JOIN mw_jobs build ON build.job_id=p.job_id AND build.kind='plan.build'
    JOIN mw_jobs sub ON sub.job_id=build.parent_job_id AND sub.kind='subscription.run'
    JOIN mw_jobs worker ON worker.kind='plan.execute' AND worker.dedupe_key='plan.execute:'||p.plan_id
    JOIN mw_plan_actions a ON a.plan_id=p.plan_id
    JOIN mw_operation_receipts r ON r.operation_key=a.operation_key AND r.job_id=worker.job_id AND r.state='confirmed'
    LEFT JOIN mw_operation_receipts renamed ON renamed.kind='refetch.rename' AND renamed.state='confirmed'
      AND renamed.binding_id=p.binding_id
      AND json_extract(renamed.intent_json,'$.before.file_id')=json_extract(r.receipt_json,'$.entry.file_id')
      AND json_extract(renamed.intent_json,'$.before.parent_id')=json_extract(r.receipt_json,'$.entry.parent_id')
      AND json_extract(renamed.intent_json,'$.before.name')=json_extract(r.receipt_json,'$.entry.name')
      AND json_extract(a.after_json,'$.replacement.destination') IS NOT NULL
      AND EXISTS(SELECT 1 FROM mw_jobs cleanup WHERE cleanup.job_id=renamed.job_id AND cleanup.kind='subscription.cleanup'
                 AND cleanup.parent_job_id=sub.job_id AND cleanup.subject_ref=sub.subject_ref
                 AND cleanup.owner_key=sub.owner_key AND json_extract(cleanup.input_json,'$.manifest.reason') IN ('refetch','upgrade'))
    WHERE sub.subject_ref=? AND sub.owner_key=? AND p.binding_id=?
      AND json_extract(p.input_json,'$.inputs.target_root_id')=?
      AND build.owner_key=sub.owner_key AND worker.owner_key=sub.owner_key AND worker.state='succeeded'
      AND p.kind='organize' AND a.state='confirmed'
      AND json_extract(a.after_json,'$.cloud_absolute')=1 AND json_extract(a.after_json,'$.target_root_id')='0'
      AND json_extract(a.after_json,'$.final')=1
"""


async def absolute_delivery_path(tx, item, entry):
    target = item["target"]
    row = await tx.fetchone(
        f"""SELECT relative_path FROM ({_ABSOLUTE_CLASSIFICATION})
            WHERE file_id=? AND parent_id=? AND name=? AND size=? AND sha1 IS ? LIMIT 1""",
        (
            item["subscription_id"],
            item["owner_key"],
            target["binding_id"],
            target["root_id"],
            entry["file_id"],
            entry["parent_id"],
            entry["name"],
            entry["size"],
            entry.get("sha1"),
        ),
    )
    return row[0] if row else None


async def absolute_destination_matches(drive, actual, path):
    directory = await relative_directory_names(drive, actual.binding_id, actual.parent_id, "0")
    return directory is not None and "/".join((*directory, actual.name)) == path


class InventoryStore:
    def __init__(self, db: Db | SqlTransaction):
        self.db = db

    async def inspect(self, subscription: dict, *, drive: MediaDrivePort | None = None, required: Collection[EpisodeKey] | None = None) -> InventoryView:
        target, media_type, tmdb_id = subscription["target"], subscription["media_type"], subscription["tmdb_id"]
        rows = await self.db.fetchall(
            f"""WITH RECURSIVE owned(file_id) AS (
                 SELECT ? UNION SELECT f.file_id FROM mw_cloud_files f JOIN owned p ON p.file_id=f.parent_id
                 WHERE f.binding_id=? AND f.is_dir=1 AND f.state='present'
                   AND substr(f.name,1,12)<>'_mw_staging_'
               ), classified AS ({_ABSOLUTE_CLASSIFICATION})
               SELECT ep.*,f.name,f.parent_id,f.size,f.sha1,f.pickcode,f.modified_at_ms,f.state,c.relative_path AS classified_path,
                      f.verified_at_ms AS current_verified_at_ms,m.evidence_json,
                      coalesce(json_extract(m.evidence_json,'$.organization.target'), e.metadata_json,
                        (SELECT json_extract(r.receipt_json,'$.target') FROM mw_operation_receipts r
                         WHERE r.binding_id=f.binding_id AND r.state='confirmed' AND r.kind IN ('transfer.promote','rapid.transfer')
                           AND json_extract(r.receipt_json,'$.target.file_id')=f.file_id
                         ORDER BY r.updated_at_ms DESC LIMIT 1)) AS expected_metadata
               FROM mw_episode_files ep JOIN mw_cloud_files f USING(binding_id,file_id)
               LEFT JOIN mw_media_matches m ON m.match_id=ep.match_id
               LEFT JOIN mw_analyses a USING(analysis_id)
               LEFT JOIN mw_snapshot_entries e ON e.snapshot_id=a.snapshot_id AND e.binding_id=m.binding_id AND e.file_id=m.file_id
               LEFT JOIN owned p ON p.file_id=f.parent_id
               LEFT JOIN classified c ON c.binding_id=f.binding_id AND c.file_id=f.file_id
                   AND c.parent_id=f.parent_id AND c.name=f.name AND c.size=f.size AND c.sha1 IS f.sha1
               WHERE ep.binding_id=? AND ep.media_type=? AND ep.tmdb_id=? AND f.is_dir=0
                 AND (p.file_id IS NOT NULL OR c.file_id IS NOT NULL)
               ORDER BY ep.season,ep.episode,ep.verified_at_ms DESC,ep.file_id""",
            (
                target["root_id"],
                target["binding_id"],
                subscription.get("subscription_id"),
                subscription.get("owner_key"),
                target["binding_id"],
                target["root_id"],
                target["binding_id"],
                media_type,
                tmdb_id,
            ),
        )
        policy = subscription["policy"]
        quality = policy.get("quality") or {}
        rules = SubscriptionQuality.model_validate(quality).at_revision(subscription.get("revision", 1))
        file_filter = policy.get("file_filter") or {}
        configured = file_filter.get("extensions")
        extensions = {"." + value for value in VIDEO_EXTENSIONS} if configured is None else frozenset(configured)
        satisfying, unverified, versions = {}, set(), {}
        ranks = {}
        unavailable = set()
        observations: dict[str, CloudEntry | None | Exception] = {}
        confirmed_parents: set[str] = set()
        excluded_ids = set(subscription.get("refetch_excluded_file_ids", ()))
        for row in rows:
            if row["file_id"] in excluded_ids:
                continue
            episode = EpisodeKey(media_type, tmdb_id, row["season"], row["episode"])
            if not episode_allowed(episode, subscription["selection"]) or required is not None and episode not in required:
                continue
            if not _current(row):
                unverified.add(episode)
                continue
            media = json.loads(row["evidence_json"] or "{}")
            quality_evidence = media.get("quality") or parse_media_name(row["name"]).quality
            size = row["size"]
            decision = evaluate_quality(MediaEvidence(row["name"], None, (episode,), quality_evidence, 1, ()), rules, size_bytes=size)
            minimum, maximum = file_filter.get("min_bytes"), file_filter.get("max_bytes")
            allowed = PurePosixPath(row["name"]).suffix.lower() in extensions and (minimum is None or size >= minimum) and (maximum is None or size <= maximum)
            fact = _inventory_fact(row)
            if drive is not None and (decision.allowed or "QUALITY_RESOLUTION_UNKNOWN" in decision.reason_codes) and allowed:
                actual = await _observed_file(drive, target, row, fact, observations, confirmed_parents)
                if isinstance(actual, Exception):
                    unavailable.add(episode)
                    continue
                if actual is None:
                    continue
                decision, allowed = _renamed_quality(actual, fact, episode, quality_evidence, rules, size, extensions, decision, allowed)
                fact.update({name: getattr(actual, name) for name in fact if name != "classified_path"})
            if "QUALITY_RESOLUTION_UNKNOWN" in decision.reason_codes:
                unverified.add(episode)
                continue
            displaced = _keep_best(episode, fact, decision, allowed, quality_evidence, rules, size, media_type == "movie", ranks, satisfying)
            if displaced is not None:
                versions.setdefault(episode, []).append(displaced)
        if unavailable - satisfying.keys():
            raise MediaWorkflowError("INVENTORY_UNAVAILABLE", "115 库存暂时无法核验", retryable=True)
        return InventoryView(satisfying, frozenset(unverified - satisfying.keys()), {key: tuple(values) for key, values in versions.items()})


def _inventory_fact(row) -> dict:
    fact = {name: row[name] for name in ("binding_id", "file_id", "parent_id", "name", "size", "sha1", "pickcode", "modified_at_ms")}
    if row["classified_path"]:
        fact["classified_path"] = row["classified_path"]
    return fact


async def _observed_file(
    drive: MediaDrivePort, target: dict, row, fact: dict, observations: dict[str, CloudEntry | None | Exception], confirmed_parents: set[str]
) -> CloudEntry | None | Exception:
    """Re-read an inventory file once per inspection; an exception value means it could not be checked now."""
    file_id = row["file_id"]
    if file_id not in observations:
        try:
            if row["classified_path"]:
                actual = await _matching_file(drive, target["binding_id"], fact)
                observations[file_id] = actual if actual and await absolute_destination_matches(drive, actual, row["classified_path"]) else None
            else:
                observations[file_id] = await _observe(drive, target, fact, confirmed_parents)
        except (MediaWorkflowError, OSError) as exc:
            observations[file_id] = exc
    return observations[file_id]


def _renamed_quality(actual: CloudEntry, fact: dict, episode: EpisodeKey, quality_evidence: dict, rules, size, extensions, decision, allowed):
    """A file renamed since it was indexed is judged again by its current name; returns (decision, allowed)."""
    if actual.name == fact["name"]:
        return decision, allowed
    return (
        evaluate_quality(MediaEvidence(actual.name, None, (episode,), quality_evidence, 1, ()), rules, size_bytes=size),
        PurePosixPath(actual.name).suffix.lower() in extensions,
    )


def _keep_best(
    episode: EpisodeKey,
    fact: dict,
    decision,
    allowed: bool,
    quality_evidence: dict,
    rules,
    size,
    movie: bool,
    ranks: dict,
    satisfying: dict[EpisodeKey, dict],
) -> dict | None:
    """Keep the best-ranked satisfying file per episode; return the fact to list as another version, if any."""
    if decision.allowed and allowed:
        rank = quality_order(decision.rank_components, rules, size=size, movie=movie)
        if episode not in ranks or rank > ranks[episode]:
            ranks[episode] = rank
            previous = satisfying.get(episode)
            satisfying[episode] = {**fact, "quality": quality_evidence}
            if previous is None:
                return None
            return {name: value for name, value in previous.items() if name != "quality"}
    return fact


async def _matching_file(drive: MediaDrivePort, binding: str, expected: dict) -> CloudEntry | None:
    file_id = expected["file_id"]
    try:
        actual = await drive.stat(binding, file_id)
    except MediaWorkflowError as exc:
        if exc.code == "NOT_FOUND":
            return None
        raise
    if (actual.binding_id, actual.file_id) != (binding, file_id):
        raise MediaWorkflowError("UPSTREAM_ERROR", "115 返回的文件身份与请求不一致")
    if actual.is_dir or actual.size != expected["size"]:
        return None
    if expected["sha1"]:
        if not actual.sha1:
            raise MediaWorkflowError("UPSTREAM_ERROR", "115 未返回可核验的文件摘要")
        if actual.sha1.casefold() != expected["sha1"].casefold():
            return None
    elif (actual.name, actual.modified_at_ms) != (expected["name"], expected["modified_at_ms"]):
        return None
    return actual


async def _within_root(drive: MediaDrivePort, actual: CloudEntry, root: str) -> bool | None:
    parent = actual.parent_id
    if parent == root:
        return True
    seen = {actual.file_id}
    for _ in range(128):
        if parent == "0":
            return parent == root
        if parent in seen:
            break
        seen.add(parent)
        try:
            directory = await drive.stat(actual.binding_id, parent)
        except MediaWorkflowError as exc:
            if exc.code in {"NOT_FOUND", "UPSTREAM_ERROR"}:
                return None
            raise
        if (directory.binding_id, directory.file_id, directory.is_dir) != (actual.binding_id, parent, True):
            break
        if parent == root:
            return True
        parent = directory.parent_id
    return None


async def _observe(drive: MediaDrivePort, target: dict, expected: dict, confirmed_parents: set[str]) -> CloudEntry | None:
    binding, root = target["binding_id"], target["root_id"]
    actual = await _matching_file(drive, binding, expected)
    if actual is None or actual.parent_id in confirmed_parents:
        return actual
    if await _within_root(drive, actual, root) is not True:
        # A broken or out-of-scope path can be an old location read during a file move.
        actual = await _matching_file(drive, binding, expected)
        if actual is None:
            return None
        within = await _within_root(drive, actual, root)
        if within is None:
            raise MediaWorkflowError("INVENTORY_UNAVAILABLE", "115 文件父目录归属暂时无法核验", retryable=True)
        if not within:
            return None
    confirmed_parents.add(actual.parent_id)
    return actual


def _current(row) -> bool:
    timestamp = row["current_verified_at_ms"]
    if row["state"] != "present" or timestamp is None or timestamp < row["verified_at_ms"]:
        return False
    same_verification_time = timestamp == row["verified_at_ms"]
    if not row["expected_metadata"]:
        return same_verification_time
    expected = json.loads(row["expected_metadata"])
    same_content = row["size"] == expected.get("size") and row["sha1"] == expected.get("sha1")
    if same_verification_time and row["match_id"] is None and row["sha1"]:
        # The receipt identifies the transferred content. The current parent is checked separately.
        return same_content
    return (
        same_content
        and (same_verification_time or bool(row["sha1"]))
        and all(row[field] == expected.get(field) for field in ("parent_id", "name"))
        and ("modified_at_ms" not in expected or row["modified_at_ms"] == expected["modified_at_ms"])
    )
