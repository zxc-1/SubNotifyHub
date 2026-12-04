from types import SimpleNamespace
from urllib.parse import urlencode

import httpx
import pytest
from fastapi import FastAPI

from application.usecases.media_workflows.search import SearchUsecase
from domain.media_workflows.acquisition import MagnetCandidate
from domain.media_workflows.policies import QualityPolicy
from domain.media_workflows.search import ResourceProvenance, SearchQuery
from integrations.media_workflows.search_sources import BuiltinSearchSources
from services.media_workflows.jobs.registry import JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.selector import CandidatePolicy, select_magnets
from services.media_workflows.stores.config import ConfigStore
from tests.integration.media_workflows.test_subscription_api import make_commands, operator, tv
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture
pytestmark = pytest.mark.asyncio


def magnet_url(infohash, *names):
    fields = [("xt", f"urn:btih:{infohash}"), ("tr", "https://tracker.invalid/synthetic-passkey")]
    return "magnet:?" + urlencode([*fields, *(("dn", name) for name in names)])


@pytest.mark.parametrize(
    ("title", "media_type", "reported_id", "reported_type", "seasons", "pack", "decision"),
    [
        pytest.param("Other.2024.S01.Complete.2160p", "tv", None, None, (1,), None, "rejected", id="wrong-title"),
        pytest.param("Show.2023.S01.Complete.2160p", "tv", 99, None, (1,), None, "rejected", id="conflicting-year-with-id"),
        pytest.param("Show.2024.S01.Complete.2160p", "tv", 100, None, (1,), None, "review", id="conflicting-reported-id"),
        pytest.param("Show.2024.S01.Complete.tmdb-100.2160p", "tv", 99, None, (1,), None, "review", id="embedded-id-conflicts-with-report"),
        pytest.param("Show.2024.S01E01.tmdb-100.2160p", "tv", 99, None, (1,), None, "review", id="episode-id-conflicts-with-report"),
        pytest.param("Show.2024.S01.Complete.2160p", "tv", 99, "movie", (1,), None, "review", id="conflicting-reported-type"),
        pytest.param("Show.2024.S01.Complete.2160p", "movie", 99, None, (), None, "review", id="season-pack-is-not-a-movie"),
        pytest.param("Show.2024.S01.2160p", "tv", None, None, (1,), None, "review", id="no-complete-marker"),
        pytest.param("Show.2024.S01.Complete.Part.1.2160p", "tv", None, None, (1,), None, "review", id="only-part-of-season"),
        pytest.param("Show.2024.S01.Complete.E01.2160p", "tv", None, None, (1,), None, "review", id="episode-mixed-with-pack"),
        pytest.param("Show.2024.S01.Complete.S02E01.2160p", "tv", None, None, (1, 2), None, "review", id="foreign-season-episode"),
        pytest.param("Show.2024.S01-S03.Complete.2160p", "tv", None, None, (1, 3), None, "review", id="season-range"),
        pytest.param("Show.2024.S01.Complete.S02.Complete.2160p", "tv", None, None, (1, 2), None, "review", id="two-complete-seasons"),
        pytest.param("Show.2024.S02.Complete.2160p", "tv", None, None, (1,), 2, "rejected", id="unselected-season"),
        pytest.param("Show.2024.S00.Complete.2160p", "tv", None, None, (1,), 0, "rejected", id="specials-unselected"),
        pytest.param("Show.2024.S00.Complete.2160p", "tv", None, None, (0,), 0, "accepted", id="explicit-specials"),
        pytest.param("Show.2024.S01E00.2160p", "tv", None, None, (1,), None, "review", id="unknown-episode"),
        pytest.param("Show.2024.S01.Complete", "tv", None, None, (1,), 1, "review", id="unknown-resolution"),
        pytest.param("Show.SEASON1.2160p", "tv", None, None, (1,), 1, "accepted", id="named-season-without-year"),
        pytest.param("Show.Season.1.2160p", "tv", None, None, (1,), 1, "accepted", id="named-season-separated"),
        pytest.param("Show.第1季.2160p", "tv", None, None, (1,), 1, "accepted", id="named-season-chinese"),
        pytest.param("Show.SEASON2.2160p", "tv", None, None, (1,), 2, "rejected", id="named-season-not-selected"),
        pytest.param("Show.2023.SEASON1.2160p", "tv", None, None, (1,), None, "rejected", id="named-season-conflicting-year"),
        pytest.param("Show.SEASON1.tmdb-100.2160p", "tv", None, None, (1,), None, "review", id="named-season-conflicting-id"),
        pytest.param("Show.SEASON1.Part.1.2160p", "tv", None, None, (1,), None, "review", id="named-season-partial"),
        pytest.param("Show.SEASON1.SEASON2.2160p", "tv", None, None, (1, 2), None, "review", id="named-season-ambiguous"),
        pytest.param("Show.SEASON1.2160p", "movie", None, None, (), None, "review", id="named-season-movie"),
    ],
)
async def test_magnet_selection_requires_single_unambiguous_pack_or_exact_episodes(
    strm_db, title, media_type, reported_id, reported_type, seasons, pack, decision
):
    _, secrets, _ = strm_db
    query = SearchQuery(media_type, 99, "Show", None, 2024, seasons, (), (), ("manual",), ("pan115",), ("magnet",), False)
    policy = CandidatePolicy({"mode": "explicit" if seasons else "all", "seasons": list(seasons)}, QualityPolicy(1, min_resolution="2160p"))
    hit = await ResourceNormalizer(secrets, owner_ref="library:default").normalize(
        magnet_url("a" * 40, title),
        "",
        None,
        query,
        ResourceProvenance("manual", None, None, None, None, None),
        reported_tmdb_id=reported_id,
        reported_media_type=reported_type,
    )
    (result,) = select_magnets(query, (hit,), frozenset(), policy)
    assert result.decision == decision, result
    assert hit.source_ref.get("pack_season") == pack
    assert not hit.evidence.episodes
    if pack is None:
        assert hit.evidence.confidence == 0.0
    if decision == "accepted":
        assert isinstance(result.source, MagnetCandidate) and result.source.pack_season == pack
    else:
        assert result.source is hit and result.reason_code


