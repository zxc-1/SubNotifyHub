"""Normalize resources and immediately seal their access data in the vault."""

import base64
import html
import re
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

from domain.media_workflows.acquisition import FileFingerprint
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, EpisodeKey, MediaEvidence
from domain.media_workflows.search import ResourceHit, ResourceProvenance, SearchQuery
from domain.media_workflows.season_mapping import mapped_episodes
from domain.share115.url import parse_share_url
from integrations.media_workflows.telegram_adapter import TelegramMessage
from integrations.media_workflows.tg_message_parser import parse_tg_resources, resources_without_entity_offsets
from services.media_workflows.library.parser import has_explicit_episode_marker, normalized_title, parse_media_name
from services.media_workflows.search.policy import DISCOVERY_REJECTION
from services.media_workflows.search.selector import CandidatePolicy, select_magnets
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import ShareInput
from services.netdisk_rapid.provider_detector import ShareProviderDetector
from services.netdisk_rapid.provider_registry import connection_provider_id

RESOURCE_SECRET_PURPOSE = "share_access"
_RAW_VALUE = re.compile(r"(?:https?://|magnet:\?|tg://)\S+|(?:提取码|访问码|密码|password|pwd|passkey)\s*[:=：]\s*\S+", re.I)
_HEX = re.compile(r"^[a-f0-9]{40}$", re.I)
_BASE32 = re.compile(r"^[a-z2-7]{32}$", re.I)
_SEASON_TAG = r"(?:s(?:eason[ ._-]*)?(\d{1,3})|第\s*(\d{1,3})\s*季)"
_PACK_TAG = r"(?:complete|全季|全集)"
_COMPLETE_SEASON = re.compile(rf"(?<![a-z0-9])(?:{_SEASON_TAG}[ ._-]*{_PACK_TAG}|{_PACK_TAG}[ ._-]*{_SEASON_TAG})(?![a-z0-9])", re.I)
_NAMED_SEASON = re.compile(r"(?<![a-z0-9])(?:season[ ._-]*(\d{1,3})|第\s*(\d{1,3})\s*季)(?![a-z0-9])", re.I)
_OTHER_SEASON = re.compile(rf"(?<![a-z0-9]){_SEASON_TAG}(?=$|[^a-z0-9]|e\d)", re.I)
_PARTIAL_SEASON = re.compile(r"(?<![a-z0-9])(?:e\d|part[ ._-]*\d)", re.I)


def clean_title(value: str) -> str:
    return " ".join(_RAW_VALUE.sub("", html.unescape(value)).split())[:200]


def magnet_infohash(value: str) -> str | None:
    if urlsplit(value).scheme != "magnet":
        return None
    for topic in parse_qs(urlsplit(value).query).get("xt", ()):
        if topic[:9].casefold() != "urn:btih:":
            continue
        tail = topic[9:]
        if _HEX.fullmatch(tail):
            return tail.lower()
        if _BASE32.fullmatch(tail):
            return base64.b32decode(tail.upper()).hex()
    return None


def _manual_file_fingerprint(url: str) -> FileFingerprint | None:
    params = parse_qs(urlsplit(url).query, keep_blank_values=True)
    digests = {topic[9:] for topic in params.get("xt", ()) if topic[:9].lower() == "urn:sha1:"}
    sizes = set(params.get("xl", ()))
    if not digests or not sizes:
        return None
    btihs = {topic.lower() for topic in params["xt"] if topic[:9].lower() == "urn:btih:"}
    invalid = MediaWorkflowError("RESOURCE_LINK_UNSUPPORTED", "手动磁力的文件摘要或字节数不唯一或格式无效")
    if len(digests) != 1 or len(sizes) != 1 or len(btihs) != 1:
        raise invalid
    digest, size = digests.pop(), sizes.pop()
    if not re.fullmatch(r"[1-9][0-9]{0,18}", size) or int(size) > 2**63 - 1 or not digest.isascii():
        raise invalid
    if _BASE32.fullmatch(digest):
        digest = base64.b32decode(digest.upper()).hex()
    if not _HEX.fullmatch(digest):
        raise invalid
    return {"size": int(size), "sha1": digest.lower()}


