"""Analyze one subscription against frozen catalog and verified file evidence."""

import json
from pathlib import PurePosixPath

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey, MediaEvidence
from domain.media_workflows.search import SearchQuery
from domain.media_workflows.season_mapping import mapped_episodes
from services.media_workflows.library.analyzer import Analyzer, _resolved
from services.media_workflows.library.corrections import inherited_correction, same_file_content
from services.media_workflows.library.matcher import MatchResult
from services.media_workflows.library.parser import normalized_title
from services.media_workflows.search.normalizer import build_media_evidence
from services.media_workflows.stores.analysis import correction_id
from services.media_workflows.subscriptions.checkpoints import subscription_step_key


class SubscriptionAnalyzer(Analyzer):
    def __init__(self, store, context):
        super().__init__(store, None)
        self.context = context

    async def _corrections(self, files):
        marks = ",".join("?" for _ in files)
        rows = await self.store.db.fetchall(
            f"""SELECT m.*,e.metadata_json FROM mw_media_matches m
                JOIN mw_analyses a ON a.analysis_id=m.analysis_id
                JOIN mw_snapshot_entries e ON e.snapshot_id=a.snapshot_id AND e.file_id=m.file_id AND e.binding_id=m.binding_id
                WHERE m.binding_id=? AND m.file_id IN ({marks}) AND a.state='complete'
                  AND json_type(m.evidence_json,'$.correction')='object'""",
            (files[0]["binding_id"], *(file["file_id"] for file in files)),
        )
        result = {}
        for row in rows:
            evidence = json.loads(row["evidence_json"])
            correction = evidence["correction"]
            if inherited_correction(evidence, row["revision"]):
                continue
            metadata = evidence.get("organization", {}).get("target") or json.loads(row["metadata_json"])
            result.setdefault(row["file_id"], []).append(
                {
                    "metadata": metadata,
                    "evidence": evidence,
                    "decision": row["decision"],
                    "episodes": json.loads(row["episodes_json"]),
                    "correction_id": correction.get("id") or correction_id(row),
                    "supersedes": correction.get("supersedes", []),
                }
            )
        return result

    async def _match_videos(self, claim, analysis_id, policy, season_mappings=()):
        scope = self.context
        query = SearchQuery(**scope["query"])
        wanted = {EpisodeKey(**row) for row in scope["episodes"]}
        known = {row["file_id"]: row for row in scope.get("verified_files", [])}
        titles = {normalized_title(title) for title in (query.title, query.original_title, *query.aliases) if title}
        while files := await self.store.pending(analysis_id, "video", limit=100):
            updated = []
            corrections = await self._corrections(files)
            pending_writes = await self.store.db.fetchall(
                """SELECT intent_json FROM mw_operation_receipts WHERE kind='rapid.transfer'
                   AND state IN ('dispatched','unknown') AND json_extract(intent_json,'$.target_binding_id')=?""",
                (files[0]["binding_id"],),
            )
            pending_intents = [json.loads(row[0]) for row in pending_writes]
            for file in files:
                source = file["metadata"]
                staging = any(part.startswith("_mw_staging_") for part in PurePosixPath(file["relative_path"]).parts[:-1])
                unsettled = any(
                    intent["target_parent_id"] == source["parent_id"]
                    and intent.get("expected_size") in {None, source["size"]}
                    and (not intent.get("expected_sha1") or intent["expected_sha1"].casefold() == (source.get("sha1") or "").casefold())
                    for intent in pending_intents
                )
                if staging or unsettled:
                    reason = "SUBSCRIPTION_STAGING_EXCLUDED" if staging else "SUBSCRIPTION_WRITE_UNRESOLVED"
                    evidence = MediaEvidence(source["name"], None, (), {}, 0, (reason,))
                    updated.append(_resolved(file, MatchResult(evidence, "ignored", None)))
                    continue
                previous_decisions = [row for row in corrections.get(file["file_id"], []) if same_file_content(row["metadata"], source)]
                superseded = {identity for row in previous_decisions for identity in row["supersedes"]}
                previous_decisions = [row for row in previous_decisions if row["correction_id"] not in superseded]
                if previous_decisions:
                    identities = {
                        json.dumps([row["decision"], row["evidence"].get("canonical"), row["episodes"]], sort_keys=True) for row in previous_decisions
                    }
                    previous = previous_decisions[0]
                    ambiguous = len(identities) > 1
                    canonical = None if ambiguous else previous["evidence"].get("canonical")
                    episodes = (
                        tuple(EpisodeKey(canonical["media_type"], canonical["tmdb_id"], row["season"], row["episode"]) for row in previous["episodes"])
                        if canonical
                        else ()
                    )
                    quality = previous["evidence"].get("quality", {})
                    evidence = MediaEvidence(source["name"], None, episodes, quality, 1 if canonical else 0, ("HUMAN_CORRECTION_PRESERVED",))
                    file["evidence"]["quality"] = quality
                    file["evidence"]["correction"] = {
                        "decision": "review" if ambiguous else previous["decision"],
                        "episodes": list(previous["episodes"]),
                        "inherited": True,
                        "sources": sorted({row["correction_id"] for row in previous_decisions}),
                        "supersedes": sorted(superseded),
                    }
                    updated.append(_resolved(file, MatchResult(evidence, "review" if ambiguous else previous["decision"], canonical)))
                    continue
                evidence = build_media_evidence(source["name"], query, None, None, parent_names=PurePosixPath(file["relative_path"]).parts[:-1])
                previous = known.get(source["file_id"])
                original = file["evidence"]["original"]
                if previous and previous["parent_id"] == source["parent_id"] and previous["name"] == source["name"] and same_file_content(previous, source):
                    verified = tuple(EpisodeKey(**row) for row in previous["episodes"])
                    parsed_episodes = set(mapped_episodes([(row["season"], row["episode"]) for row in original["episodes"]], query.episode_mappings))
                    if (
                        set(original.get("explicit_tmdb_ids", ())) - {query.tmdb_id}
                        or not query.accepts_year(original["year"], tuple(ep.season for ep in verified))
                        or parsed_episodes
                        and not {(ep.season, ep.episode) for ep in verified} <= parsed_episodes
                    ):
                        conflict = MediaEvidence(evidence.title, evidence.year, (), evidence.quality, 0, ("SUBSCRIPTION_IDENTITY_REVIEW_REQUIRED",))
                        updated.append(_resolved(file, MatchResult(conflict, "review", None)))
                        continue
                    evidence = MediaEvidence(
                        evidence.title,
                        evidence.year,
                        evidence.episodes or verified,
                        previous.get("quality", evidence.quality),
                        1.0,
                        ("VERIFIED_SUBSCRIPTION_FILE",),
                    )
                    file["evidence"]["quality"] = evidence.quality
                matched = bool(evidence.episodes) and set(evidence.episodes) <= wanted
                selected_seasons = set(query.seasons) or {episode.season for episode in wanted}
                outside_selection = (
                    bool(evidence.episodes) and bool(selected_seasons) and all(episode.season not in selected_seasons for episode in evidence.episodes)
                )
                related = (
                    original["title_key"] in titles or original["explicit_tmdb_id"] == query.tmdb_id or query.tmdb_id in original.get("explicit_tmdb_ids", ())
                )
                result = MatchResult(evidence, "auto" if matched else "ignored", scope["canonical"] if matched else None)
                row = _resolved(file, result)
                if related and not matched and not outside_selection:
                    # Same title, no wanted episode (extras, samples, an unparsed number): not counted, and not a reason to hold the run.
                    row["evidence"]["reasons"] = ["SUBSCRIPTION_EPISODE_UNRECOGNIZED"]
                updated.append(row)
            await self.store.save_matches(claim, analysis_id, updated)


