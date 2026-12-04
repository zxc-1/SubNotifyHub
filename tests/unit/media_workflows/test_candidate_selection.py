from unittest.mock import AsyncMock

import pytest

from domain.media_workflows.acquisition import SourceCandidate
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey, MediaEvidence
from domain.media_workflows.policies import QualityPolicy
from domain.media_workflows.search import ResourceProvenance, SearchQuery


@pytest.mark.parametrize("media_type", ["movie", "tv"])
@pytest.mark.parametrize("lower_source,higher_provider", [("tg_public", "pan115"), ("manual", "pan115"), ("tg_public", "quark")])
def test_quality_wins_across_sources_and_acquisition_modes(media_type, lower_source, higher_provider):
    from services.media_workflows.search.normalizer import build_media_evidence
    from services.media_workflows.search.selector import CandidatePolicy, select_candidates

    query = SearchQuery(media_type, 42, "Show", None, 2024, (1,) if media_type == "tv" else (), (), (), (), ("pan115", "quark"), ("share",), True)
    marker = "S01E01" if media_type == "tv" else "2024"
    candidates = []
    for key, resolution, provider, origin in (("low", "1080p", "pan115", lower_source), ("high", "2160p", higher_provider, "pansou")):
        name = f"Show.{marker}.{resolution}.mkv"
        candidates.append(
            SourceCandidate(
                key,
                provider,
                {"name": name},
                None,
                build_media_evidence(name, query, None, None),
                100,
                None,
                (ResourceProvenance(origin, None, None, None, None, None),),
            )
        )
    policy = CandidatePolicy({"mode": "all"}, QualityPolicy(1), source_order=(lower_source, "pansou"))
    rows = select_candidates(query, tuple(candidates), frozenset(), policy)
    assert all(row.decision == "accepted" for row in rows)
    assert [row.candidate_id for row in rows] == ["high", "low"]


def test_equal_video_candidates_rank_by_release_source_then_audio_with_stable_ties():
    from services.media_workflows.search.normalizer import build_media_evidence
    from services.media_workflows.search.selector import CandidatePolicy, select_candidates

    query = SearchQuery("tv", 42, "Show", None, 2024, (1,), (), (), (), ("pan115",), ("share",), False)
    releases = {
        "a": ("WEB-DL", "Atmos"),
        "b": ("BluRay.REMUX", "DDP5.1"),
        "c": ("BluRay.REMUX", "TrueHD.7.1.Atmos"),
        "d": ("BluRay.REMUX", "Dolby.Atmos"),
    }
    candidates = []
    for candidate_id, (source, audio) in releases.items():
        name = f"Show.S01E04.1080p.{source}.{audio}.mkv"
        candidates.append(SourceCandidate(candidate_id, "pan115", {"name": name}, None, build_media_evidence(name, query, None, None), 100, None, ()))
    policy = CandidatePolicy({"mode": "explicit", "seasons": [1]}, QualityPolicy(3))
    decisions = select_candidates(query, tuple(reversed(candidates)), frozenset(), policy)
    assert [row.candidate_id for row in decisions] == ["c", "d", "b", "a"]
    assert all(row.decision == "accepted" for row in decisions)
    ranks = {row.candidate_id: row.quality_decision.rank_components for row in decisions}
    assert ranks["c"] == ranks["d"]
    assert ranks["c"]["audio_codec"] > ranks["b"]["audio_codec"]
    assert ranks["b"]["release_source"] > ranks["a"]["release_source"]


def test_candidate_selection_uses_file_evidence_and_never_accepts_cross_boundary_files():
    from services.media_workflows.search.selector import CandidatePolicy, select_candidates

    query = SearchQuery("tv", 42, "Example", None, 2022, (1,), (), (), (), ("pan115",), ("share", "magnet"), False)
    whole = (3, 4, 5, 6)

    def candidate(eps, *, year=2022, size=12, title="Example", resolution="1080p"):
        return SourceCandidate(
            "-".join(map(str, eps)),
            "pan115",
            {"name": "Example.mkv"},
            None,
            MediaEvidence(title, year, tuple(EpisodeKey("tv", 42, 1, ep) for ep in eps), {"resolution": resolution}, 0.99, ()),
            size,
            None,
            (ResourceProvenance("manual", None, None, None, None, None),),
        )

    policy = CandidatePolicy(
        {
            "mode": "explicit",
            "seasons": [1],
            "episode_ranges": {"1": {"min_episode": 3, "max_episode": 6, "exclude_episodes": [5]}},
        },
        QualityPolicy(3, min_resolution="1080p"),
        extensions=("mkv",),
        min_bytes=10,
        max_bytes=20,
    )
    results = select_candidates(
        query,
        (
            candidate((3, 4, 6)),
            candidate(whole),
            candidate((5,)),
            candidate((4,), year=2019),
            candidate((6,), size=None),
            candidate((3,), title="Other"),
            candidate((7,), resolution="720p"),
        ),
        frozenset(),
        policy,
    )
    assert {row.candidate_id: row.decision for row in results} == {
        "3-4-6": "accepted",
        "3-4-5-6": "review",
        "5": "rejected",
        "4": "rejected",
        "6": "review",
        "3": "rejected",
        "7": "rejected",
    }


