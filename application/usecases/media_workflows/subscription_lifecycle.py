"""Durable subscription cleanup and scoped re-search of existing episodes."""

import json
from dataclasses import asdict
from pathlib import Path, PurePosixPath
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.media_workflows.directory_actions import _digest
from application.usecases.media_workflows.subscriptions import _config
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey
from domain.media_workflows.models import CommandContext, JobCommand, MediaEvidence
from domain.media_workflows.policies import evaluate_quality
from services.media_workflows.config import SubscriptionQuality
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.library.parser import parse_media_name
from services.media_workflows.search.selector import episode_allowed, quality_order
from services.media_workflows.subscriptions.inventory import _within_root, absolute_delivery_path, absolute_destination_matches
from services.media_workflows.subscriptions.refetch import RefetchRenames
from services.media_workflows.subscriptions.selection import normalize_selection

KIND = "subscription.cleanup"
_FENCE = {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}


async def _shared(tx, subscription_id, action):
    before = action["before"]
    field, value = ("artifact_id", before["artifact_id"]) if action["kind"] == "strm" else ("file_id", before["file_id"])
    return (
        await tx.fetchone(
            f"""SELECT 1 FROM mw_subscription_items WHERE subscription_id<>? AND binding_id=? AND {field}=?
            UNION ALL SELECT 1 FROM mw_subscription_deliveries WHERE subscription_id<>? AND binding_id=? AND {field}=? LIMIT 1""",
            (subscription_id, action["binding_id"], value, subscription_id, action["binding_id"], value),
        )
        is not None
    )


async def assert_claimable_in(tx, subscription_id, files, artifact_ids):
    targets = {(file["binding_id"], file["file_id"]) for file in files}
    if not targets:
        return
    records = await tx.fetchall(
        """SELECT json_extract(s.checkpoint_json,'$.binding_id') AS binding_id,json_extract(s.checkpoint_json,'$.file_id') AS file_id,
                  json_extract(s.checkpoint_json,'$.artifact_id') AS artifact_id FROM mw_job_steps s JOIN mw_jobs j USING(job_id)
           WHERE j.kind='subscription.cleanup' AND j.subject_ref<>? AND s.step_key GLOB 'cleanup_claim:*'
             AND (j.state NOT IN ('succeeded','partial_success','failed','cancelled') OR
               EXISTS(SELECT 1 FROM mw_cloud_files f WHERE f.binding_id=json_extract(s.checkpoint_json,'$.binding_id')
                 AND f.file_id=json_extract(s.checkpoint_json,'$.file_id') AND f.state='missing') OR
               EXISTS(SELECT 1 FROM mw_artifacts a WHERE a.artifact_id=json_extract(s.checkpoint_json,'$.artifact_id') AND a.state='revoked'))""",
        (subscription_id,),
    )
    for row in records:
        if (row["binding_id"], row["file_id"]) in targets and (not row["artifact_id"] or row["artifact_id"] in artifact_ids):
            raise MediaWorkflowError("INVENTORY_UNAVAILABLE", "订阅文件清理中，等待重新核验", retryable=True)


def quality_rank(file, policy, *, media_type=None):
    evidence = MediaEvidence(file["name"], None, (), file.get("quality") or parse_media_name(file["name"]).quality, 1, ())
    components = evaluate_quality(evidence, policy, size_bytes=file.get("size")).rank_components
    return quality_order(components, policy, size=file.get("size"), movie=media_type == "movie")


async def _delivered_files(tx, item):
    rows = await tx.fetchall(
        """SELECT d.*,f.state,a.state AS artifact_state,a.relative_path,a.content_sha256,a.revision AS artifact_revision,
                  p.profile_id,p.output_root FROM mw_subscription_deliveries d
           JOIN mw_cloud_files f USING(binding_id,file_id) LEFT JOIN mw_artifacts a ON a.artifact_id=d.artifact_id
           LEFT JOIN mw_strm_profiles p ON p.profile_id=a.profile_id WHERE d.subscription_id=?
           ORDER BY d.binding_id,d.file_id,d.season,d.episode""",
        (item["subscription_id"],),
    )
    files = {}
    for row in rows:
        files.setdefault((row["binding_id"], row["file_id"]), []).append(row)
    return files


