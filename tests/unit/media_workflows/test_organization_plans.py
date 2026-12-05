import pytest

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.config import OrganizationConfig, OrganizationRule


def rule(rule_id, *, priority=10, genre_ids=(), category_template="TV"):
    return OrganizationRule(
        rule_id=rule_id,
        priority=priority,
        media_type="tv",
        genre_ids=list(genre_ids),
        category_template=category_template,
        title_template="{title} ({year})",
        season_template="Season {season:02d}",
        file_template="{title}.{episode_span}{extension}",
    )


def test_organization_rule_selection_is_deterministic_and_keeps_s00_and_multiepisode():
    from services.media_workflows.library.planner import organization_target

    config = OrganizationConfig(
        rules=[
            rule("fallback", priority=1),
            rule("z-animation", genre_ids=[16], category_template="Other Animation"),
            rule("a-animation", genre_ids=[16], category_template="Animation"),
        ]
    )
    match = {
        "media_type": "tv",
        "tmdb_id": 6,
        "decision": "auto",
        "episodes": [{"season": 0, "episode": 1}, {"season": 0, "episode": 2}],
        "metadata": {"name": "sample.mkv"},
        "evidence": {"canonical": {"title": "My Show", "year": 2026, "genre_ids": [16], "countries": ["JP"], "original_language": "ja"}},
    }
    target = organization_target(config, match, naming={}, rename=True)
    assert target == {
        "rule_id": "a-animation",
        "relative_path": "Animation/My Show (2026)/Season 00/My Show.S00E01-E02.mkv",
        "cloud_absolute": False,
    }
    match["evidence"]["canonical"]["genre_ids"] = [18]
    assert organization_target(config, match, naming={}, rename=True)["rule_id"] == "fallback"


def test_unsafe_organization_template_is_a_review_conflict():
    from services.media_workflows.library.planner import organization_target

    config = OrganizationConfig(rules=[rule("unsafe", category_template="../external")])
    match = {
        "media_type": "tv",
        "tmdb_id": 6,
        "decision": "manual",
        "episodes": [{"season": 1, "episode": 1}],
        "metadata": {"name": "example.mkv"},
        "evidence": {"canonical": {"title": "Show", "year": 2022}},
    }
    with pytest.raises(MediaWorkflowError) as error:
        organization_target(config, match, naming={}, rename=True)
    assert error.value.code == "ORGANIZATION_NAMING_INVALID"


def test_expired_plan_must_be_previewed_again():
    from services.media_workflows.library.planner import assert_plan_fresh

    with pytest.raises(MediaWorkflowError) as error:
        assert_plan_fresh(revision=2, expected_revision=2, digest="d1", expected_digest="d1", expires_at_ms=1000, now_ms=1001)
    assert error.value.code == "PLAN_STALE"
