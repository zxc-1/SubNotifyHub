"""Gate each candidate on exact evidence before sorting acquisition options."""

from dataclasses import dataclass

from domain.media_workflows.acquisition import MagnetCandidate, SourceCandidate
from domain.media_workflows.library import EpisodeKey, MediaEvidence
from domain.media_workflows.policies import QualityDecision, QualityPolicy, evaluate_quality
from domain.media_workflows.search import ResourceHit, SearchQuery
from services.media_workflows.library.parser import extension, normalized_title

_MODE_ORDER = {"pan115_receive": 0, "native_receive": 0, "pan115_offline": 1, "rapid": 2}


@dataclass(frozen=True, slots=True)
class CandidatePolicy:
    selection: dict
    quality: QualityPolicy
    extensions: tuple[str, ...] | None = None
    min_bytes: int | None = None
    max_bytes: int | None = None
    source_order: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CandidateDecision:
    candidate_id: str
    resource_kind: str
    acquisition_mode: str | None
    decision: str
    reason_code: str | None
    quality_decision: QualityDecision
    source: SourceCandidate | MagnetCandidate | ResourceHit


def episode_allowed(episode: EpisodeKey, selection: dict) -> bool:
    if episode.media_type == "movie":
        return True
    if episode.season == 0 and not selection.get("include_specials", False) and 0 not in selection.get("seasons", ()):
        return False
    if selection.get("mode") == "explicit" and episode.season not in selection.get("seasons", ()):
        return False
    bounds = selection.get("episode_ranges", {}).get(str(episode.season), {})
    minimum, maximum = bounds.get("min_episode"), bounds.get("max_episode")
    return (
        (minimum is None or episode.episode >= minimum)
        and (maximum is None or episode.episode <= maximum)
        and episode.episode not in bounds.get("exclude_episodes", ())
    )


def _evidence_decision(
    evidence: MediaEvidence,
    query: SearchQuery,
    inventory: frozenset[EpisodeKey],
    policy: CandidatePolicy,
    *,
    magnet: bool = False,
    pack_season: int | None = None,
    size_bytes: int | None = None,
) -> tuple[str, str | None, QualityDecision]:
    quality = evaluate_quality(evidence, policy.quality, size_bytes=size_bytes)
    if "TMDB_ID_CONFLICT" in evidence.reasons:
        return "rejected", "MEDIA_IDENTITY_MISMATCH", quality
    titles = {normalized_title(title) for title in (query.title, query.original_title, *query.aliases) if title}
    explicit_identity = "TMDB_EXPLICIT_ID" in evidence.reasons and (
        bool(evidence.episodes)
        and all((episode.media_type, episode.tmdb_id) == (query.media_type, query.tmdb_id) for episode in evidence.episodes)
        or magnet
        and query.media_type == "tv"
        and type(pack_season) is int
        and "MAGNET_SEASON_PACK" in evidence.reasons
    )
    if normalized_title(evidence.title) not in titles and not explicit_identity:
        return "rejected", "MEDIA_TITLE_MISMATCH", quality
    seasons = tuple(episode.season for episode in evidence.episodes) or ((pack_season,) if pack_season is not None else ())
    if not query.accepts_year(evidence.year, seasons):
        return "rejected", "MEDIA_YEAR_MISMATCH", quality
    if not quality.allowed:
        reasons = quality.reason_codes
        return ("review" if all(reason.endswith("_UNKNOWN") for reason in reasons) else "rejected"), reasons[0], quality
    if not evidence.episodes:
        if magnet and type(pack_season) is int and query.media_type == "tv":
            selection = policy.selection
            seasons = selection.get("seasons", ())
            if (selection.get("mode") == "explicit" and pack_season not in seasons) or (
                pack_season == 0 and not selection.get("include_specials") and 0 not in seasons
            ):
                return "rejected", "EPISODE_OUTSIDE_SELECTION", quality
            return "accepted", None, quality
        return "review", "MEDIA_EPISODE_EVIDENCE_REQUIRED", quality
    if any(episode.media_type != query.media_type or episode.tmdb_id != query.tmdb_id for episode in evidence.episodes):
        return "rejected", "MEDIA_IDENTITY_MISMATCH", quality
    allowed = {episode for episode in evidence.episodes if episode_allowed(episode, policy.selection)}
    if not allowed:
        return "rejected", "EPISODE_OUTSIDE_SELECTION", quality
    if len(allowed) != len(evidence.episodes) and not magnet:
        return "review", "FILE_CROSSES_EPISODE_SELECTION", quality
    if allowed <= inventory:
        return "rejected", "ALREADY_VERIFIED", quality
    return "accepted", None, quality


