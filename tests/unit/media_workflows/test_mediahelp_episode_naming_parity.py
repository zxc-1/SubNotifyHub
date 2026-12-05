"""Regression coverage for legacy season markers and lossless episode filenames."""

from dataclasses import replace
from pathlib import PurePosixPath

import pytest

from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.library.analyzer import Analyzer
from services.media_workflows.library.matcher import MediaMatcher
from services.media_workflows.library.parser import has_unmapped_episode, parse_media_name
from services.media_workflows.library.planner import organization_target
from services.media_workflows.stores.analysis import AnalysisStore
from services.media_workflows.stores.strm import StrmProfile
from services.media_workflows.strm.generator import StrmGenerator
from services.media_workflows.strm.templates import render_organized_filename
from tests.unit.media_workflows.test_playback_grants import strm_db as _strm_fixture
from tests.unit.media_workflows.test_strm_generator import scan, setup_library
from tests.unit.media_workflows.test_strm_writer import new_claim

strm_db = _strm_fixture  # noqa: F811


@pytest.mark.parametrize("season_directory", ["Season-02", "Season_02", "Season.02", "第二季", "第二十三季"])
def test_legacy_season_directory_supplies_the_series_identity(season_directory):
    season = 23 if season_directory == "第二十三季" else 2
    parsed = parse_media_name("E03.mkv", ("Series (2024)", season_directory))

    assert (parsed.title, parsed.year, parsed.season_episodes) == ("Series", 2024, ((season, 3),))


@pytest.mark.parametrize("separator", [" ", ".", "_", "-"])
def test_separated_explicit_markers_preserve_multiple_episodes(separator):
    parsed = parse_media_name(f"Series.S02{separator}E03-E04.1080p.mkv")

    assert (parsed.title, parsed.season_episodes) == ("Series", ((2, 3), (2, 4)))


def test_separated_explicit_markers_still_require_review_for_cross_season_ranges():
    name = "Series.S02 E03-S03 E01.mkv"
    parsed = parse_media_name(name)

    assert parsed.title == "Series"
    assert parsed.season_episodes == ()
    assert has_unmapped_episode(name, parsed)


@pytest.mark.parametrize("suffix", [".FHD.1920 × 1080", "-1920×1080"])
def test_resolution_dimensions_supply_neither_an_air_year_nor_an_episode_endpoint(suffix):
    parsed = parse_media_name(f"Series.S02E03{suffix}.mkv")

    assert (parsed.title, parsed.year, parsed.season_episodes, parsed.quality) == ("Series", None, ((2, 3),), {"resolution": "1080p"})


@pytest.mark.parametrize(
    ("episodes", "expected_span"),
    [
        ((1, 3), "S02E01E03"),
        ((1, 2, 4, 5), "S02E01-E02E04-E05"),
        ((1, 2), "S02E01-E02"),
        (tuple(range(1, 65)), "S02E01-E64"),
        (tuple(range(1, 151)), "S02E01-E101-E150"),
    ],
)
def test_organized_names_round_trip_exactly_the_confirmed_episodes(episodes, expected_span):
    match = {
        "media_type": "tv",
        "tmdb_id": 42,
        "decision": "auto",
        "episodes": [{"season": 2, "episode": episode} for episode in episodes],
        "metadata": {"name": "source.mkv"},
        "evidence": {"canonical": {"title": "Series", "year": 2024}},
    }
    target = PurePosixPath(organization_target(OrganizationConfig(), match, naming={}, rename=True)["relative_path"])
    strm = render_organized_filename("{original_name}", match, target.name)

    assert target.as_posix() == f"Series (2024)/Season 02/Series.{expected_span}.mkv"
    assert strm == f"Series.{expected_span}.strm"
    for name in (target.name, strm):
        parsed = parse_media_name(name, target.parts[:-1])
        assert parsed.season_episodes == tuple((2, episode) for episode in episodes)