def build_media_evidence(
    title: str,
    query: SearchQuery,
    reported_tmdb_id: int | None,
    reported_media_type: str | None,
    *,
    parent_names: tuple[str, ...] = (),
) -> MediaEvidence:
    parsed = parse_media_name(clean_title(title), parent_names)
    if len(parsed.explicit_tmdb_ids) > 1:
        return MediaEvidence(parsed.title, parsed.year, (), parsed.quality, 0.0, ("TMDB_ID_CONFLICT",))
    ids = {value for value in (reported_tmdb_id, parsed.explicit_tmdb_id) if value is not None}
    exact_identity = ids == {query.tmdb_id}
    exact_title = normalized_title(parsed.title) in {normalized_title(text) for text in (query.title, query.original_title, *query.aliases) if text}
    type_ok = reported_media_type is None or reported_media_type == query.media_type
    episodes = mapped_episodes(parsed.season_episodes, query.episode_mappings) if query.media_type == "tv" else parsed.season_episodes
    year_conflict = not query.accepts_year(parsed.year, tuple(season for season, _ in episodes))
    evidence = []
    if type_ok and not year_conflict and (exact_identity or not ids and exact_title):
        if query.media_type == "movie" and not parsed.season_episodes:
            if exact_identity or (query.year is not None and parsed.year == query.year):
                evidence.append(EpisodeKey("movie", query.tmdb_id, -1, -1))
        if query.media_type == "tv":
            evidence.extend(EpisodeKey("tv", query.tmdb_id, season, episode) for season, episode in episodes)
    reasons = ("TMDB_EXPLICIT_ID",) if evidence and exact_identity and parsed.explicit_tmdb_id == query.tmdb_id else ()
    if evidence and episodes != parsed.season_episodes:
        reasons += ("EPISODE_MAPPING_APPLIED",)
    return MediaEvidence(parsed.title, parsed.year, tuple(evidence), parsed.quality, 1.0 if evidence else 0.0, reasons)


def offline_file_evidence(entry: CloudEntry, parents: tuple[str, ...], query: SearchQuery, expected_file: FileFingerprint | None) -> MediaEvidence | None:
    titles = {normalized_title(text) for text in (query.title, query.original_title, *query.aliases) if text}
    if expected_file is None:
        evidence = build_media_evidence(entry.name, query, None, None, parent_names=parents)
        return evidence if evidence.episodes else None

    if entry.is_dir or entry.size != expected_file["size"] or (entry.sha1 or "").lower() != expected_file["sha1"]:
        return None
    parsed = parse_media_name(entry.name, parents)
    if (
        query.media_type != "movie"
        or len(parsed.explicit_tmdb_ids) > 1
        or parsed.explicit_tmdb_id not in {None, query.tmdb_id}
        or (query.year is not None and parsed.year not in {None, query.year})
        or parsed.season_episodes
        or has_explicit_episode_marker(entry.name)
    ):
        return None
    # An independently identified file may carry a distributor subtitle or omit the year.
    # Keep the original quality tags and require a whole catalog title at a subtitle boundary.
    title_parts = (parsed.title[: boundary.start()] for boundary in re.finditer(r" - |[:：—·]", parsed.title))
    if normalized_title(parsed.title) not in titles and not any(normalized_title(part) in titles for part in title_parts):
        return None
    movie = EpisodeKey("movie", query.tmdb_id, -1, -1)
    return MediaEvidence(query.title, parsed.year or query.year, (movie,), parsed.quality, 1.0, ("MANUAL_FILE_SHA1_VERIFIED",))


