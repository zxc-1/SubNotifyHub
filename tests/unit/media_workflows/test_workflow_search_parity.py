"""Search variants, catalog identity and the final legacy movie ordering."""

from dataclasses import replace

import pytest

from domain.media_workflows.acquisition import SourceCandidate
from domain.media_workflows.policies import QualityPolicy
from domain.media_workflows.search import SearchQuery
from services.media_workflows.search.normalizer import build_media_evidence
from services.media_workflows.search.query_planner import QueryPlanner
from services.media_workflows.search.selector import CandidatePolicy, select_candidates
from tests.unit.media_workflows.test_legacy_quality_ranking import candidate, decisions, imported


def query():
    return SearchQuery("movie", 10378, "大雄兔", "Big Buck Bunny", 2008, (), (), (), (), ("pan115",), ("share",), False)


def test_movie_year_and_simplified_variants_keep_keyword_budget():
    planned = QueryPlanner.build(query(), 10)
    assert planned == ("大雄兔", "Big Buck Bunny", "大雄兔 2008", "Big Buck Bunny 2008")
    other = replace(query(), title="影片 (特别版) 2008", original_title="Example Returns", custom_keywords=("custom",))
    variants = QueryPlanner.build(other, 10)
    assert "影片" in variants and "Example" in variants
    assert variants[0] == "custom"
    assert QueryPlanner.build(other, 2) == variants[:2]


@pytest.mark.parametrize(
    "name,accepted",
    [
        ("Alternate (2008) {tmdb-10378}.1080p.mkv", True),
        ("Alternate (2007) {tmdb-10378}.1080p.mkv", False),
        ("Big Buck Bunny (2008) {tmdb-42}.1080p.mkv", False),
        ("Unrelated (2008).1080p.mkv", False),
    ],
)
def test_explicit_identity_and_conflicts_use_the_same_candidate_gate(name, accepted):
    request = query()
    evidence = build_media_evidence(name, request, None, None)
    source = SourceCandidate("file", "pan115", {"name": name}, None, evidence, 100, None, ())
    result = select_candidates(request, (source,), frozenset(), CandidatePolicy({"mode": "all"}, QualityPolicy(1)))[0]
    assert (result.decision == "accepted") is accepted


def test_verified_catalog_alias_is_accepted_without_a_file_id_tag():
    request = replace(query(), aliases=("兔子大电影",))
    name = "兔子大电影 (2008).1080p.mkv"
    source = SourceCandidate("alias", "pan115", {"name": name}, None, build_media_evidence(name, request, None, None), 100, None, ())
    assert select_candidates(request, (source,), frozenset(), CandidatePolicy({"mode": "all"}, QualityPolicy(1)))[0].decision == "accepted"


def test_imported_movie_final_order_includes_recovered_size_bonus():
    _, converted = imported()
    rows = decisions(
        converted,
        candidate("small", "2160p", hdr="dolby_vision", size=1024**3),
        candidate("large", "1080p", hdr="hdr10", size=20 * 1024**3),
    )
    assert [row.candidate_id for row in rows] == ["large", "small"]
    assert rows[0].quality_decision.rank_components["legacy_score"] < rows[1].quality_decision.rank_components["legacy_score"]


@pytest.mark.asyncio
async def test_search_enrichment_uses_catalog_aliases_and_canonical_title():
    from types import SimpleNamespace

    from application.usecases.media_workflows.search import SearchUsecase

    class Catalog:
        async def details(self, kind, identity):
            assert (kind, identity) == ("movie", 10378)
            return {
                "id": 10378,
                "title": "大雄兔",
                "original_title": "Big Buck Bunny",
                "release_date": "2008-04-10",
                "alternative_titles": {"titles": [{"title": "兔子大电影"}]},
            }

    enriched = await SearchUsecase.enrich_query(SimpleNamespace(catalog=Catalog()), replace(query(), title="display override"))
    assert "兔子大电影" in enriched.aliases and "大雄兔" in enriched.aliases


def test_magnet_season_pack_accepts_catalog_alias():
    from services.media_workflows.search.normalizer import _magnet_evidence

    request = replace(query(), media_type="tv", title="剧集", original_title="Show", aliases=("Alternate Show",))
    evidence, season = _magnet_evidence("Alternate Show 2008 S01 Complete 1080p", request, None, None)
    assert season == 1 and evidence.confidence == 1.0


@pytest.mark.parametrize("identity,year,accepted", [(10378, 2008, True), (42, 2008, False), (10378, 2007, False)])
def test_season_pack_accepts_consistent_explicit_identity(identity, year, accepted):
    from domain.media_workflows.search import ResourceHit
    from services.media_workflows.search.normalizer import _magnet_evidence
    from services.media_workflows.search.selector import select_magnets

    request = replace(query(), media_type="tv", title="Show", original_title=None, resource_kinds=("magnet",))
    evidence, season = _magnet_evidence(f"Alternate ({year}) {{tmdb-{identity}}} S01 Complete 1080p", request, None, None)
    hit = ResourceHit("hit", "magnet", "ready", None, {"pack_season": season, "infohash": "a" * 40}, "secret", evidence, None, None, ())
    result = select_magnets(request, (hit,), frozenset(), CandidatePolicy({"mode": "all"}, QualityPolicy(1)))[0]
    assert (result.decision == "accepted") is accepted


@pytest.mark.parametrize("identity,accepted", [(10378, True), (42, False)])
def test_offline_file_uses_the_same_explicit_identity_gate(identity, accepted):
    from domain.media_workflows.library import CloudEntry
    from services.media_workflows.search.normalizer import offline_file_evidence

    file = CloudEntry("binding", "file", "root", f"Alternate (2008) {{tmdb-{identity}}}.1080p.mkv", False, 100, None, None, None)
    assert (offline_file_evidence(file, (), query(), None) is not None) is accepted


@pytest.mark.asyncio
@pytest.mark.parametrize("name,accepted", [("兔子大电影 (2008)", True), ("Alternate (2008) {tmdb-10378}", True), ("Alternate (2007) {tmdb-10378}", False)])
async def test_locked_share_uses_catalog_alias_and_explicit_identity(name, accepted):
    from types import SimpleNamespace

    from application.usecases.media_workflows.subscription_pipeline import SubscriptionPipeline
    from domain.media_workflows.library import EpisodeKey
    from domain.media_workflows.search import ResourceHit, SearchResult

    request = replace(query(), aliases=("兔子大电影",))
    hit = ResourceHit("hit", "share", "locked", "pan115", {}, None, build_media_evidence(name, request, None, None), None, None, ())
    pipeline = SubscriptionPipeline.__new__(SubscriptionPipeline)
    calls = []

    async def unlock(execution, found, config, query):
        calls.append(found.hit_id)
        return replace(found, access_state="ready", secret_ref="secret")

    pipeline.unlock = unlock
    wanted = {EpisodeKey("movie", request.tmdb_id, -1, -1)}
    result, errors = await pipeline._unlock_matching(
        None,
        SearchResult((hit,), "success", (), False),
        request,
        CandidatePolicy({"mode": "all"}, QualityPolicy(1)),
        None,
        SimpleNamespace(wanted=wanted, missing=wanted),
    )
    assert bool(calls) is accepted and not errors
    assert (result.hits[0].access_state == "ready") is accepted