async def _owned_artifacts(tx, item, files, *, track_unlisted):
    """Committed STRM files the subscription's runs generated, by cloud file. With ``track_unlisted`` a cloud file that only
    has an artifact is also added to ``files``."""
    artifacts = await tx.fetchall(
        """SELECT a.artifact_id,a.binding_id,a.file_id,a.relative_path,a.content_sha256,a.revision AS artifact_revision,p.profile_id,p.output_root
           FROM mw_artifacts a JOIN mw_strm_profiles p USING(profile_id) JOIN mw_operation_receipts r ON r.operation_key=a.operation_key
           JOIN mw_jobs child ON child.job_id=r.job_id JOIN mw_jobs parent ON parent.job_id=child.parent_job_id
           WHERE parent.kind='subscription.run' AND parent.subject_ref=? AND parent.owner_key=?
             AND child.kind='strm.generate' AND r.state='confirmed' AND a.state='committed' ORDER BY a.artifact_id""",
        (item["subscription_id"], item["owner_key"]),
    )
    owned = {}
    for artifact in artifacts:
        owned.setdefault((artifact["binding_id"], artifact["file_id"]), []).append(artifact)
        if track_unlisted:
            files.setdefault((artifact["binding_id"], artifact["file_id"]), [])
    return owned


def _delete_flags(policy, binding, cloud, strm):
    default_cloud, default_strm = policy.archive_for(binding) if policy is not None else (False, False)
    return (default_cloud if cloud is None else cloud), (default_strm if strm is None else strm)


def _replacements_qualify(deliveries, replacements, binding, file_id, old_rank, quality, media_type, replace_equal):
    """Every episode of the file has a replacement on the same binding that is a different file and, unless equal quality
    may replace, ranks higher."""
    if not deliveries or (not replace_equal and not any(old_rank)):
        return False
    return all(
        (new := replacements.get((entry["season"], entry["episode"])))
        and new["binding_id"] == binding
        and new["file_id"] != file_id
        and (replace_equal or quality_rank(new, quality, media_type=media_type) > old_rank)
        for entry in deliveries
    )


async def _entry_guards(tx, binding, deliveries, replacements):
    guards = {}
    for entry in deliveries:
        new = replacements[entry["season"], entry["episode"]]
        replacement = {key: new.get(key) for key in ("binding_id", "file_id", "parent_id", "name", "size", "sha1", "modified_at_ms")}
        guard = {"before": {**replacement, "is_dir": False}}
        if artifact_id := new.get("required_artifact_id"):
            artifact = await tx.fetchone(
                """SELECT a.artifact_id,a.content_sha256,a.relative_path,p.output_root FROM mw_artifacts a
                   JOIN mw_strm_profiles p USING(profile_id) WHERE a.artifact_id=? AND a.binding_id=? AND a.file_id=? AND a.state='committed'""",
                (artifact_id, binding, new["file_id"]),
            )
            if artifact is None:
                break
            guard["artifact"] = dict(artifact)
        guards[new["file_id"]] = guard
    return guards


async def _replacement_guards(tx, item, quality, binding, file_id, deliveries, identity, replacements, replace_equal):
    """(identity, guards) when the file may be replaced; None when any of its episodes lacks a qualifying replacement."""
    row = deliveries[0] if deliveries else None
    baseline = (item.get("upgrade_baseline") or {}).get(f"{row['season']}:{row['episode']}") if row else None
    if baseline and all(baseline.get(key) == identity.get(key) for key in ("binding_id", "file_id", "parent_id", "name", "size", "sha1")):
        identity = {**identity, "quality": baseline.get("quality") or identity.get("quality")}
    old_rank = quality_rank(identity, quality, media_type=item["media_type"])
    if not _replacements_qualify(deliveries, replacements, binding, file_id, old_rank, quality, item["media_type"], replace_equal):
        return None
    guards = await _entry_guards(tx, binding, deliveries, replacements)
    if len(guards) != len({replacements[entry["season"], entry["episode"]]["file_id"] for entry in deliveries}):
        return None
    return identity, guards


def _strm_actions(binding, file_id, owned, guards):
    return [
        {
            "kind": "strm",
            "binding_id": binding,
            "file_id": file_id,
            "replacements": list(guards.values()),
            "profile": {"profile_id": entry["profile_id"], "binding_id": binding, "output_root": entry["output_root"]},
            "before": {
                "artifact_id": entry["artifact_id"],
                "relative_path": entry["relative_path"],
                "content_sha256": entry["content_sha256"],
                "revision": entry["artifact_revision"],
            },
        }
        for entry in owned
    ]