@pytest.mark.asyncio
async def test_default_organized_strm_writes_distinct_files_for_overlapping_episode_spans(strm_db, tmp_path):
    jobs, store, _, drive, grants, raw_generator, scanner = await setup_library(strm_db, tmp_path)
    analyses = AnalysisStore(raw_generator.db, jobs)
    generator = StrmGenerator(raw_generator.db, store, raw_generator.writer, grants, drive, analyses=analyses)
    output = tmp_path / "organized"
    profile = await store.create(
        StrmProfile(
            name="Default organized",
            mode="organized",
            binding_id="binding",
            cloud_root_id="root",
            output_root=str(output),
            base_url="https://media.example.test",
        )
    )
    season_dir = "Season 02"
    drive.add(CloudEntry("binding", "season", "root", season_dir, True, 0, None, None, None))
    source = drive.entries["binding", "file"]
    names = {"file": ("S02E01", (1,)), "continuous": ("S02E01-E02", (1, 2)), "discrete": ("S02E01E03", (1, 3))}
    for file_id, (span, _) in names.items():
        drive.add(replace(source, file_id=file_id, parent_id="season", name=f"Series.{span}.mkv"))
    snapshot = await scan(jobs, scanner)
    context = CommandContext("admin:test", "admin_api", "analyze", "trace", "native:test")
    await jobs.create(JobCommand("library.analyze", snapshot, "analyze", {}, 1, "library:default", context))
    claim = await jobs.claim("analyze", jobs.clock(), 60_000)
    analysis_id = await Analyzer(analyses, MediaMatcher(None)).run(claim, snapshot, "raw")
    await jobs.finish(claim, "succeeded", {"analysis_id": analysis_id})
    matches = (await analyses.list_files(analysis_id))["items"]
    canonical = {"media_type": "tv", "tmdb_id": 42, "title": "Series", "year": 2024}
    async with analyses.db.transaction() as tx:
        for match in matches:
            _, episodes = names[match["file_id"]]
            corrected = await analyses.correct_one_in(
                tx,
                analysis_id,
                match["match_id"],
                match["revision"],
                decision="manual",
                canonical=canonical,
                episodes=[{"season": 2, "episode": episode} for episode in episodes],
            )
        revision = corrected["analysis_revision"]
        await analyses.confirm_in(tx, analysis_id, revision)
    analysis_ref = {"analysis_id": analysis_id, "revision": revision}

    mappings = await generator.mapping_snapshot(profile)
    actions, conflicts = await generator.preview(profile, snapshot, mappings, job_id="preview", analysis_ref=analysis_ref)
    assert conflicts == []
    assert {action.after["relative_path"] for action in actions} == {f"{season_dir}/Series.{span}.strm" for span, _ in names.values()}

    claim = await new_claim(jobs, profile["profile_id"], "write")
    counts = await generator.run(claim, profile["profile_id"], "full", snapshot, [], analysis_ref)
    assert (counts["changed"], counts["conflicts"]) == (3, 0)
    await jobs.finish(claim, "succeeded", counts)
    paths = list(output.rglob("*.strm"))
    expected = {f"Series.{span}.strm": tuple((2, episode) for episode in episodes) for span, episodes in names.values()}
    assert {path.name: parse_media_name(path.name, (season_dir,)).season_episodes for path in paths} == expected

    snapshot = await scan(jobs, scanner, name="rescan")
    claim = await new_claim(jobs, profile["profile_id"], "write-rescan")
    repeated = await generator.run(claim, profile["profile_id"], "full", snapshot, [], analysis_ref)
    assert (repeated["committed_artifacts"], repeated["changed"], repeated["conflicts"]) == (3, 0, 0)


def test_custom_organized_strm_template_keeps_its_first_episode_field():
    match = {"evidence": {"canonical": {"title": "Series"}}, "episodes": [{"season": 2, "episode": 1}, {"season": 2, "episode": 3}]}

    assert render_organized_filename("{title} - S{season:02d}E{episode:02d}", match, "source.mkv") == "Series - S02E01.strm"
