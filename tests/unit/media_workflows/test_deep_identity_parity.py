"""Consistent catalog years and explicit identity evidence across entry points."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from application.usecases.media_workflows.search import SearchUsecase
from domain.media_workflows.acquisition import SourceCandidate
from domain.media_workflows.policies import QualityPolicy
from domain.media_workflows.search import ResourceHit
from services.media_workflows.library.matcher import MediaMatcher
from services.media_workflows.library.parser import parse_media_name
from services.media_workflows.search.normalizer import _magnet_evidence, build_media_evidence
from services.media_workflows.search.selector import CandidatePolicy, select_candidates, select_magnets
from tests.unit.media_workflows.test_workflow_search_parity import query


class Catalog:
    async def details(self, kind, identity):
        return {
            "id": identity,
            "name": "Show",
            "first_air_date": "2024-01-01",
            "seasons": [{"season_number": 1, "air_date": "2024-01-01"}, {"season_number": 2, "air_date": "2025-01-01"}],
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("year,accepted", [(2024, True), (2025, True), (2026, False)])
@pytest.mark.parametrize("kind", ["share", "magnet", "directory"])
async def test_corresponding_season_year_is_used_by_all_candidate_paths(year, accepted, kind):
    request = replace(query(), media_type="tv", title="Show", original_title=None, year=2024, seasons=(2,))
    request = await SearchUsecase.enrich_query(SimpleNamespace(catalog=Catalog()), request)
    policy = CandidatePolicy({"mode": "explicit", "seasons": [2]}, QualityPolicy(1))
    name = f"Show ({year}) {{tmdb-10378}} S02E01 1080p.mkv"
    if kind == "directory":
        result = await MediaMatcher(Catalog()).resolve(parse_media_name(name))
        assert (result.decision == "auto") is accepted
    elif kind == "share":
        evidence = build_media_evidence(name, request, None, None)
        source = SourceCandidate("file", "pan115", {"name": name}, None, evidence, 100, None, ())
        result = select_candidates(request, (source,), frozenset(), policy)[0]
        assert (result.decision == "accepted") is accepted
    else:
        evidence, season = _magnet_evidence(name.replace("S02E01", "S02 Complete"), request, None, None)
        hit = ResourceHit("hit", "magnet", "ready", None, {"pack_season": season, "infohash": "a" * 40}, "secret", evidence, None, None, ())
        result = select_magnets(request, (hit,), frozenset(), policy)[0]
        assert (result.decision == "accepted") is accepted


@pytest.mark.parametrize(
    "parents,tags,accepted",
    [
        ((), "{tmdb-10378} {tmdb-42}", False),
        (("Parent {tmdb-42}",), "{tmdb-10378}", False),
        (("Parent {tmdb-10378}",), "{tmdb-10378} {tmdb-10378}", True),
    ],
)
def test_file_and_directory_tags_must_agree_even_with_matching_title(parents, tags, accepted):
    evidence = build_media_evidence(f"Big Buck Bunny (2008) {tags}.1080p.mkv", query(), None, None, parent_names=parents)
    assert bool(evidence.episodes) is accepted
    assert ("TMDB_EXPLICIT_ID" in evidence.reasons) is accepted


@pytest.mark.asyncio
async def test_directory_conflicting_tags_require_review_without_catalog_lookup():
    parsed = parse_media_name("Show 2024 S01E01 {tmdb-10378} {tmdb-42}.mkv")
    result = await MediaMatcher(Catalog()).resolve(parsed)
    assert result.decision == "review" and "TMDB_ID_CONFLICT" in result.evidence.reasons


def test_duplicate_four_digit_tmdb_tag_is_not_interpreted_as_release_year():
    request = replace(query(), tmdb_id=2024)
    evidence = build_media_evidence("Alternate {tmdb-2024} {tmdb-2024}.1080p.mkv", request, None, None)
    assert evidence.episodes and evidence.year is None