async def _cloud_action(tx, item, binding, file_id, identity, guards):
    path = await absolute_delivery_path(tx, item, identity) if binding == item["target"]["binding_id"] else None
    return {
        "kind": "cloud",
        "binding_id": binding,
        "file_id": file_id,
        "before": {key: identity[key] for key in ("binding_id", "file_id", "parent_id", "name", "is_dir", "size", "sha1", "modified_at_ms")},
        "replacements": list(guards.values()),
        **({"absolute_path": path} if path else {}),
    }


async def _file_actions(tx, item, binding, file_id, deliveries, flags, owned, quality, replacements, replace_equal):
    """Cleanup actions for one delivered cloud file: its owned STRM files, then the cloud file itself."""
    delete_cloud, delete_strm = flags
    row = deliveries[0] if deliveries else None
    identity = {**json.loads(row["identity_json"]), "is_dir": False} if row else None
    guards = {}
    if replacements is not None:
        replaced = await _replacement_guards(tx, item, quality, binding, file_id, deliveries, identity, replacements, replace_equal)
        if replaced is None:
            return []
        identity, guards = replaced
    actions = _strm_actions(binding, file_id, owned, guards) if delete_strm else []
    if delete_cloud and row and row["state"] == "present":
        actions.append(await _cloud_action(tx, item, binding, file_id, identity, guards))
    return actions


async def _restored_artifacts(tx, file, original, renamed, strm_profile, strm_suffix):
    if not (file.get("required_artifact_id") and strm_profile):
        return []
    artifact = await tx.fetchone("SELECT * FROM mw_artifacts WHERE artifact_id=?", (file["required_artifact_id"],))
    destination = artifact["relative_path"]
    path = PurePosixPath(destination)
    if strm_profile["mode"] == "organized" and strm_suffix and path.stem.endswith(strm_suffix):
        destination = path.with_name(path.stem[: -len(strm_suffix)] + path.suffix).as_posix()
    elif renamed:
        from services.media_workflows.strm.generator import raw_relative_path

        destination = (
            path.parent / raw_relative_path(original, strm_profile.get("raw_account_label") if not strm_profile.get("simple_naming", True) else None)
        ).as_posix()
    if destination != artifact["relative_path"]:
        return [{"artifact_id": artifact["artifact_id"], "relative_path": destination, "profile": strm_profile}]
    return []


async def _restore_for(tx, file, actions, refetch_job_id, strm_profile, strm_suffix):
    """How a refetched file gets its original name back; None when it keeps the name it arrived with."""
    rename = await tx.fetchone(
        """SELECT r.intent_json FROM mw_operation_receipts r JOIN mw_jobs j ON j.job_id=r.job_id
           WHERE r.kind='refetch.rename' AND r.state='confirmed' AND j.kind='transfer.execute' AND j.parent_job_id=?
           AND r.binding_id=? AND json_extract(r.receipt_json,'$.entry.file_id')=?
           ORDER BY r.updated_at_ms DESC LIMIT 1""",
        (refetch_job_id, file["binding_id"], file["file_id"]),
    )
    organized = await tx.fetchone(
        """SELECT json_extract(replacement.value,'$.target.relative_path') AS relative_path,
                  json_extract(replacement.value,'$.old_files') AS old_files
           FROM mw_plans p JOIN mw_jobs j ON j.job_id=p.job_id
           JOIN mw_jobs worker ON worker.kind='plan.execute' AND worker.dedupe_key='plan.execute:'||p.plan_id
           JOIN json_each(p.input_json,'$.inputs.replacements') replacement
           JOIN mw_plan_actions a ON a.plan_id=p.plan_id AND a.action_id=json_extract(replacement.value,'$.new_action_id')
           JOIN mw_operation_receipts r ON r.operation_key=a.operation_key
           WHERE j.parent_job_id=? AND p.binding_id=? AND worker.state='succeeded'
             AND json_extract(replacement.value,'$.defer_cleanup')=1 AND r.state='confirmed' AND r.job_id=worker.job_id
             AND json_extract(r.receipt_json,'$.entry.file_id')=? LIMIT 1""",
        (refetch_job_id, file["binding_id"], file["file_id"]),
    )
    original = PurePosixPath(organized["relative_path"]).name if organized else json.loads(rename[0])["before"]["name"] if rename else file["name"]
    occupied = [old["file_id"] for old in json.loads(organized["old_files"]) if old["name"] == original] if organized else []
    authorized = {action["file_id"] for action in actions if action["kind"] == "cloud"}
    if not set(occupied) <= authorized:
        # A classified filename can belong to an unowned or shared version.
        # Keep the new version under its independent name in that case.
        return None
    artifacts = await _restored_artifacts(tx, file, original, bool(rename or organized), strm_profile, strm_suffix)
    if rename or organized or artifacts:
        return {"before": {**file, "is_dir": False}, "name": original, "artifacts": artifacts, "requires_removed": occupied}
    return None