def _path_for_provider(provider: str, query: SearchQuery) -> tuple[str | None, str | None]:
    if provider != query.target_provider and not query.enable_rapid:
        return None, "RAPID_DISABLED_BY_POLICY"
    if provider not in query.source_providers:
        return None, "SOURCE_PROVIDER_UNAVAILABLE"
    if provider == query.target_provider:
        return ("pan115_receive" if provider == "pan115" else "native_receive"), None
    return "rapid", None


def quality_order(components, policy, *, size=None, movie=False):
    if "legacy_score" in components:
        factors = (policy.legacy_scoring or {}).get("scoring_factors")
        size_enabled = movie and (not factors or factors.get("file_size", False))
        score = components["legacy_score"]
        if size_enabled:
            score = score * 0.8 + min((size or 0) / 1024**3 * 2, 50)
        return score, (size or 0) if size_enabled else 0
    return tuple(components.get(key) or 0 for key in ("hdr", "video_codec", "resolution", "release_source", "audio_codec"))


def rank_decisions(decisions: list[CandidateDecision], policy: CandidatePolicy) -> tuple[CandidateDecision, ...]:
    order = {source: index for index, source in enumerate(policy.source_order)}

    def ordering(row):
        rank = min((order.get(item.source_id, len(order)) for item in row.source.provenance), default=len(order))
        size = row.source.expected_size if isinstance(row.source, SourceCandidate) else None
        movie = bool(row.source.evidence.episodes) and all(episode.media_type == "movie" for episode in row.source.evidence.episodes)
        quality = quality_order(row.quality_decision.rank_components, policy.quality, size=size, movie=movie)
        return (
            row.decision != "accepted",
            *(-value for value in quality),
            not any(origin.source_id == "manual" for origin in row.source.provenance),
            _MODE_ORDER.get(row.acquisition_mode, len(_MODE_ORDER)),
            rank,
            row.candidate_id,
        )

    return tuple(sorted(decisions, key=ordering))


def select_candidates(
    query: SearchQuery,
    candidates: tuple[SourceCandidate, ...],
    inventory: frozenset[EpisodeKey],
    policy: CandidatePolicy,
) -> tuple[CandidateDecision, ...]:
    decisions = []
    for candidate in candidates:
        mode, blocked = _path_for_provider(candidate.provider_id, query)
        decision, reason, quality = _evidence_decision(candidate.evidence, query, inventory, policy, size_bytes=candidate.expected_size)
        size = candidate.expected_size
        if blocked:
            decision, reason = "rejected", blocked
        elif policy.extensions is not None and extension(str(candidate.source_ref.get("name", ""))) not in policy.extensions:
            decision, reason = "rejected", "FILE_EXTENSION_FILTERED"
        elif decision == "accepted" and size is None and (policy.min_bytes is not None or policy.max_bytes is not None):
            decision, reason = "review", "FILE_SIZE_UNKNOWN"
        elif size is not None and ((policy.min_bytes is not None and size < policy.min_bytes) or (policy.max_bytes is not None and size > policy.max_bytes)):
            decision, reason = "rejected", "FILE_SIZE_FILTERED"
        decisions.append(CandidateDecision(candidate.candidate_id, "share", mode, decision, reason, quality, candidate))
    return rank_decisions(decisions, policy)


def select_magnets(
    query: SearchQuery,
    hits: tuple[ResourceHit, ...],
    inventory: frozenset[EpisodeKey],
    policy: CandidatePolicy,
) -> tuple[CandidateDecision, ...]:
    decisions = []
    for hit in hits:
        pack_season = hit.source_ref.get("pack_season")
        decision, reason, quality = _evidence_decision(hit.evidence, query, inventory, policy, magnet=True, pack_season=pack_season)
        candidate = hit
        if query.target_provider != "pan115":
            decision, reason = "rejected", "SOURCE_PROVIDER_UNAVAILABLE"
        elif hit.access_state != "ready":
            decision, reason = "review", "RESOURCE_ACCESS_REQUIRED"
        elif not hit.secret_ref or not hit.source_ref.get("infohash"):
            decision, reason = "unavailable", "MAGNET_EVIDENCE_MISSING"
        elif decision == "accepted":
            candidate = MagnetCandidate(
                hit.hit_id, hit.source_ref["infohash"], hit.secret_ref, hit.evidence, hit.provenance, pack_season, hit.source_ref.get("expected_file")
            )
        decisions.append(CandidateDecision(hit.hit_id, "magnet", "pan115_offline", decision, reason, quality, candidate))
    return rank_decisions(decisions, policy)