async def test_hand_entered_magnets_use_dn_without_copying_subscription_title(strm_db):
    from admin.routes_base import get_admin_user
    from admin.routes_media_search import router as search_router
    from admin.routes_media_subscriptions import router as subscription_router

    class Catalog:
        async def details(self, kind, tmdb_id):
            assert (kind, tmdb_id) == ("tv", 99)
            return {"id": 99, "name": "Show", "first_air_date": "2024-01-01"}

    commands = await make_commands(strm_db)
    db, secrets, _ = strm_db
    search = SearchUsecase(ConfigStore(db), commands.jobs, commands.requests, secrets, builtin_sources=BuiltinSearchSources(secrets), catalog=Catalog())
    registry = JobRegistry()
    search.register(registry)
    runner = JobRunner(commands.jobs, registry, worker_id="manual-preview", lease_ms=60_000, heartbeat_ms=1000)
    actor = operator()
    subscription = (await commands.create(actor, {**tv(), "lifecycle": "paused", "policy": {"search_sources": ["manual"]}}, "create"))["subscription"]
    sub_id, revision = subscription["subscription_id"], subscription["revision"]
    app = FastAPI()
    app.include_router(subscription_router)
    app.include_router(search_router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(backend_instance_id="native:test", require_ready=lambda: None, search=search, subscription_commands=commands)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        expected = {}
        for infohash, names, outcome in (
            ("a", ("Show.2024.S01.Complete.2160p",), ("accepted", "Show", ())),
            ("b", ("Show.2024.S01E01.2160p",), ("accepted", "Show", (1,))),
            ("c", (), ("rejected", "", ())),
            ("d", ("Show.2024.S01.Complete.2160p", "Other.2024.S01.Complete.2160p"), ("rejected", "", ())),
            ("e", ("Other.2024.S01.Complete.2160p",), ("rejected", "Other", ())),
            ("f", ("Show.SEASON1.2160p",), ("accepted", "Show", ())),
        ):
            added = await client.post(
                f"/api/media/subscriptions/{sub_id}/sources",
                headers={"Idempotency-Key": "add-" + infohash},
                json={"url": magnet_url(infohash * 40, *names), "expected_revision": revision},
            )
            assert added.is_success, added.text
            saved = added.json()["data"]
            revision = saved["revision"]
            expected[saved["source"]["source_id"]] = outcome
        preview = await client.post(f"/api/media/subscriptions/{sub_id}/search", headers={"Idempotency-Key": "preview"}, json={"expected_revision": revision})
        assert preview.status_code == 202, preview.text
        assert await runner.run_once()
        job_id = preview.json()["data"]["job_id"]
        response = await client.get(f"/api/media/search-results/{job_id}/candidates")
        assert response.is_success, response.text
        rows = response.json()["data"]["items"]
        assert {
            row["provenance"][0]["message_id"]: (row["decision"], row["media"]["title"], tuple(ep["episode"] for ep in row["media"]["episodes"]))
            for row in rows
        } == expected
        assert all(row["verification_stage"] == "post_download" and row["secret_configured"] for row in rows)
        assert all(value not in response.text for value in ("magnet:?", "synthetic-passkey", "infohash", "file_id", "expected_sha1"))
        assert [row["kind"] for row in await db.fetchall("SELECT kind FROM mw_jobs")] == ["subscription.search"]


async def test_original_vodo_season_name_keeps_hash_and_defers_episode_verification(strm_db):
    _, secrets, _ = strm_db
    query = SearchQuery("tv", 33050, "先驱者", "Pioneer One", 2010, (1,), (), (), ("manual",), ("pan115",), ("magnet",), False)
    name = "Pioneer.One.SEASON1.720p.x264-VODO"
    infohash = "3a4be1d48c31dfa62bf52958f3fdca3d5ce91cf1"
    hit = await ResourceNormalizer(secrets, owner_ref="library:default").normalize(
        magnet_url(infohash, name), "", None, query, ResourceProvenance("manual", None, None, None, None, None)
    )
    policy = CandidatePolicy(
        {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": 3, "max_episode": 6, "exclude_episodes": [5]}}}, QualityPolicy(1)
    )
    (result,) = select_magnets(query, (hit,), frozenset(), policy)
    assert result.decision == "accepted"
    assert isinstance(result.source, MagnetCandidate)
    assert result.source.infohash == infohash and result.source.pack_season == 1
    assert hit.evidence.title == "Pioneer One"
    assert hit.evidence.episodes == ()
    assert hit.evidence.quality == {"resolution": "720p", "video_codec": "avc"}