async def _restores(tx, actions, replacements, refetch_job_id, strm_profile, strm_suffix):
    restores = []
    for file in {value["file_id"]: value for value in replacements.values()}.values():
        if (restore := await _restore_for(tx, file, actions, refetch_job_id, strm_profile, strm_suffix)) is not None:
            restores.append(restore)
    return restores


async def freeze_cleanup(
    tx,
    item,
    *,
    cloud=None,
    strm=None,
    policy=None,
    replacements=None,
    replace_equal=False,
    eligible_file_ids=None,
    strm_profile=None,
    strm_suffix=None,
    refetch_job_id=None,
):
    files = await _delivered_files(tx, item)
    owned_artifacts = await _owned_artifacts(tx, item, files, track_unlisted=replacements is None) if strm is not False else {}
    quality = SubscriptionQuality.model_validate(item["policy"]["quality"]).at_revision(item["revision"])
    actions = []
    for (binding, file_id), deliveries in files.items():
        if eligible_file_ids is not None and file_id not in eligible_file_ids:
            continue
        flags = _delete_flags(policy, binding, cloud, strm)
        if any(flags):
            owned = owned_artifacts.get((binding, file_id), [])
            actions += await _file_actions(tx, item, binding, file_id, deliveries, flags, owned, quality, replacements, replace_equal)
    restores = await _restores(tx, actions, replacements, refetch_job_id, strm_profile, strm_suffix) if replacements is not None and refetch_job_id else []
    return {
        "subscription_id": item["subscription_id"],
        "target": item["target"],
        "actions": actions,
        "restores": restores,
        "reason": "refetch" if replace_equal else "upgrade" if replacements is not None else "archive",
    }


async def enqueue_cleanup(tx, jobs, context, revision, manifest, *, dedupe, parent=None):
    return await jobs.create_in(
        tx, JobCommand(KIND, manifest["subscription_id"], dedupe, {"manifest": manifest}, revision, LIBRARY_OWNER, context, parent_job_id=parent)
    )


def _refetch_selection(item, season, episode, seasons_episodes):
    if seasons_episodes is not None and (season is not None or episode is not None):
        raise MediaWorkflowError("VALIDATION_ERROR", "请选择单季集或多季集重找范围")
    if item["media_type"] == "movie":
        if episode is not None or season not in (None, 1) or seasons_episodes not in (None, {"seasons": [1], "episodes": {"1": "all"}}):
            raise MediaWorkflowError("VALIDATION_ERROR", "电影重找不接受剧集选区")
        return normalize_selection("movie", {})
    if seasons_episodes is None:
        if type(season) is not int or season < 0 or (episode is not None and (type(episode) is not int or episode < 1)):
            raise MediaWorkflowError("VALIDATION_ERROR", "剧集重找需要季集范围")
        seasons_episodes = {"seasons": [season], "episodes": {str(season): "all" if episode is None else [episode]}}
    seasons, selected = seasons_episodes["seasons"], seasons_episodes["episodes"]
    if not seasons or len(seasons) != len(set(seasons)) or set(selected) != {str(value) for value in seasons}:
        raise MediaWorkflowError("VALIDATION_ERROR", "重找季集范围不完整或重复")
    original = item["selection"]
    ranges = {}
    for number in seasons:
        if (original["mode"] == "explicit" and number not in original["seasons"]) or (number == 0 and not original["include_specials"]):
            raise MediaWorkflowError("VALIDATION_ERROR", "重找季集超出该订阅的选集")
        episodes = selected[str(number)]
        if episodes == "all":
            ranges[str(number)] = original.get("episode_ranges", {}).get(str(number), {})
        else:
            if not episodes or any(not episode_allowed(EpisodeKey("tv", item["tmdb_id"], number, value), original) for value in episodes):
                raise MediaWorkflowError("VALIDATION_ERROR", "重找季集超出该订阅的选集")
            minimum, maximum = min(episodes), max(episodes)
            requested = set(episodes)
            if maximum - minimum + 1 - len(requested) > 5000:
                raise MediaWorkflowError("VALIDATION_ERROR", "重找集号范围过大")
            ranges[str(number)] = {
                "min_episode": minimum,
                "max_episode": maximum,
                "exclude_episodes": [value for value in range(minimum, maximum + 1) if value not in requested],
            }
    return normalize_selection("tv", {"mode": "explicit", "seasons": seasons, "episode_ranges": ranges})