def _magnet_evidence(title: str, query: SearchQuery, reported_tmdb_id: int | None, reported_media_type: str | None) -> tuple[MediaEvidence, int | None]:
    named_season = _NAMED_SEASON.search(title)
    pack = _COMPLETE_SEASON.search(title) or named_season
    if pack is None:
        return build_media_evidence(title, query, reported_tmdb_id, reported_media_type), None

    remainder = title[: pack.start()] + " " + title[pack.end() :]
    parsed = parse_media_name(remainder)
    if named_season is not None and pack.start():
        parsed = replace(parsed, title=parse_media_name(title[: pack.start()]).title)
    evidence = MediaEvidence(parsed.title, parsed.year, (), parsed.quality, 0.0, ())
    if len(parsed.explicit_tmdb_ids) > 1:
        return replace(evidence, reasons=("TMDB_ID_CONFLICT",)), None
    ids = {value for value in (reported_tmdb_id, parsed.explicit_tmdb_id) if value is not None}
    titles = {normalized_title(value) for value in (query.title, query.original_title, *query.aliases) if value}
    season = next(int(group) for group in pack.groups() if group is not None)
    mapping_rows = [row for row in query.episode_mappings if row["resource_season"] == season] if query.media_type == "tv" else []
    target_seasons = tuple({row["tmdb_season"] for row in mapping_rows}) or (season,)
    year_matches = (
        parsed.year is not None
        and (query.year is not None or any(str(value) in query.season_years for value in target_seasons))
        and query.accepts_year(parsed.year, target_seasons)
    )
    if (
        query.media_type != "tv"
        or reported_media_type not in {None, "tv"}
        or normalized_title(parsed.title) not in titles
        and parsed.explicit_tmdb_id != query.tmdb_id
        or not query.accepts_year(parsed.year, target_seasons)
        or not (ids == {query.tmdb_id} or not ids and (year_matches or named_season is not None))
        or parsed.season_episodes
        or _COMPLETE_SEASON.search(remainder)
        or _OTHER_SEASON.search(remainder)
        or _PARTIAL_SEASON.search(remainder)
    ):
        return evidence, None
    reasons = ("MAGNET_SEASON_PACK", "TMDB_EXPLICIT_ID") if parsed.explicit_tmdb_id == query.tmdb_id else ("MAGNET_SEASON_PACK",)
    if mapping_rows:
        mapped = {
            EpisodeKey("tv", query.tmdb_id, row["tmdb_season"], number)
            for row in mapping_rows
            for number in range(row["tmdb_episodes_range"][0], row["tmdb_episodes_range"][1] + 1)
        }
        episodes = tuple(sorted(mapped, key=lambda entry: (entry.season, entry.episode)))
        return replace(evidence, episodes=episodes, confidence=1.0, reasons=(*reasons, "EPISODE_MAPPING_APPLIED")), None
    return replace(evidence, confidence=1.0, reasons=reasons), season


def classify_resource(url: str, password: str | None = None) -> tuple[str, str | None, str, str | None]:
    url = html.unescape(url.strip())
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise MediaWorkflowError("RESOURCE_LINK_UNSUPPORTED", "Resource link syntax is invalid") from None
    if parsed.scheme == "magnet":
        if infohash := magnet_infohash(url):
            return "magnet", None, infohash, None
        raise MediaWorkflowError("MAGNET_BTIH_REQUIRED", "Magnet resource has no supported BTIH")
    if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or port is not None:
        raise MediaWorkflowError("RESOURCE_LINK_UNSUPPORTED", "Resource link contains an unsupported authority")
    share_code, embedded_password = parse_share_url(url)
    if share_code:
        return "share", "pan115", share_code, password or embedded_password
    try:
        selected = ShareProviderDetector().detect(ShareInput(raw_url=url, password=password))
        return "share", connection_provider_id(selected.provider), selected.resource_identity, selected.password
    except NetdiskRapidError:
        raise MediaWorkflowError("RESOURCE_LINK_UNSUPPORTED", "Resource link has no registered parser") from None


