"""The MediaHelp-style quality scoring (quality.legacy_scoring) that the subscription settings page edits."""

import math
from dataclasses import replace

import pytest

from domain.media_workflows.acquisition import SourceCandidate
from domain.media_workflows.library import EpisodeKey, MediaEvidence
from domain.media_workflows.search import SearchQuery
from services.media_workflows.config import LegacyQualityScoring, SubscriptionQuality
from services.media_workflows.search.selector import CandidatePolicy, select_candidates
from services.media_workflows.subscriptions.selection import normalize_selection

PRIORITY = {
    "resolution_priority": ["2160p", "1080p", "720p", "480p"],
    "hdr_priority": ["DV", "HDR10+", "HDR Vivid", "HDR10", "HDR"],
    "codec_priority": ["H265", "AV1", "H264"],
    "scoring_factors": {key: True for key in ("resolution", "hdr", "codec", "source", "audio", "file_size")},
}


def scored(priority=PRIORITY):
    """A movie subscription whose quality policy turns the scoring on with the given priorities and switches."""
    quality = {
        "excluded_keywords": [],
        "preferred_hdr": [],
        "preferred_video_codecs": [],
        "min_resolution": None,
        "legacy_scoring": LegacyQualityScoring.model_validate(priority).model_dump(mode="json"),
    }
    return {
        "selection": normalize_selection("movie", {"mode": "all", "seasons": [], "include_specials": False, "episode_ranges": {}}),
        "policy": {"quality": quality},
    }


def candidate(identity, resolution, *, hdr=None, codec="hevc", source="web-dl", size=1024**3, audio=None):
    evidence = MediaEvidence(
        "Film",
        2024,
        (EpisodeKey("movie", 42, -1, -1),),
        {
            "resolution": resolution,
            "hdr": hdr,
            "video_codec": codec,
            "release_source": source,
            "audio_codec": audio,
        },
        1,
        (),
    )
    return SourceCandidate(identity, "pan115", {"name": "Film.mkv"}, None, evidence, size, None, ())


def decisions(converted, *candidates):
    quality = SubscriptionQuality.model_validate(converted["policy"]["quality"]).at_revision(2)
    policy = CandidatePolicy(converted["selection"], quality)
    query = SearchQuery("movie", 42, "Film", None, 2024, (), (), (), (), ("pan115",), ("share",), False)
    return select_candidates(query, candidates, frozenset(), policy)


def test_ranking_combines_resolution_source_codec_hdr_and_size():
    converted = scored()
    rows = decisions(
        converted,
        candidate("small-hdr", "1080p", hdr="dolby_vision", source="web-dl"),
        candidate("large-remux", "2160p", source="remux", size=50 * 1024**3),
    )
    assert [row.candidate_id for row in rows] == ["large-remux", "small-hdr"]
    assert rows[0].quality_decision.rank_components["legacy_score"] == pytest.approx(40 + 25 + 16 + 30 * math.log2(51) / math.log2(101))
    assert rows[1].quality_decision.rank_components["legacy_score"] == pytest.approx(32 + 16 + 16 + 25 + 30 / math.log2(101))


def test_scoring_factor_switches_and_fractional_audio_break_ties():
    converted = scored({**PRIORITY, "scoring_factors": {"audio": True}})
    rows = decisions(converted, candidate("aac", "2160p", audio="aac"), candidate("atmos", "1080p", audio="atmos"))
    assert [row.candidate_id for row in rows] == ["atmos", "aac"]
    assert [row.quality_decision.rank_components["legacy_score"] for row in rows] == [0.1, 0.03]


def test_size_and_score_caps_and_missing_metadata_match_legacy():
    converted = scored()
    rows = decisions(converted, candidate("capped", "2160p", hdr="dolby_vision", source="remux", size=1000 * 1024**3, audio="atmos"))
    assert rows[0].quality_decision.rank_components["legacy_score"] == 115.1
    converted = scored({"scoring_factors": {"file_size": True}})
    missing = candidate("unknown", None, size=None, codec=None, source=None)
    tiny = replace(missing, candidate_id="tiny", expected_size=1)
    assert {row.quality_decision.rank_components["legacy_score"] for row in decisions(converted, missing, tiny)} == {3}


def test_new_native_policy_still_uses_declared_component_order():
    converted = scored()
    converted["policy"]["quality"] = {"preferred_hdr": ["DV"], "preferred_video_codecs": ["H265"]}
    rows = decisions(converted, candidate("hdr", "1080p", hdr="dolby_vision"), candidate("resolution", "2160p"))
    assert [row.candidate_id for row in rows] == ["hdr", "resolution"]
    assert "legacy_score" not in rows[0].quality_decision.rank_components


def test_search_rehydrates_legacy_scoring_from_frozen_subscription_policy():
    from application.usecases.media_workflows.search import _quality
    from domain.media_workflows.policies import evaluate_quality

    converted = scored({**PRIORITY, "scoring_factors": {"audio": True}})
    decision = evaluate_quality(candidate("a", "1080p", audio="atmos").evidence, _quality(converted["policy"], 7))
    assert decision.rank_components["legacy_score"] == 0.1
    assert decision.policy_revision == 7


@pytest.mark.parametrize(
    ("factor", "resolution", "hdr", "expected"),
    [
        ("resolution", "576p", None, 2),
        ("resolution", "1440p", None, 2),
        ("resolution", "4320p", None, 2),
        ("hdr", "1080p", "sdr", 0),
    ],
)
def test_legacy_unknown_components_do_not_gain_priority_fallback_points(factor, resolution, hdr, expected):
    converted = scored({**PRIORITY, "scoring_factors": {factor: True}})
    (row,) = decisions(converted, candidate("unknown", resolution, hdr=hdr))
    assert row.quality_decision.rank_components["legacy_score"] == expected


def test_disabled_movie_size_factor_cannot_override_resolution_or_break_ties():
    converted = scored({**PRIORITY, "scoring_factors": {"resolution": True, "file_size": False}})
    rows = decisions(converted, candidate("a-small", "2160p", size=1024**3), candidate("b-large", "720p", size=30 * 1024**3))
    assert [row.candidate_id for row in rows] == ["a-small", "b-large"]
    tied = decisions(converted, candidate("a-small", "2160p", size=1024**3), candidate("b-large", "2160p", size=30 * 1024**3))
    assert [row.candidate_id for row in tied] == ["a-small", "b-large"]


def test_upgrade_comparison_uses_the_same_enabled_movie_scoring_as_selection():
    from application.usecases.media_workflows.subscription_lifecycle import quality_rank

    converted = scored({**PRIORITY, "scoring_factors": {"resolution": True, "file_size": False}})
    quality = SubscriptionQuality.model_validate(converted["policy"]["quality"]).at_revision(2)
    small = {"name": "Film.2160p.mkv", "size": 1024**3, "quality": {"resolution": "2160p", "hdr": None}}
    large = {**small, "size": 30 * 1024**3, "quality": {"resolution": "2160p", "hdr": "dolby_vision", "release_source": "remux"}}
    assert quality_rank(small, quality) == quality_rank(large, quality)
