import pytest

from application.usecases.media_workflows.organization_settings import LegacyOrganizationDocument, _import_document
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.library.planner import organization_target


def imported(directory):
    document = LegacyOrganizationDocument(version="1.0", tmdbDirectoryConfig={"Named": directory})
    values, report = _import_document(document)
    assert report["warnings"] == []
    return OrganizationConfig.model_validate(values)


def match(media_type="tv", year=2023):
    return {
        "decision": "manual",
        "media_type": media_type,
        "tmdb_id": 42,
        "episodes": [{"season": 2, "episode": 3}] if media_type == "tv" else [],
        "metadata": {"name": "Original.2023.07.15.S02E03.1080p.H265.AAC.mkv", "size": 400},
        "evidence": {"canonical": {"title": "Dragon", "year": year}, "quality": {}},
    }


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("tv_plex", "Dragon - S02E03.mkv"),
        ("tv_simple", "Dragon.S02E03.mkv"),
        ("tv_detailed", "Dragon.2023.S02E03.1080p.hevc.aac.mkv"),
        ("tv_chinese", "Dragon.第2季第3集.mkv"),
        ("movie_imdb", "Dragon (2023).mkv"),
        ("movie_detailed", "Dragon.2023.1080p.hevc.aac.mkv"),
        ("movie_simple", "Dragon.2023.mkv"),
        ("movie_chinese", "Dragon.2023年.mkv"),
        ("variety_date", "Dragon.20230715.第3期.mkv"),
        ("variety_simple", "Dragon.第3期.mkv"),
        ("variety_detailed", "Dragon.2023.第3期.1080p.mkv"),
        ("anime_simple", "Dragon.第03话.mkv"),
        ("anime_detailed", "Dragon.第03话.1080p.mkv"),
        ("doc_simple", "Dragon.mkv"),
        ("doc_detailed", "Dragon.2023.1080p.mkv"),
        ("numbered", "Dragon.003.mkv"),
        ("date_format", "Dragon.2023-07-15.mkv"),
        ("group_format", "[]Dragon.S02E03.mkv"),
    ],
)
def test_all_legacy_presets_render_using_source_technical_metadata(template, expected):
    media_type = "movie" if template.startswith(("movie", "doc")) else "tv"
    config = imported({"media_types": [media_type], "priority": 1, "path": "Library", "rename_template": template})
    target = organization_target(config, match(media_type), naming={}, rename=True)
    assert target["relative_path"].rsplit("/", 1)[1] == expected


def test_legacy_title_style_preserves_missing_optional_year():
    config = imported({"media_types": ["movie"], "priority": 1, "path": "Library", "title_style": "{title}-{year}-{tmdb_id}", "rename_template": "doc_simple"})
    assert organization_target(config, match("movie", None), naming={}, rename=True)["relative_path"] == "Library/Dragon-42/Dragon.mkv"


def test_cross_media_legacy_preset_keeps_original_formatter_episode_defaults():
    config = imported({"media_types": ["movie"], "priority": 1, "path": "Library", "rename_template": "tv_simple"})
    assert organization_target(config, match("movie"), naming={}, rename=True)["relative_path"].endswith("/Dragon.S01E01.mkv")


def test_full_legacy_document_allows_two_media_types_for_each_directory():
    document = LegacyOrganizationDocument(
        version="1.0", tmdbDirectoryConfig={str(index): {"media_types": ["movie", "tv"], "priority": index + 1, "path": str(index)} for index in range(200)}
    )
    values, report = _import_document(document)
    assert report["rules"] == len(values["rules"]) == 400
