import json

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.library.planner import organization_target


def definition(**changes):
    return {
        "rule_id": "rule",
        "title_template": "{title} ({year})",
        "file_template": "{title}.{episode_span}{extension}",
        **changes,
    }


def fixture_match(**canonical):
    return {
        "decision": "auto",
        "media_type": "tv",
        "tmdb_id": 42,
        "episodes": [{"season": 2, "episode": 1}],
        "metadata": {"name": "Fixture.mkv", "size": 20},
        "evidence": {
            "canonical": {
                "title": "Show",
                "original_title": "Original",
                "year": 2019,
                "season_years": {"2": 2023},
                "genre_ids": [18],
                "original_language": "en",
                "production_countries": ["US"],
                "origin_countries": ["GB"],
                "tmdb_keywords": [{"id": 123, "name": "space opera"}],
                **canonical,
            }
        },
    }


@pytest.mark.parametrize(
    "field,match",
    [
        ("genre_ids", [18]),
        ("languages", ["EN"]),
        ("production_countries", ["us"]),
        ("origin_countries", ["gb"]),
        ("release_years", [{"min_year": 2019, "max_year": 2019}]),
        ("title_keywords", ["origin"]),
        ("tmdb_keywords", ["SPACE OPERA"]),
        ("tmdb_keywords", [123]),
    ],
)
def test_include_all_fields_and_exclude_any_field(field, match):
    config = OrganizationConfig.model_validate({"rules": [definition(include={field: match})]})
    assert organization_target(config, fixture_match(), naming={}, rename=True)["rule_id"] == "rule"
    config = OrganizationConfig.model_validate({"rules": [definition(exclude={field: match})]})
    assert organization_target(config, fixture_match(), naming={}, rename=True)["rule_id"] is None


@pytest.mark.parametrize(
    "template", ["../escape", "/../escape", "//absolute", "folder//empty", "folder/..", "folder/.", r"C:\escape", "folder/CON", "folder/{title.__class__}"]
)
def test_multilevel_categories_keep_path_and_template_validation(template):
    config = OrganizationConfig.model_validate({"rules": [definition(category_template=template)]})
    with pytest.raises(MediaWorkflowError) as error:
        organization_target(config, fixture_match(), naming={}, rename=True)
    assert error.value.code == "ORGANIZATION_NAMING_INVALID"


def test_cloud_absolute_category_has_a_provider_root_flag():
    config = OrganizationConfig.model_validate({"rules": [definition(category_template="/absolute")]})
    target = organization_target(config, fixture_match(), naming={}, rename=True)
    assert target["relative_path"] == "absolute/Show (2019)/Season 02/Show.S02E01.mkv"
    assert target["cloud_absolute"] is True


@pytest.mark.parametrize(
    "mode,directory",
    [
        ("season_padded", "Season 02"),
        ("season_simple", "Season 2"),
        ("chinese_season", "第2季"),
        ("short_padded", "S02"),
        ("chinese_simple", "季2"),
    ],
)
def test_season_directory_defaults_and_existing_explicit_rule(mode, directory):
    config = OrganizationConfig.model_validate({"season_directory_format": mode, "year_strategy": "season_year", "rules": [definition()]})
    assert organization_target(config, fixture_match(), naming={}, rename=True)["relative_path"] == f"Show (2023)/{directory}/Show.S02E01.mkv"
    prior = fixture_match()
    prior["evidence"]["canonical"].pop("season_years")
    assert organization_target(config, prior, naming={}, rename=True)["relative_path"].startswith("Show (2019)/")
    explicit = OrganizationConfig.model_validate({"season_directory_format": mode, "rules": [definition(season_template="Legacy {season}")]})
    assert "/Legacy 2/" in organization_target(explicit, fixture_match(), naming={}, rename=True)["relative_path"]


@pytest.mark.parametrize("size,matched", [(19, False), (20, True), (21, False), (None, False)])
def test_directory_rule_file_size_uses_inclusive_byte_bounds(size, matched):
    config = OrganizationConfig.model_validate({"rules": [definition(min_file_bytes=20, max_file_bytes=20)]})
    match = fixture_match()
    match["metadata"]["size"] = size
    assert (organization_target(config, match, naming={}, rename=True)["rule_id"] == "rule") == matched


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "patch,stale",
    [
        ({"year_strategy": "season_year"}, True),
        ({"season_directory_format": "chinese_season"}, True),
        ({"year_strategy": "first_air_date", "season_directory_format": "season_padded"}, False),
        ({"default_operation_mode": "copy"}, False),
    ],
)
@pytest.mark.parametrize("legacy_rule", [False, True])
async def test_naming_defaults_invalidate_organization_plans_but_operation_defaults_do_not(tmp_path, patch, stale, legacy_rule):
    from domain.media_workflows.models import CommandContext, JobCommand
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.stores.config import ConfigStore
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.plans import PlanStore

    path = tmp_path / "media.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        await db.execute("INSERT INTO mw_bindings VALUES ('b','pan115','fixture','fixture',1,'verified',1,1)")
        if legacy_rule:
            await db.execute(
                "UPDATE mw_config_versions SET payload_json=json_set(payload_json,'$.organization.rules',json(?)) WHERE revision=1",
                (json.dumps([definition(season_template="Season {season:02d}")]),),
            )
        jobs, plans, config = JobStore(db), PlanStore(db), ConfigStore(db)
        context = CommandContext("admin:test", "admin_api", "r", "trace", "native:test")
        async with db.transaction() as tx:
            built = await jobs.create_in(tx, JobCommand("plan.build", "organization", "preview", {}, 1, "library:default", context))
            plan_id = await plans.create_in(tx, job_id=built.job_id, kind="organize", binding_id="b", config_revision=1, inputs={}, actions=[])
            await config.update_in(tx, 1, {"organization": patch}, context.actor_key)
        saved = await plans.get(plan_id)
        async with db.transaction() as tx:
            if stale:
                with pytest.raises(MediaWorkflowError) as error:
                    await plans.assert_sources_in(tx, saved)
                assert error.value.code == "PLAN_STALE"
            else:
                await plans.assert_sources_in(tx, saved)
    finally:
        await db.close()