class SubscriptionLifecycle:
    def __init__(self, commands, directory, writer, grants):
        self.commands, self.directory, self.writer, self.grants = commands, directory, writer, grants
        self.db, self.store, self.jobs = commands.db, commands.store, commands.jobs

    async def expire_inactive(self, now_ms):
        async with self.db.transaction() as tx:
            if (await tx.fetchone("SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1"))[0]:
                return 0
            revision, config = await _config(tx)
            policy = config.subscription_defaults.cleanup
            if policy.inactive_days is None:
                return 0
            rows = await tx.fetchall(
                """SELECT subscription_id FROM mw_subscriptions s WHERE owner_key=? AND lifecycle IN ('active','paused')
                   AND CASE WHEN created_origin='import' THEN last_saved_at_ms
                       ELSE max(coalesce(last_saved_at_ms,created_at_ms),created_at_ms) END<=?
                   AND NOT EXISTS(SELECT 1 FROM mw_jobs j WHERE j.subject_ref=s.subscription_id
                     AND j.kind='subscription.run' AND j.state NOT IN ('succeeded','partial_success','failed','cancelled'))
                   ORDER BY coalesce(last_saved_at_ms,created_at_ms),subscription_id LIMIT 100""",
                (LIBRARY_OWNER, now_ms - policy.inactive_days * 86_400_000),
            )
            backend = await tx.fetchone("SELECT runtime_instance_id FROM mw_runtime_control WHERE singleton=1")
            for row in rows:
                subscription_id = row["subscription_id"]
                item = await self.store.get(subscription_id, LIBRARY_OWNER, tx=tx)
                context = CommandContext("system:subscription-retention", "system", uuid4().hex, uuid4().hex, "native:" + backend[0])
                await tx.execute(
                    "UPDATE mw_subscriptions SET lifecycle='archived',revision=revision+1,updated_at_ms=? WHERE subscription_id=?", (now_ms, subscription_id)
                )
                await self.commands._schedule(tx, subscription_id, {**item, "lifecycle": "archived"})
                updated = await self.store.get(subscription_id, LIBRARY_OWNER, tx=tx)
                await self.commands._event(tx, context, updated, change="archived")
                plan = await freeze_cleanup(tx, item, policy=policy)
                if plan["actions"]:
                    await enqueue_cleanup(tx, self.jobs, context, revision, plan, dedupe=f"archive:{subscription_id}:{updated['revision']}")
        return len(rows)

    async def preview(self, context, key, subscription_id, revision, *, cloud=None, strm=None):
        async def command(tx):
            item = await self.store.get(subscription_id, LIBRARY_OWNER, tx=tx)
            self.store.revision(item, revision)
            _, config = await _config(tx)
            policy = config.subscription_defaults.cleanup
            plan = await freeze_cleanup(tx, item, policy=policy, cloud=cloud, strm=strm)
            preview_id = uuid4().hex
            expires = self.jobs.clock() + 900_000
            await tx.execute(
                "INSERT INTO mw_subscription_cleanup_previews VALUES(?,?,?,?,?,?)",
                (preview_id, subscription_id, context.actor_key, revision, json.dumps(plan), expires),
            )
            return 200, {**plan, "preview_id": preview_id, "digest": _digest(plan), "expires_at_ms": expires, "revision": revision}

        return await self.commands.requests.execute(
            context.actor_key,
            "subscription.cleanup.preview",
            key,
            {
                "subscription_id": subscription_id,
                "revision": revision,
                "cloud": cloud,
                "strm": strm,
            },
            command,
        )

    async def confirm(self, context, key, subscription_id, preview_id, digest):
        async def command(tx):
            row = await tx.fetchone(
                "SELECT * FROM mw_subscription_cleanup_previews WHERE preview_id=? AND subscription_id=? AND actor_key=?",
                (preview_id, subscription_id, context.actor_key),
            )
            if row is None:
                raise MediaWorkflowError("NOT_FOUND", "订阅清理预览不存在")
            plan = json.loads(row["manifest_json"])
            if _digest(plan) != digest or self.jobs.clock() >= row["expires_at_ms"]:
                raise MediaWorkflowError("PLAN_STALE", "订阅清理预览已变更或过期")
            item = await self.store.get(subscription_id, LIBRARY_OWNER, tx=tx)
            self.store.revision(item, row["revision"])
            if item["lifecycle"] != "archived":
                raise MediaWorkflowError("INVALID_STATE", "执行清理前请先归档订阅并重新预览")
            revision, _ = await _config(tx)
            receipt = await enqueue_cleanup(tx, self.jobs, context, revision, plan, dedupe=f"confirm:{preview_id}")
            return 202, asdict(receipt)

        return await self.commands.requests.execute(
            context.actor_key, "subscription.cleanup.confirm", key, {"subscription_id": subscription_id, "preview_id": preview_id, "digest": digest}, command
        )

    async def refetch(self, context, key, subscription_id, revision, *, season=None, episode=None, seasons_episodes=None):
        async def command(tx):
            item = await self.store.get(subscription_id, LIBRARY_OWNER, tx=tx, private=True)
            self.store.revision(item, revision)
            if item["lifecycle"] == "archived":
                raise MediaWorkflowError("INVALID_STATE", "已归档订阅不可重找")
            if await self.store.active_run_in(tx, subscription_id, LIBRARY_OWNER):
                raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "订阅已有活动运行")
            selection = _refetch_selection(item, season, episode, seasons_episodes)
            rows = await tx.fetchall(
                """SELECT file_id,season,episode FROM mw_episode_files WHERE binding_id=? AND media_type=? AND tmdb_id=? ORDER BY file_id""",
                (item["target"]["binding_id"], item["media_type"], item["tmdb_id"]),
            )
            excluded = sorted(
                {row["file_id"] for row in rows if episode_allowed(EpisodeKey(item["media_type"], item["tmdb_id"], row["season"], row["episode"]), selection)}
            )
            previous_files = await tx.fetchall(
                """SELECT identity_json FROM mw_subscription_deliveries WHERE subscription_id=?
                   AND binding_id=? AND file_id IN (SELECT value FROM json_each(?))""",
                (subscription_id, item["target"]["binding_id"], json.dumps(excluded)),
            )
            receipt = await self.commands._run_in(
                tx,
                {**item, "selection": selection, "refetch_replacements": [json.loads(row[0]) for row in previous_files]},
                *await _config(tx),
                context,
                refetch={"season": season, "episode": episode, "seasons_episodes": seasons_episodes, "excluded_file_ids": excluded, "replace_existing": True},
            )
            return 202, asdict(receipt)

        return await self.commands.requests.execute(
            context.actor_key,
            "subscription.refetch",
            key,
            {"subscription_id": subscription_id, "revision": revision, "season": season, "episode": episode, "seasons_episodes": seasons_episodes},
            command,
        )

    async def _cloud(self, execution, action, key):
        before = action["before"]
        binding = action["binding_id"]
        intent = {"operation": "delete", "binding_id": binding, "before": before, "after": None, "source_tree": []}
        receipt = await self.directory.receipts.get(key)
        if receipt and receipt["state"] in {"unknown", "dispatched"}:
            return await self.directory._reconcile(execution, key, intent)
        if receipt and receipt["state"] == "rejected":
            raise MediaWorkflowError(receipt["receipt"]["error_code"], "网盘拒绝清理该文件")
        await self.directory._verify_binding(binding)
        await self.directory._preflight(intent, intent, [])
        target = execution.job["input"]["manifest"]["target"]
        actual = await self.directory._stat(binding, action["file_id"])
        path = action.get("absolute_path")
        in_scope = (
            await absolute_destination_matches(self.directory.drive, actual, path)
            if path
            else await _within_root(self.directory.drive, actual, target["root_id"])
        )
        if binding != target["binding_id"] or in_scope is not True:
            raise MediaWorkflowError("PLAN_STALE", "待清理文件已离开订阅目录")
        async with self.db.transaction() as tx:
            if await _shared(tx, execution.job["subject_ref"], action):
                return {"shared": True}
            await self.jobs.checkpoint_in(tx, execution.claim, key, {"state": "running"})
            await self.directory.receipts.prepare_in(tx, key, execution.claim.job_id, key, "subscription.delete", intent, _digest(intent))
        await self.directory.receipts.mark_dispatched(execution.claim, key)
        try:
            await self.directory._dispatch(intent, key)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE:
                raise
            if exc.code in {"ACTION_NOT_SUPPORTED", "VALIDATION_ERROR"}:
                await self.directory.receipts.reject(execution.claim, key, exc.code)
                raise
        except OSError:
            pass
        return await self.directory._reconcile(execution, key, intent)

    async def handle(self, execution):
        manifest = execution.job["input"]["manifest"]
        result = {"deleted": 0, "shared": 0, "errors": []}
        for index, action in enumerate(manifest["actions"]):
            if (outcome := await self._apply_action(execution, manifest, index, action, result)) is not None:
                return outcome
        if result["errors"]:
            return JobOutcome("partial_success" if result["deleted"] else "failed", result, code=result["errors"][0]["code"])
        for index, restore in enumerate(manifest.get("restores", [])):
            try:
                if await self._original_name_taken(restore):
                    result["retained_names"] = result.get("retained_names", 0) + 1
                    continue
                await self._restore_name(execution, restore, index)
            except MediaWorkflowError as exc:
                if exc.code in _FENCE:
                    raise
                state = "reconciling" if await self.jobs.has_unresolved(execution.claim) else "partial_success"
                return JobOutcome(state, result, code=exc.code)
        return JobOutcome("succeeded", result)

    async def _apply_action(self, execution, manifest, index, action, result):
        """Remove one frozen target and count it in ``result``; a returned JobOutcome ends the run."""
        key = f"{execution.claim.job_id}:remove:{index}"
        receipt = await self.directory.receipts.get(key)
        if receipt and receipt["state"] == "confirmed":
            result["deleted"] += 1
            return None
        fresh = not receipt or receipt["state"] == "prepared"
        if fresh and await self._claim_or_share(execution, manifest, index, action):
            result["shared"] += 1
            return None
        try:
            if fresh:
                await self._verify_replacements(action)
            if action["kind"] == "strm":
                observed = await self.writer.remove(execution.claim, action["profile"], action["file_id"], action["before"], key, self.grants)
            else:
                observed = await self._cloud(execution, action, key)
            if observed is None:
                return JobOutcome("reconciling", result, code="OPERATION_OUTCOME_UNKNOWN")
            result["shared" if observed.get("shared") else "deleted"] += 1
        except MediaWorkflowError as exc:
            if exc.code in _FENCE:
                raise
            if await self.jobs.has_unresolved(execution.claim):
                return JobOutcome("reconciling", result, code="OPERATION_OUTCOME_UNKNOWN")
            result["errors"].append({"index": index, "code": exc.code})
        return None

    async def _claim_or_share(self, execution, manifest, index, action):
        """True when another subscription still uses the target; otherwise record the claim other cleanups check."""
        async with self.db.transaction() as tx:
            if await _shared(tx, manifest["subscription_id"], action):
                return True
            await self.jobs.checkpoint_in(
                tx,
                execution.claim,
                f"cleanup_claim:{index}",
                {"binding_id": action["binding_id"], "file_id": action["file_id"], "artifact_id": action["before"].get("artifact_id")},
            )
        return False

    async def _verify_replacements(self, action):
        """Each replacement, and its committed STRM file, must still be what the cleanup was frozen against."""
        for replacement in action.get("replacements", []):
            await self.directory._preflight({"operation": "delete", "binding_id": action["binding_id"]}, {"before": replacement["before"], "after": None}, [])
            if artifact := replacement.get("artifact"):
                current = await self.db.fetchone("SELECT state,content_sha256 FROM mw_artifacts WHERE artifact_id=?", (artifact["artifact_id"],))
                observed = self.writer.inspect(Path(artifact["output_root"]), artifact["relative_path"])
                if (
                    current is None
                    or current["state"] != "committed"
                    or not observed
                    or observed.digest != current["content_sha256"]
                    or observed.digest != artifact["content_sha256"]
                ):
                    raise MediaWorkflowError("PLAN_STALE", "升级后的 STRM 已改变，保留旧版本")

    async def _original_name_taken(self, restore):
        """True when a file the restore needs removed is still on the drive. Every listed file is checked."""
        taken = False
        for file_id in restore.get("requires_removed", []):
            try:
                await self.directory.drive.stat(restore["before"]["binding_id"], file_id)
            except MediaWorkflowError as exc:
                if exc.code != "NOT_FOUND":
                    raise
            else:
                taken = True
        return taken

    async def _restore_name(self, execution, restore, index):
        from application.usecases.media_workflows.transfer_jobs import read_entry

        key = f"{execution.claim.job_id}:restore:{index}"
        before = restore["before"]
        entry = read_entry(
            {name: before.get(name) for name in ("binding_id", "file_id", "parent_id", "name", "is_dir", "size", "sha1", "pickcode", "modified_at_ms")}
        )
        renames = RefetchRenames(self.db, self.jobs, self.directory.receipts, self.directory.drive)
        if entry.name != restore["name"]:
            expected = await renames.rename(execution.claim, key, entry, restore["name"])
            current = await self.directory.drive.stat(expected.binding_id, expected.file_id)
            if not renames.matches(current, renames.identity(expected)):
                raise MediaWorkflowError("PLAN_STALE", "重找的新文件在重命名后发生变化")
        else:
            current = await self.directory.drive.stat(entry.binding_id, entry.file_id)
            if not renames.matches(current, before):
                raise MediaWorkflowError("PLAN_STALE", "重找的新文件身份已变化")
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim)
            await tx.execute(
                "UPDATE mw_subscription_deliveries SET identity_json=? WHERE subscription_id=? AND binding_id=? AND file_id=?",
                (
                    json.dumps({**renames.identity(current), "quality": before.get("quality")}),
                    execution.job["subject_ref"],
                    current.binding_id,
                    current.file_id,
                ),
            )
            await tx.execute(
                "UPDATE mw_cloud_files SET verified_at_ms=? WHERE binding_id=? AND file_id=?", (self.jobs.clock(), current.binding_id, current.file_id)
            )
            await tx.execute(
                "UPDATE mw_episode_files SET verified_at_ms=? WHERE binding_id=? AND file_id=?", (self.jobs.clock(), current.binding_id, current.file_id)
            )
            from services.media_workflows.stores.analysis import AnalysisStore

            analyses = AnalysisStore(self.db, self.jobs)
            rows = await tx.fetchall(
                """SELECT DISTINCT m.analysis_id,m.match_id FROM mw_media_matches m JOIN mw_episode_files e USING(match_id)
                   WHERE e.binding_id=? AND e.file_id=?""",
                (current.binding_id, current.file_id),
            )
            for row in rows:
                await analyses.record_organization_in(tx, row["analysis_id"], row["match_id"], "confirmed", renames.identity(current))
        for artifact in restore["artifacts"]:
            await self.writer.write(
                execution.claim, artifact["profile"], current.file_id, artifact["relative_path"], operation_key=key + ":strm:" + artifact["artifact_id"]
            )

    async def control(self, execution):
        rows = await self.db.fetchall(
            "SELECT kind,operation_key,intent_json FROM mw_operation_receipts WHERE job_id=? AND state IN ('unknown','dispatched')", (execution.claim.job_id,)
        )
        for row in rows:
            if row["kind"] in {"remove_strm", "write_strm", "relocate_strm"}:
                await self.writer.reconcile(execution.claim)
            elif row["kind"] == "refetch.rename":
                try:
                    await RefetchRenames(self.db, self.jobs, self.directory.receipts, self.directory.drive).reconcile(
                        execution.claim, row["operation_key"], json.loads(row["intent_json"])
                    )
                except MediaWorkflowError as exc:
                    if exc.code != "OPERATION_OUTCOME_UNKNOWN":
                        raise
            else:
                await self.directory._reconcile(execution, row["operation_key"], json.loads(row["intent_json"]))
        if await self.jobs.has_unresolved(execution.claim):
            return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
        if execution.job["state"] == "cancel_requested" or execution.job.get("cancel_requested_at_ms") is not None:
            return JobOutcome("cancelled")
        if (execution.job["error"] or {}).get("code") == "TASK_TIMEOUT":
            return JobOutcome("failed", code="TASK_TIMEOUT")
        return JobOutcome("queued")