async def analyze_subscription(store, execution):
    body = execution.job["input"]
    context = body["subscription_context"]
    parent = await store.db.fetchone(
        "SELECT kind,input_json,owner_key,config_revision,attempt_no FROM mw_jobs WHERE job_id=?", (execution.job["parent_job_id"],)
    )
    if not parent or parent["kind"] != "subscription.run" or parent["owner_key"] != execution.job["owner_key"]:
        raise MediaWorkflowError("VALIDATION_ERROR", "自动订阅分析需要所属订阅任务")
    parent_input = json.loads(parent["input_json"])
    steps = await store.db.fetchall(
        "SELECT step_key,checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key IN (?,?)",
        (
            execution.job["parent_job_id"],
            subscription_step_key("inventory_library", parent["attempt_no"], parent_input),
            subscription_step_key("delivery_library", parent["attempt_no"], parent_input),
        ),
    )
    saved = next(
        (json.loads(row["checkpoint_json"]) for row in steps if json.loads(row["checkpoint_json"]).get("analysis_job_id") == execution.claim.job_id), None
    )
    target = parent_input["subscription"]["target"]
    scan = await store.db.fetchone(
        """SELECT s.binding_id,s.root_id,s.snapshot_id,j.state,j.parent_job_id,j.config_revision,j.owner_key
           FROM mw_snapshots s JOIN mw_jobs j ON j.job_id=s.job_id
           WHERE j.job_id=? AND s.snapshot_id=? AND s.state='complete'
             AND json_extract(j.result_json,'$.snapshot_id')=s.snapshot_id""",
        (saved.get("scan_job_id") if saved else None, body["snapshot_id"]),
    )
    if (
        not saved
        or saved.get("subscription_context") != context
        or not scan
        or scan["snapshot_id"] != body["snapshot_id"]
        or scan["state"] != "succeeded"
        or scan["binding_id"] != target["binding_id"]
        or scan["root_id"] != target["root_id"]
        or scan["parent_job_id"] != execution.job["parent_job_id"]
        or scan["owner_key"] != parent["owner_key"]
        or scan["config_revision"] != parent["config_revision"]
        or execution.job["config_revision"] != parent["config_revision"]
    ):
        raise MediaWorkflowError("VALIDATION_ERROR", "自动订阅分析与父任务的冻结范围不一致")
    analyzer = SubscriptionAnalyzer(store, context)
    return await analyzer.run(
        execution.claim, body["snapshot_id"], "tmdb", config_revision=execution.job["config_revision"], config_snapshot=execution.job["config_snapshot"]
    )
