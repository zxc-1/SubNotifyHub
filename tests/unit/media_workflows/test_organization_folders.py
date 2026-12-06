"""Where organizing may put a work, predicted before any file of it is known."""

from services.media_workflows.config import OrganizationConfig
from services.media_workflows.library.planner import organization_folders

CANONICAL = {"title": "Show", "year": 2024, "media_type": "tv", "tmdb_id": 99, "original_language": "zh", "countries": ["CN"], "genre_ids": [18]}


def rule(rule_id, **fields):
    return {"rule_id": rule_id, "title_template": "{title} ({year})", **fields}


def folders(rules, **config):
    return organization_folders(OrganizationConfig.model_validate({"rules": rules, **config}), "tv", CANONICAL, 99, {1})


def test_the_default_layout_puts_the_work_in_a_title_folder_below_the_root():
    assert folders([]) == {("show (2024)",)}


def test_a_matching_rule_without_size_bounds_hides_the_rules_after_it_and_the_default():
    found = folders([rule("drama", priority=2, category_template="国产剧", languages=["zh"]), rule("all", priority=1, category_template="剧集")])
    assert found == {("国产剧", "show (2024)")}


def test_a_rule_with_size_bounds_may_leave_files_to_the_next_rule():
    found = folders([rule("large", priority=2, category_template="4K", min_file_bytes=10**10), rule("all", priority=1, category_template="剧集/{year}")])
    assert found == {("4k", "show (2024)"), ("剧集", "2024", "show (2024)")}


def test_rules_that_do_not_match_the_work_add_nothing():
    assert folders([rule("anime", category_template="动漫", genre_ids=[16])]) == {("show (2024)",)}


def test_folders_named_after_file_details_or_starting_at_the_cloud_root_are_not_predicted():
    found = folders(
        [
            rule("legacy", priority=4, title_format="mediahelp", title_template="{title} {original_name}", min_file_bytes=1),
            rule("hd", priority=3, category_template="{resolution}", min_file_bytes=1),
            rule("absolute", priority=2, category_template="/剧集", min_file_bytes=1),
        ]
    )
    assert found == {("show (2024)",)}


def test_season_years_give_each_season_its_own_title_folder():
    config = OrganizationConfig.model_validate({"year_strategy": "season_year"})
    found = organization_folders(config, "tv", {**CANONICAL, "season_years": {"2": 2026}}, 99, {1, 2})
    assert found == {("show (2024)",), ("show (2026)",)}


def test_a_movie_has_one_title_folder_and_a_work_without_title_has_none():
    config = OrganizationConfig()
    assert organization_folders(config, "movie", {**CANONICAL, "media_type": "movie"}, 99, {None}) == {("show (2024)",)}
    assert organization_folders(config, "movie", {**CANONICAL, "title": " . "}, 99, {None}) == frozenset()
