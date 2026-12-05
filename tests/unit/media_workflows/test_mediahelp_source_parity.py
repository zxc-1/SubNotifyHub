import pytest

from domain.media_workflows.acquisition import SourceCandidate
from domain.media_workflows.policies import QualityPolicy
from domain.media_workflows.search import SearchQuery
from services.media_workflows.search.normalizer import build_media_evidence
from services.media_workflows.search.query_planner import QueryPlanner
from services.media_workflows.search.selector import CandidatePolicy, select_candidates


@pytest.mark.parametrize("generic_name", ["２", "第2季", "Season 2", "灯塔谜案 第2季", "灯塔谜案 第二季", "Station Mysteries: Season 2"])
def test_generic_catalog_season_names_do_not_displace_distinctive_queries(generic_name):
    query = SearchQuery("tv", 42, "灯塔谜案", "Station Mysteries", 2024, (2,), (generic_name, "北岸来信"), ("手动关键词",), (), ("pan115",), ("share",), False)

    assert QueryPlanner.build(query, 4) == ("手动关键词", "灯塔谜案", "Station Mysteries", "北岸来信")


def test_catalog_season_with_its_own_subtitle_remains_searchable():
    query = SearchQuery("tv", 42, "灯塔谜案", "Station Mysteries", 2024, (2,), ("灯塔谜案 第2季·北岸来信",), (), (), ("pan115",), ("share",), False)

    assert QueryPlanner.build(query, 3) == ("灯塔谜案", "Station Mysteries", "灯塔谜案 第2季·北岸来信")


@pytest.mark.parametrize(
    ("filename", "resolution", "minimum", "decision"),
    [
        ("北岸来信.2024.UHD.mkv", "2160p", "2160p", "accepted"),
        ("北岸来信.2024.ULTRA-HD.mkv", "2160p", "2160p", "accepted"),
        ("北岸来信.2024.3840x2160.mkv", "2160p", "2160p", "accepted"),
        ("港湾来信.2024.FHD.mkv", "1080p", "1080p", "accepted"),
        ("港湾来信.2024.FULL-HD.mkv", "1080p", "1080p", "accepted"),
        ("港湾来信.2024.1920x1080.mkv", "1080p", "1080p", "accepted"),
        ("港湾来信.2024.FHD.Dolby.Vision.mkv", "1080p", "2160p", "rejected"),
        ("北岸来信.2024.1080p.Dolby.Vision.mkv", "1080p", "2160p", "rejected"),
    ],
)
def test_candidate_resolves_quality_labels_before_applying_minimum(filename, resolution, minimum, decision):
    query = SearchQuery("movie", 42, "Letters from the Coast", "北岸来信", 2024, (), (), (), (), ("pan115",), ("share",), False, aliases=("港湾来信",))
    assert "北岸来信" in QueryPlanner.build(query, 4)

    evidence = build_media_evidence(filename, query, None, None)
    candidate = SourceCandidate("file", "pan115", {"name": filename}, None, evidence, 100, None, ())
    (result,) = select_candidates(query, (candidate,), frozenset(), CandidatePolicy({"mode": "all"}, QualityPolicy(1, min_resolution=minimum)))

    assert evidence.quality.get("resolution") == resolution
    assert result.decision == decision
    if decision == "rejected":
        assert result.reason_code == "QUALITY_RESOLUTION_BELOW_MINIMUM"


def test_resolution_dimensions_without_a_release_year_preserve_tv_evidence():
    query = SearchQuery("tv", 42, "灯塔谜案", None, 2024, (2,), (), (), (), ("pan115",), ("share",), False)
    filename = "灯塔谜案.S02E03.1920×1080.mkv"

    evidence = build_media_evidence(filename, query, None, None)
    candidate = SourceCandidate("file", "pan115", {"name": filename}, None, evidence, 100, None, ())
    (result,) = select_candidates(query, (candidate,), frozenset(), CandidatePolicy({"mode": "all"}, QualityPolicy(1, min_resolution="1080p")))

    assert evidence.year is None
    assert evidence.quality.get("resolution") == "1080p"
    assert result.decision == "accepted"


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
async def test_pansou_checkpoint_resumes_the_keyword_at_its_saved_position(tmp_path, monkeypatch, legacy):
    from dataclasses import asdict, replace

    import httpx

    from domain.media_workflows.jobs import CommandContext, JobCommand
    from domain.media_workflows.search import SourceOutcome
    from integrations.media_workflows.pansou import PansouSource
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from ports.media_workflows.search import SearchPosition, SearchStream
    from services.media_workflows.config import MediaConfig
    from services.media_workflows.jobs.registry import JobExecution
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.search.checkpoints import SearchCheckpoints
    from tests.media_workflows_support import build_test_app

    path = tmp_path / "search.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True)
    config = MediaConfig.model_validate(
        {"search": {"sources": [{"id": "pansou", "enabled": True}], "max_keywords": 3, "pansou": {"base_url": "http://fixture.invalid"}}}
    )
    query = SearchQuery("tv", 42, "灯塔谜案", None, 2024, (2,), ("灯塔谜案 第二季", "北岸来信"), (), (), ("pan115",), ("share",), False)
    expected = ["灯塔谜案 第二季", "北岸来信"] if legacy else ["灯塔谜案", "北岸来信"]
    calls = []

    class WorkerStopped(BaseException):
        pass

    interrupted = True

    async def get(url, params, timeout):
        keyword = params["kw"]
        calls.append(keyword)
        if interrupted and keyword == expected[-1]:
            raise WorkerStopped()
        return httpx.Response(200, json={"code": 0, "data": {"total": 0, "merged_by_type": {}}})

    monkeypatch.setattr(PansouSource, "_get", staticmethod(get))
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        actor = CommandContext("admin:fixture", "admin_api", "fixture", "trace", "fixture")
        await runtime.jobs.create(JobCommand("subscription.search", "fixture", "once", {}, 1, "library:default", actor))
        claim = await runtime.jobs.claim("fixture", runtime.jobs.clock(), 60_000)
        execution = JobExecution(claim, await runtime.jobs.execution_details(claim), runtime.jobs, actor, "span")

        async def discover(run):
            return await runtime.search.discover_for_job(run, query, config, source_override=("pansou",), manual_sources=[])

        if legacy:
            checkpoints = SearchCheckpoints(execution, runtime.db, runtime.secrets, config)
            deadline = runtime.jobs.clock() + 30_000
            await checkpoints._save("search_query", {}, {"query": asdict(query), "deadline_ms": deadline})
            saved = SourceOutcome("pansou", "success", (), 1, 1, False, None, None, {})
            stream = SearchStream(SearchPosition(keyword=1), saved)
            await checkpoints._save("source.1", {"source_id": "pansou", "deadline_ms": deadline}, {"0": asdict(stream)}, running=True)
        else:
            with pytest.raises(WorkerStopped):
                await discover(execution)
            assert calls == expected

        running = await runtime.jobs.execution_details(claim)
        interrupted = False
        calls.clear()
        _, _, result = await discover(replace(execution, job=running))

    assert calls == (expected if legacy else expected[1:])
    assert result.status == "success"