def test_file_filter_rejects_samples_and_oversize_and_includes_both_size_limits():
    from services.media_workflows.search.selector import CandidatePolicy, select_candidates

    query = SearchQuery("tv", 42, "Example", None, 2022, (1,), (), (), (), ("pan115",), ("share",), False)
    evidence = MediaEvidence("Example", 2022, (EpisodeKey("tv", 42, 1, 1),), {}, 1, ())
    files = {
        "sample": ("Example.S01E01.sample.mkv", 9),
        "minimum": ("Example.S01E01.mkv", 10),
        "maximum": ("Example.S01E01.mkv", 20),
        "oversize": ("Example.S01E01.mkv", 21),
        "extension": ("Example.S01E01.mp4", 15),
        "unknown": ("Example.S01E01.mkv", None),
    }
    options = tuple(SourceCandidate(key, "pan115", {"name": name}, None, evidence, size, None, ()) for key, (name, size) in files.items())
    policy = CandidatePolicy({"mode": "explicit", "seasons": [1]}, QualityPolicy(1), extensions=("mkv",), min_bytes=10, max_bytes=20)

    results = select_candidates(query, options, frozenset(), policy)
    assert {row.candidate_id: (row.decision, row.reason_code) for row in results} == {
        "sample": ("rejected", "FILE_SIZE_FILTERED"),
        "minimum": ("accepted", None),
        "maximum": ("accepted", None),
        "oversize": ("rejected", "FILE_SIZE_FILTERED"),
        "extension": ("rejected", "FILE_EXTENSION_FILTERED"),
        "unknown": ("review", "FILE_SIZE_UNKNOWN"),
    }


def test_imported_quality_preferences_preserve_candidate_order_after_filename_parsing():
    from services.media_workflows.config import SubscriptionQuality
    from services.media_workflows.library.legacy_import import normalize_import_subscription
    from services.media_workflows.search.normalizer import build_media_evidence
    from services.media_workflows.search.selector import CandidatePolicy, select_candidates

    converted = normalize_import_subscription(
        {
            "id": "legacy",
            "media_type": "tv",
            "tmdb_id": 42,
            "title": "Show",
            "selected_seasons": [1],
            "cloud_account_id": "old",
            "root_id": "100",
            "quality_priority": {"hdr": ["DV", "HDR10+", "HDR Vivid", "HDR10", "HDR"], "codec": ["H265", "AV1", "H264"]},
        },
        {"old": "binding"},
    )
    quality = SubscriptionQuality.model_validate(converted["policy"]["quality"]).at_revision(1)
    policy = CandidatePolicy(converted["selection"], quality)
    query = SearchQuery("tv", 42, "Show", None, 2024, (1,), (), (), (), ("pan115",), ("share",), False)
    candidates = []
    for candidate_id, labels in (("a", "HDR10.H265"), ("b", "DV.AV1"), ("c", "DV.H265"), ("d", "HDR.Vivid.H265")):
        name = f"Show.S01E04.2160p.{labels}.mkv"
        candidates.append(SourceCandidate(candidate_id, "pan115", {"name": name}, None, build_media_evidence(name, query, None, None), 100, None, ()))
    decisions = select_candidates(query, tuple(candidates), frozenset(), policy)
    assert all(row.decision == "accepted" for row in decisions)
    assert [row.candidate_id for row in decisions] == ["c", "b", "d", "a"]


@pytest.mark.asyncio
async def test_only_a_manual_movie_file_digest_can_constrain_a_duplicate_magnet():
    from domain.media_workflows.library import CloudEntry
    from services.media_workflows.search.coordinator import merge_hit
    from services.media_workflows.search.normalizer import ResourceNormalizer, offline_file_evidence

    query = SearchQuery("movie", 42, "12 Angry Men", None, 1957, (), (), (), (), (), ("magnet",), False)
    sha1 = "c" * 40
    magnet = f"magnet:?xt=urn:btih:{'b' * 40}&xt=urn:sha1:{sha1}&xl=24&dn=12+Angry+Men+1957+2160p"
    normalizer = ResourceNormalizer(AsyncMock(), owner_ref="library:default")
    public_origin = ResourceProvenance("pansou", "12 Angry Men", None, None, 1, None)
    manual_origin = ResourceProvenance("manual", None, None, "manual-source", None, None)
    public = await normalizer.normalize(magnet, "", None, query, public_origin)
    manual = await normalizer.normalize(magnet, "", None, query, manual_origin)
    expected = {"sha1": sha1, "size": 24}
    assert "expected_file" not in public.source_ref
    assert manual.source_ref["expected_file"] == expected
    for first, second in ((public, manual), (manual, public)):
        hits = {first.hit_id: first}
        merge_hit(hits, second)
        assert hits[first.hit_id].source_ref.get("expected_file") == expected
    entry = CloudEntry("binding", "one", "stage", "12 Angry Men - Official Release 2160p.mp4", False, 24, sha1, None, None)
    assert offline_file_evidence(entry, (), query, None) is None
    assert offline_file_evidence(entry, (), query, expected).episodes == (EpisodeKey("movie", 42, -1, -1),)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "topics",
    [
        "xt=urn:sha1:bad&xl=10",
        "xt=urn:sha1:" + "b" * 40 + "&xl=3&xl=4",
        "xt=urn:sha1:" + "b" * 40 + "&xt=urn:sha1:" + "c" * 40 + "&xl=3",
        "xt=urn:sha1:" + "b" * 40 + "&xl=99999999999999999999",
    ],
)
async def test_ambiguous_manual_file_digest_never_authorizes_a_download(topics):
    from services.media_workflows.search.normalizer import ResourceNormalizer

    secrets = AsyncMock()
    normalizer = ResourceNormalizer(secrets, owner_ref="library:default")
    query = SearchQuery("movie", 42, "Film", None, 2024, (), (), (), (), (), ("magnet",), False)
    url = f"magnet:?xt=urn:btih:{'a' * 40}&dn=Film+2024+2160p&{topics}"
    with pytest.raises(MediaWorkflowError, match="文件摘要"):
        await normalizer.normalize(url, "", None, query, ResourceProvenance("manual", None, None, "source", None, None))
    secrets.put.assert_not_awaited()
