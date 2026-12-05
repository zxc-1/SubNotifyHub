import pytest

from domain.media_workflows.library import MediaEvidence
from domain.media_workflows.policies import QualityPolicy, evaluate_quality


def test_quality_rank_preserves_unknown_and_applies_hard_resolution_gate():
    policy = QualityPolicy(8, "2160p", ("sample",), ("hdr10", "dolby_vision"), ("avc", "hevc"))
    evidence = MediaEvidence("Example", 2024, (), {"hdr": "dolby_vision", "video_codec": "hevc"}, 1.0, ())
    decision = evaluate_quality(evidence, policy)
    assert not decision.allowed
    assert decision.reason_codes == ("QUALITY_RESOLUTION_UNKNOWN",)
    assert decision.rank_components == {"resolution": None, "hdr": 1, "video_codec": 1, "release_source": None, "audio_codec": None}
    assert decision.policy_revision == 8


@pytest.mark.parametrize(
    ("keyword", "title", "quality", "accepted"),
    [
        ("HDR10", "Show", {"hdr": "hdr10"}, False),
        ("HDR10", "Show.HDR10+.mkv", {"hdr": "hdr10_plus"}, True),
        ("HDR", "Show.HDR10.mkv", {"hdr": "hdr10"}, True),
        ("HDR10+", "Show", {"hdr": "hdr10_plus"}, False),
        ("HDR Vivid", "Show", {"hdr": "hdr_vivid"}, False),
        ("DV", "DVD Cut", {"release_source": "dvd"}, True),
        ("DV", "Show", {"hdr": "dolby_vision"}, False),
        ("x264", "Show", {"video_codec": "avc"}, False),
        ("H.265", "Show.HEVC", {"video_codec": "hevc"}, False),
        ("4K", "Show", {"resolution": "2160p"}, False),
        ("2160p", "Show", {"resolution": "4K"}, False),
        ("1080p", "Show.1080p", {"resolution": "2160p"}, True),
        ("Trailer", "Show Extended Trailer", {}, False),
        ("Preview Cut", "The Preview Cut", {}, False),
    ],
)
def test_excluded_keywords_apply_only_to_their_technical_component_or_title(keyword, title, quality, accepted):
    policy = QualityPolicy(8, excluded_keywords=(keyword,))
    decision = evaluate_quality(MediaEvidence(title, None, (), quality, 1.0, ()), policy)
    assert (decision.allowed, decision.reason_codes) == (accepted, () if accepted else ("QUALITY_EXCLUDED_KEYWORD",))


@pytest.mark.parametrize(
    ("component", "preferences", "observed", "expected_rank"),
    [
        ("hdr", ("DV", "HDR10+", "HDR10"), "dolby_vision", 3),
        ("hdr", ("HDR10+", "DV"), "hdr10_plus", 2),
        ("hdr", ("dolby_vision", "HDR10"), "DoVi", 2),
        ("hdr", ("DV", "HDR Vivid", "HDR10"), "hdr_vivid", 2),
        ("video_codec", ("H265", "AV1", "H264"), "hevc", 3),
        ("video_codec", ("H.264", "H265"), "avc", 2),
        ("video_codec", ("hevc", "avc"), "x265", 2),
        ("hdr", ("DV", "HDR10+"), "hdr10", 0),
        ("hdr", ("DV",), None, None),
        ("video_codec", ("H265",), "", None),
    ],
)
def test_quality_preferences_match_technical_aliases_without_guessing_missing_evidence(component, preferences, observed, expected_rank):
    policy = QualityPolicy(8, **{"preferred_hdr" if component == "hdr" else "preferred_video_codecs": preferences})
    evidence = MediaEvidence("Show", 2024, (), {component: observed}, 1.0, ())
    decision = evaluate_quality(evidence, policy)
    assert decision.rank_components[component] == expected_rank