def with_candidate_policy(hit: ResourceHit, query: SearchQuery, policy: CandidatePolicy | None) -> ResourceHit:
    """Mark definite rejections using immutable evidence from keyword searches."""
    if (
        policy is None
        or hit.resource_kind != "magnet"
        or DISCOVERY_REJECTION in hit.source_ref
        or not any(origin.query is not None for origin in hit.provenance)
    ):
        return hit
    # Inventory can change before final selection, so it does not affect discovery.
    (decision,) = select_magnets(query, (hit,), frozenset(), policy)
    if decision.decision == "rejected":
        return replace(hit, source_ref={**hit.source_ref, DISCOVERY_REJECTION: decision.reason_code})
    return hit


class ResourceNormalizer:
    def __init__(
        self,
        secrets: SecretsStore,
        *,
        owner_ref: str,
        clock: Callable[[], int] = wall_time_ms,
        candidate_policy: CandidatePolicy | None = None,
        cloud_patterns: dict[str, str] | None = None,
    ) -> None:
        self._secrets = secrets
        self.owner_ref = owner_ref
        self.clock = clock
        self._candidate_policy = candidate_policy
        self.cloud_patterns = cloud_patterns or {}

    async def normalize(
        self,
        url: str,
        title: str,
        password: str | None,
        query: SearchQuery,
        provenance: ResourceProvenance,
        *,
        reported_tmdb_id: int | None = None,
        reported_media_type: str | None = None,
    ) -> ResourceHit:
        url = html.unescape(url.strip())
        kind, provider, identity, password = classify_resource(url, password)
        expected_file = _manual_file_fingerprint(url) if kind == "magnet" and provenance.source_id == "manual" and query.media_type == "movie" else None
        hit_id = "res_" + sha256(f"{kind}:{provider or ''}:{identity}".encode()).hexdigest()[:32]
        secret = {"url": url, "password": password}
        if provider == "pan115":
            secret.update(share_code=identity, receive_code=password)
        if kind == "magnet":
            secret.update(magnet=url, infohash=identity)
        secret_ref = await self._secrets.put(
            secret,
            purpose=RESOURCE_SECRET_PURPOSE,
            owner_ref=self.owner_ref,
            created_at_ms=self.clock(),
        )
        reference = {"resource_owner_ref": self.owner_ref}
        if kind == "magnet":
            reference["infohash"] = identity
            if expected_file is not None:
                reference["expected_file"] = expected_file
            title = clean_title(title)
            if not title:
                names = set(parse_qs(urlsplit(url).query).get("dn", ()))
                title = clean_title(names.pop()) if len(names) == 1 else ""
            evidence, season = _magnet_evidence(title, query, reported_tmdb_id, reported_media_type)
            if season is not None:
                reference["pack_season"] = season
        else:
            evidence = build_media_evidence(title, query, reported_tmdb_id, reported_media_type)
        hit = ResourceHit(hit_id, kind, "ready", provider, reference, secret_ref, evidence, reported_tmdb_id, reported_media_type, (provenance,))
        return with_candidate_policy(hit, query, self._candidate_policy)

    async def telegram(self, message: TelegramMessage, provenance: ResourceProvenance, query: SearchQuery) -> tuple[ResourceHit, ...]:
        if message.resource_lines is None:
            resources = resources_without_entity_offsets(message.text, message.links, cloud_patterns=self.cloud_patterns)
        else:
            resources = parse_tg_resources(message.resource_lines, cloud_patterns=self.cloud_patterns)
        hits = []
        unsupported = None
        for row in resources:
            try:
                hits.append(await self.normalize(row["url"], row["title"], row["password"], query, provenance))
            except MediaWorkflowError as exc:
                if exc.code not in {"RESOURCE_LINK_UNSUPPORTED", "MAGNET_BTIH_REQUIRED"}:
                    raise
                unsupported = exc
        if unsupported and not hits:
            raise unsupported
        return tuple(hits)
